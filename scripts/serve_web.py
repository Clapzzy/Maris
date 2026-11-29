#!/usr/bin/env python3
"""Serve the offline map and precomputed ships; never fetch or run the pipeline."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import queue
import threading
from urllib.parse import parse_qs, quote, unquote, urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
FALLBACK_TILE = b'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"></svg>'
UNAVAILABLE_CHIP = b'<svg xmlns="http://www.w3.org/2000/svg" width="230" height="150"><rect width="230" height="150" fill="#edece6"/><text x="115" y="75" text-anchor="middle" font-family="sans-serif" fill="#66695f">not available</text></svg>'


def inside(root, relative):
    """Reject traversal and symlinks out of an explicitly public directory."""
    path = Path(relative)
    if path.is_absolute() or any(part.startswith(".") for part in path.parts):
        return None
    candidate = (root / path).resolve()
    return candidate if candidate.is_relative_to(root.resolve()) and candidate.is_file() else None


class NotificationHub:
    """In-memory pub/sub queue for demo web push notifications."""

    def __init__(self, maxlen=100):
        self._lock = threading.Lock()
        self._subscribers = set()
        self._history = []
        self._seq = 0
        self._maxlen = maxlen

    def subscribe(self):
        q = queue.Queue(maxsize=32)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subscribers.discard(q)

    def subscriber_count(self):
        with self._lock:
            return len(self._subscribers)

    def history(self):
        with self._lock:
            return list(reversed(self._history))

    def clear(self):
        with self._lock:
            self._history.clear()

    def push(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Notification payload must be a JSON object")
        now = datetime.now(timezone.utc)
        with self._lock:
            self._seq += 1
            seq = self._seq
            record = dict(payload)
            record["id"] = seq
            record.setdefault("timestamp_utc", now.strftime("%Y-%m-%dT%H:%M:%SZ"))
            record.setdefault("alert_id", f"BS-{now.strftime('%Y%m%d')}-{seq:04d}")
            record.setdefault("title", "Maris Maritime Alert")
            record.setdefault("body", "")
            self._history.append(record)
            if len(self._history) > self._maxlen:
                self._history = self._history[-self._maxlen:]
            subscribers = list(self._subscribers)
        delivered = 0
        for q in subscribers:
            try:
                q.put_nowait(record)
                delivered += 1
            except queue.Full:
                pass
        return {"notification": record, "delivered_to": delivered, "subscribers": len(subscribers)}


class WebApp:
    def __init__(self, data, web=ROOT / "web", config=ROOT / "config.yaml"):
        self.data, self.web = Path(data).resolve(), Path(web).resolve()
        self.config = Path(config)
        self.hub = NotificationHub()

    def labels(self):
        settings = yaml.safe_load(self.config.read_text())
        threshold = settings["risk"]["thresholds"]["long_ship_m"]
        return {"Ship length exceeds the configured threshold": f"Long ship (over {threshold:g} m)"}

    def scenes(self):
        scenes = []
        for path in sorted((self.data / "runs").glob("*/ships.json")):
            if inside(self.data / "runs", f"{path.parent.name}/ships.json") is None:
                continue
            document = json.loads(path.read_text())
            scenes.append({"scene_id": path.parent.name,
                           "acquisition_time": document.get("acquisition_time")})
        return scenes

    def land(self, scene):
        """Read the optional, already prepared OSM land layer, never generate it."""
        run = self.data / "runs"
        paths = [inside(run, f"{scene}/{name}") for name in ("ships.json", "demo-land.geojson", "demo.summary.json")]
        if not all(paths):
            return None
        ships, collection, summary = [json.loads(path.read_text()) for path in paths]
        if any(document.get("scene_id") != scene or document.get("acquisition_time") != ships.get("acquisition_time")
               for document in (collection, summary)) or not summary.get("attribution"):
            return None
        return {"collection": collection, "attribution": summary["attribution"]}

    def basemap(self):
        """Read task 052's XYZ cache convention, retaining its exact credit."""
        root = self.data / "basemap"
        for manifest in sorted(root.glob("*/source.json")):
            if inside(root, str(manifest.relative_to(root))) is None:
                continue
            source = json.loads(manifest.read_text())
            tiles = [p for p in manifest.parent.glob("[0-9]*/[0-9]*/*")
                     if p.suffix in {".jpg", ".png"} and p.stem.isdigit()
                     and p.parent.name.isdigit() and p.parent.parent.name.isdigit()
                     and inside(root, str(p.relative_to(root))) is not None]
            if not tiles or not source.get("attribution"):
                continue
            extension = tiles[0].suffix
            zooms = [int(p.parent.parent.name) for p in tiles if p.suffix == extension]
            return {"url": f"/data/basemap/{quote(manifest.parent.name, safe='')}/{{z}}/{{x}}/{{y}}{extension}",
                    "min_zoom": min(zooms), "max_zoom": max(zooms),
                    "attribution": source["attribution"], "licence": source.get("licence"),
                    "acquisition_year": source.get("acquisition_year")}
        return None

    def notifications_history(self):
        return {"notifications": self.hub.history(), "subscribers": self.hub.subscriber_count()}

    def post(self, target, raw_body):
        """Handle JSON POST endpoints for demo push notifications."""
        path = unquote(urlsplit(target).path)
        if path == "/api/notifications/push":
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                result = self.hub.push(payload)
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                return 400, "application/json", json.dumps({"error": str(exc)}).encode()
            return 200, "application/json", json.dumps(result, ensure_ascii=False).encode()
        if path == "/api/notifications/clear":
            self.hub.clear()
            return 200, "application/json", json.dumps({"cleared": True}).encode()
        return 404, "text/plain", b"Not found"

    def get(self, target):
        """Return an HTTP response; also usable in tests without opening a socket."""
        url = urlsplit(target)
        path = unquote(url.path)
        if path == "/api/notifications/stream":
            return 200, "text/event-stream", b"retry: 60000\n\n"
        endpoints = {"/api/scenes": self.scenes, "/api/basemap": self.basemap, "/api/labels": self.labels,
                     "/api/land": lambda: self.land(parse_qs(url.query).get("scene", [""])[0]),
                     "/api/notifications/history": self.notifications_history}
        if path in endpoints:
            document = endpoints[path]()
            return 200, "application/json", json.dumps(document, ensure_ascii=False).encode()
        if path.startswith("/data/runs/"):
            relative = path.removeprefix("/data/runs/")
            parts = Path(relative).parts
            if len(parts) < 2:
                return 404, "text/plain", b"Not found"
            scene, asset = parts[0], "/".join(parts[1:])
            run = self.data / "runs" / scene
            document = inside(self.data / "runs", f"{scene}/ships.json")
            allowed = asset == "ships.json"
            if document and Path(asset).suffix.lower() in IMAGE_TYPES:
                ships = json.loads(document.read_text()).get("ships", [])
                allowed = asset in {s.get("chip_image_path") for s in ships}
            found = inside(run, asset) if document and allowed else None
            if document and allowed and asset != "ships.json" and found is None:
                return 200, "image/svg+xml", UNAVAILABLE_CHIP
        elif path.startswith("/data/basemap/"):
            relative = path.removeprefix("/data/basemap/")
            found = inside(self.data / "basemap", relative)
            if Path(relative).suffix.lower() not in IMAGE_TYPES:
                found = None
            # A partial cache degrades to the same neutral grid, without network.
            parts = Path(relative).parts
            if found is None and len(parts) == 4 and all(p.isdigit() for p in parts[1:3]) and Path(parts[3]).stem.isdigit() and Path(parts[3]).suffix in {".jpg", ".png"}:
                return 200, "image/svg+xml", FALLBACK_TILE
        else:
            asset = "index.html" if path == "/" else ("admin.html" if path == "/admin" else path.lstrip("/"))
            found = inside(self.web, asset)
        if found is None:
            return 404, "text/plain", b"Not found"
        return 200, mimetypes.guess_type(found.name)[0] or "application/octet-stream", found.read_bytes()


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, content_type, body):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            if unquote(urlsplit(self.path).path) == "/api/notifications/stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                q = app.hub.subscribe()
                try:
                    self.wfile.write(b": connected\n\n")
                    self.wfile.flush()
                    while True:
                        try:
                            record = q.get(timeout=15)
                            frame = f"event: alert\nid: {record['id']}\ndata: {json.dumps(record, ensure_ascii=False)}\n\n"
                            self.wfile.write(frame.encode("utf-8"))
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    app.hub.unsubscribe(q)
                return
            try:
                status, content_type, body = app.get(self.path)
            except (OSError, ValueError, TypeError):
                self.send_error(500, "Could not read cached data")
                return
            self._send(status, content_type, body)

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 0 or length > 1_048_576:
                    self._send(413, "text/plain", b"Payload too large")
                    return
                raw_body = self.rfile.read(length) if length else b""
                status, content_type, body = app.post(self.path, raw_body)
            except (OSError, ValueError, TypeError):
                self.send_error(500, "Could not process request")
                return
            self._send(status, content_type, body)

        do_HEAD = do_GET

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8700)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--data", type=Path, default=Path(os.environ.get("MARIS_DATA", ROOT / "data")))
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port), handler_for(WebApp(args.data)))
    print(f"Maris map: http://{args.host}:{server.server_port} — cached data: {args.data}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
