"""Cache the CC BY 4.0 EOX 2016 mosaic for an offline demo (never a live app fetch)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import fcntl
import http.client
from importlib.metadata import distribution, PackageNotFoundError
import io
import json
import math
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import quote

from PIL import Image
import yaml


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "eox-s2cloudless-2016"
LAYER = "s2cloudless_3857"
# WMTS uses z/row/col; the local cache uses XYZ z/x/y.
TILE_URL = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
TERMS_URL = "https://cloudless.eox.at/documentation/faq"
ATTRIBUTION = (
    "EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH "
    "(Contains modified Copernicus Sentinel data 2016)"
)
HARD_LIMIT_BYTES = 3_000_000_000  # Acceptance limit: decimal 3 GB, never overridable.
MERCATOR_LIMIT = math.degrees(math.atan(math.sinh(math.pi)))
LEAFLET_LICENCE = """Leaflet 1.9.3 — BSD 2-Clause License
Copyright (c) 2010-2022, Vladimir Agafonkin
Copyright (c) 2010-2011, CloudMade
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED
AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""


def zoom_range(value: str) -> tuple[int, int]:
    try:
        parts = [int(part) for part in str(value).split("-")]
        low, high = parts if len(parts) == 2 else (parts[0], parts[0])
        if len(parts) > 2 or not 0 <= low <= high <= 14:
            raise ValueError
        return low, high
    except (ValueError, IndexError):
        raise ValueError("zoom must be a level or inclusive range within 0-14") from None


def validate_bbox(bbox) -> tuple[float, float, float, float]:
    if len(bbox) != 4 or not all(math.isfinite(float(v)) for v in bbox):
        raise ValueError("bbox needs four finite values: west south east north")
    west, south, east, north = map(float, bbox)
    if not (-180 <= west < east <= 180 and -MERCATOR_LIMIT <= south < north <= MERCATOR_LIMIT):
        raise ValueError("bbox must be ordered, within Web Mercator, without antimeridian crossing")
    return west, south, east, north


def _snap(value: float) -> float:
    rounded = round(value)
    return float(rounded) if abs(value - rounded) < 1e-10 else value


def tile_ranges(bbox, zooms):
    """Yield z, inclusive x/y ranges; edge-only tile intersections are excluded."""
    west, south, east, north = validate_bbox(bbox)
    low, high = zooms
    zoom_range(f"{low}-{high}")
    for z in range(low, high + 1):
        n = 2**z

        def row(lat):
            return _snap(n * (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2)

        x0 = max(0, math.floor(_snap(n * (west + 180) / 360)))
        x1 = min(n - 1, math.ceil(_snap(n * (east + 180) / 360)) - 1)
        y0 = max(0, math.floor(row(north)))
        y1 = min(n - 1, math.ceil(row(south)) - 1)
        yield z, range(x0, x1 + 1), range(y0, y1 + 1)


def tiles(bbox, zooms):
    for z, xs, ys in tile_ranges(bbox, zooms):
        for x in xs:
            for y in ys:
                yield z, x, y


def plan(bbox, zooms, settings) -> dict:
    max_tile = settings["max_tile_bytes"]
    max_total = settings["max_total_bytes"]
    if not isinstance(max_tile, int) or max_tile <= 0:
        raise ValueError("max_tile_bytes must be a positive integer")
    if not isinstance(max_total, int) or not 0 < max_total <= HARD_LIMIT_BYTES:
        raise ValueError("max_total_bytes must be positive and no greater than 3 GB")
    if not isinstance(settings["max_attempts"], int) or settings["max_attempts"] < 1:
        raise ValueError("max_attempts must be a positive integer")
    for key in ("request_interval_seconds", "timeout_seconds", "retry_backoff_seconds"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"{key} must be finite and positive")
    counts = {str(z): len(xs) * len(ys) for z, xs, ys in tile_ranges(bbox, zooms)}
    count = sum(counts.values())
    upper = count * max_tile
    return {
        "source": SOURCE, "layer": LAYER, "acquisition_year": 2016,
        "tile_url": TILE_URL, "licence": "CC BY 4.0", "licence_url": LICENCE_URL,
        "terms_url": TERMS_URL, "attribution": ATTRIBUTION,
        "bbox": list(validate_bbox(bbox)), "zoom": list(zooms), "tiles_by_zoom": counts,
        "tile_count": count, "max_tile_bytes": max_tile, "total_max_bytes": upper,
        "size_note": "Conservative upper bound, not measured bytes; no network requests in dry-run.",
        "max_total_bytes": max_total, "within_limit": upper <= max_total,
        "request_interval_seconds": settings["request_interval_seconds"],
        "minimum_request_seconds": max(0, count - 1) * settings["request_interval_seconds"],
    }


def source_metadata() -> dict:
    return {"source": SOURCE, "layer": LAYER, "acquisition_year": 2016,
            "tile_url": TILE_URL, "licence": "CC BY 4.0", "licence_url": LICENCE_URL,
            "terms_url": TERMS_URL, "attribution": ATTRIBUTION,
            "layout": "XYZ z/x/y.jpg; upstream WMTS z/y/x"}


def cache_plan(out: Path, report: dict) -> dict:
    """Inspect only local files; never silently adopt a cache of unknown origin."""
    manifest = out / "source.json"
    if manifest.exists():
        if json.loads(manifest.read_text()) != source_metadata():
            raise ValueError(f"conflicting cache provenance: {manifest}; use a separate output directory")
    elif out.exists() and any(p.name != ".fetch.lock" for p in out.iterdir()):
        raise ValueError(f"existing cache has no source.json: {out}; use a separate output directory")
    stored_bytes = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) if out.exists() else 0
    cached = (sum((out / str(z) / str(x) / f"{y}.jpg").is_file()
                  for z, x, y in tiles(report["bbox"], report["zoom"]))
              if out.exists() and report["within_limit"] else 0)
    bound = stored_bytes + (report["tile_count"] - cached) * report["max_tile_bytes"]
    return {**report, "cached_tiles": cached, "cache_bytes": stored_bytes,
            "remaining_tiles": report["tile_count"] - cached,
            "cache_total_max_bytes": bound,
            "within_limit": report["within_limit"] and bound <= report["max_total_bytes"]}


def _atomic_write(path: Path, raw: bytes, *, replace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".basemap-", suffix=".part", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(temp, path)
        else:
            os.link(temp, path)  # Atomic publication that cannot overwrite an existing tile.
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _write_json(path: Path, value):
    _atomic_write(path, (json.dumps(value, indent=2) + "\n").encode(), replace=True)


def validate_jpeg(raw: bytes, cap: int):
    if not raw or len(raw) > cap:
        raise ValueError("tile is empty or exceeds max_tile_bytes")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != "JPEG" or image.size != (256, 256):
                raise ValueError("expected a 256 x 256 JPEG tile")
            image.load()  # Detect truncated JPEGs before publishing or skipping a cached file.
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"invalid JPEG tile: {exc}") from exc


class TileClient:
    def __init__(self, settings):
        self.settings = settings
        self.next_request = 0.0

    def get(self, url: str) -> bytes:
        for attempt in range(self.settings["max_attempts"]):
            time.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + self.settings["request_interval_seconds"]
            try:
                request = Request(url, headers={"User-Agent": "Maris-offline-basemap/052 (EOX-2016; sequential-cache)",
                                                "Accept": "image/jpeg"})
                with urlopen(request, timeout=self.settings["timeout_seconds"]) as response:
                    if response.status != 200:
                        raise ValueError(f"unexpected tile HTTP status {response.status}")
                    length = response.headers.get("Content-Length")
                    if length and (int(length) < 1 or int(length) > self.settings["max_tile_bytes"]):
                        raise ValueError("tile Content-Length exceeds max_tile_bytes or is empty")
                    raw = response.read(self.settings["max_tile_bytes"] + 1)
                    if length and len(raw) != int(length):
                        raise ValueError("truncated tile response (Content-Length mismatch)")
                if raw.startswith(b"\x89PNG"):
                    return None  # EOX serves a small PNG where the 2016 mosaic has no data.
                validate_jpeg(raw, self.settings["max_tile_bytes"])
                return raw
            except (HTTPError, URLError, OSError, http.client.HTTPException) as exc:
                retry_after = None
                if isinstance(exc, HTTPError):
                    retry_after = exc.headers.get("Retry-After")
                    exc.close()
                    if exc.code not in (429, 500, 502, 503, 504):
                        raise
                if attempt + 1 == self.settings["max_attempts"]:
                    raise
                delay = self.settings["retry_backoff_seconds"] * 2**attempt
                if retry_after:
                    try:
                        delay = max(delay, float(retry_after))
                    except ValueError:
                        try:
                            delay = max(delay, parsedate_to_datetime(retry_after).timestamp() - time.time())
                        except (ValueError, TypeError, OverflowError):
                            pass
                self.next_request = max(self.next_request, time.monotonic() + delay)
        raise AssertionError("unreachable")


def write_preview(out: Path, report: dict) -> Path:
    """Write a file://-compatible Leaflet viewer, using installed assets only."""
    try:
        bundled = Path(distribution("django-leaflet").locate_file("leaflet/static/leaflet"))
    except PackageNotFoundError:
        raise ValueError("offline preview needs the pinned django-leaflet package in requirements.txt") from None
    # The installed package bundles Leaflet 1.9.3. No CDN, fonts or network assets.
    javascript = (bundled / "leaflet.js").read_bytes()
    if b"Leaflet 1.9.3," not in javascript[:200]:
        raise ValueError("unexpected bundled Leaflet version; review its licence before copying")
    assets = out.parent / "_leaflet"
    files = [("leaflet.js", javascript), ("leaflet.css", (bundled / "leaflet.css").read_bytes()),
             ("LICENSE.txt", LEAFLET_LICENCE.encode())]
    files.extend((f"images/{p.name}", p.read_bytes()) for p in (bundled / "images").glob("*.png"))
    for name, raw in files:
        target = assets / name
        if target.exists():
            if target.read_bytes() != raw:
                raise ValueError(f"conflicting local preview asset: {target}")
        else:
            _atomic_write(target, raw)
    west, south, east, north = report["bbox"]
    options = {
        "bounds": [[south, west], [north, east]], "minZoom": report["zoom"][0],
        "maxZoom": report["zoom"][1], "noWrap": True, "keepBuffer": 0,
        "attribution": '<a href="https://cloudless.eox.at">EOxCloudless https://cloudless.eox.at</a> '
                       'by <a href="https://eox.at">EOX IT Services GmbH</a> '
                       '(Contains modified Copernicus Sentinel data 2016) · '
                       '<a href="https://maps.eox.at/">EOX::Maps</a> · '
                       '<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>',
    }
    # Percent-encode the directory and escape script delimiters for arbitrary --out paths.
    tile_path = json.dumps(quote(out.name, safe="") + "/{z}/{x}/{y}.jpg").replace("<", "\\u003c")
    encoded_options = json.dumps(options).replace("<", "\\u003c")
    html = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self' file: 'unsafe-inline'; style-src 'self' file: 'unsafe-inline'; img-src 'self' file: data:; connect-src 'none'">
<title>Maris · offline satellite basemap</title>
<link rel="stylesheet" href="_leaflet/leaflet.css">
<style>html,body{height:100%;margin:0;font:14px system-ui}#map{height:100%}
header{position:absolute;z-index:1000;top:10px;left:60px;background:white;padding:8px 12px;border-radius:4px;max-width:70%}
.leaflet-control-attribution{max-width:90vw;white-space:normal}output{display:block;font-size:12px}</style>
</head><body><header>Historical 2016 satellite background
<output id="tile-status" data-loaded="0" data-failed="0">Waiting for local tiles. Run the basemap fetch if missing.</output>
</header><main id="map" aria-label="Offline Black Sea satellite map"></main>
<script src="_leaflet/leaflet.js"></script><script>
const options = OPTIONS;
const map = L.map('map', {minZoom: options.minZoom, maxZoom: options.maxZoom,
  maxBounds: options.bounds, maxBoundsViscosity: 1});
map.fitBounds(options.bounds);
const layer = L.tileLayer(TILE_PATH, options);
let loaded = 0, failed = 0;
const status = document.getElementById('tile-status');
function update() {
  status.dataset.loaded = String(loaded); status.dataset.failed = String(failed);
  status.textContent = `Loaded ${loaded} local tiles · ${failed} missing` +
    (failed ? '. Run or resume the basemap fetch, then reload.' : '');
}
layer.on('tileload', () => {loaded++; update();});
layer.on('tileerror', () => {failed++; update();});
layer.addTo(map);
</script></body></html>
""".replace("OPTIONS", encoded_options).replace("TILE_PATH", tile_path)
    target = out.parent / "preview.html"
    _atomic_write(target, html.encode(), replace=True)
    return target


def fetch_tiles(out: Path, report: dict, settings) -> dict:
    # Check provenance and total upper bound before creating anything.
    report = cache_plan(out, report)
    if not report["within_limit"]:
        raise ValueError("cache would exceed size limit")
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".fetch.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(f"another fetch owns {out}") from None
        report = cache_plan(out, report)
        if not report["within_limit"]:
            raise ValueError("cache would exceed size limit")
        if not (out / "source.json").exists():
            _write_json(out / "source.json", source_metadata())
        start = time.monotonic()
        summary = {**report, "started_utc": datetime.now(timezone.utc).isoformat(),
                   "complete": False, "no_data_tiles": [], "downloaded_tiles": 0, "skipped_tiles": 0,
                   "downloaded_bytes": 0, "runtime_seconds": 0.0,
                   "thresholds": dict(settings)}
        _write_json(out / "fetch.summary.json", summary)
        client = TileClient(settings)
        try:
            summary["preview"] = str(write_preview(out, report))
            cache_bytes = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
            for z, x, y in tiles(report["bbox"], report["zoom"]):
                path = out / str(z) / str(x) / f"{y}.jpg"
                if path.exists():
                    if path.stat().st_size > settings["max_tile_bytes"]:
                        raise ValueError(f"cached tile exceeds cap: {path}")
                    validate_jpeg(path.read_bytes(), settings["max_tile_bytes"])
                    summary["skipped_tiles"] += 1
                    continue
                raw = client.get(TILE_URL.format(z=z, x=x, y=y))
                if raw is None:
                    summary.setdefault("no_data_tiles", []).append(f"{z}/{x}/{y}")
                    continue
                if cache_bytes + len(raw) > settings["max_total_bytes"]:
                    raise ValueError("actual cache size would exceed limit")
                _atomic_write(path, raw)
                cache_bytes += len(raw)
                summary["downloaded_tiles"] += 1
                summary["downloaded_bytes"] += len(raw)
                print(f"cached {summary['downloaded_tiles'] + summary['skipped_tiles']}/{report['tile_count']}: {z}/{x}/{y}", flush=True)
            summary["complete"] = True
        except BaseException as exc:
            summary["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            summary["runtime_seconds"] = round(time.monotonic() - start, 3)
            _write_json(out / "fetch.summary.json", summary)
        return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch", help="cache EOX 2016 XYZ JPEG tiles")
    fetch.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    fetch.add_argument("--bbox", type=float, nargs=4, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    fetch.add_argument("--zoom", help="inclusive range, for example 5-11; defaults to config")
    fetch.add_argument("--out", type=Path, default=Path(os.environ.get("MARIS_DATA", ROOT / "data")) / "basemap" / SOURCE)
    fetch.add_argument("--dry-run", action="store_true", help="print upper size bound without network or writes")
    args = parser.parse_args(argv)
    try:
        config = yaml.safe_load(args.config.read_text())
        bbox = args.bbox if args.bbox is not None else config["aoi"]["bbox"]
        zooms = zoom_range(args.zoom or config["basemap"]["zoom"])
        report = cache_plan(args.out, plan(bbox, zooms, config["basemap"]))
        print(json.dumps(report, indent=2), flush=True)
        if not report["within_limit"]:
            raise ValueError("planned total exceeds size limit; narrow bbox or zoom range")
        if not args.dry_run:
            summary = fetch_tiles(args.out, report, config["basemap"])
            print(json.dumps(summary, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
        parser.exit(1, f"basemap: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
