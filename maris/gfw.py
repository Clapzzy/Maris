"""Download GFW SAR density grids (never individual ships) and AIS-gap events."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

import yaml

from maris.scene_id import data_root


ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://gateway.api.globalfishingwatch.org/v3"
USER_AGENT = "maris-hackathon/0.1"
DENSITY_KIND = "GFW density, not per-ship"
GRID_DEGREES = {"HIGH": 0.01, "LOW": 0.1}


def load_config(path):
    settings = yaml.safe_load(Path(path).read_text())["gfw"]
    if settings["base_url"] != BASE_URL:
        raise ValueError("gfw.base_url must be the official GFW v3 gateway")
    for key, dataset in (("sar_dataset", "public-global-sar-presence"),
                         ("gaps_dataset", "public-global-gaps-events")):
        if not re.fullmatch(re.escape(dataset) + r":(?:latest|v\d+(?:\.\d+)*)", settings[key]):
            raise ValueError(f"invalid gfw.{key}")
    if settings["spatial_resolution"] not in GRID_DEGREES:
        raise ValueError("gfw.spatial_resolution must be HIGH or LOW")
    if settings["temporal_resolution"] != "HOURLY":
        raise ValueError("gfw.temporal_resolution must be HOURLY")
    for key in ("max_requests", "page_size"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"invalid gfw.{key}")
    if settings["max_requests"] > 60:
        raise ValueError("GFW request budget exceeds 60")
    for key in ("request_interval_seconds", "timeout_seconds"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"invalid gfw.{key}")
    if settings["request_interval_seconds"] < 1:
        raise ValueError("GFW requests must be at least one second apart")
    return settings


def bbox_polygon(bbox):
    west, south, east, north = bbox
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("invalid bounding box; expected W S E N")
    return {"type": "Polygon", "coordinates": [[
        [west, south], [east, south], [east, north], [west, north], [west, south]]]}


def utc(value, naive=False):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        if not naive:
            raise ValueError("event timestamps must include a timezone")
        result = result.replace(tzinfo=timezone.utc)  # 4Wings dates are UTC bins.
    return result.astimezone(timezone.utc)


def iso(value):
    return value.isoformat().replace("+00:00", "Z")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("GFW redirect refused")


def fetch_bytes(request, timeout):
    # Errors deliberately omit response bodies/headers, which can echo secrets.
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as error:
        raise ValueError(f"GFW HTTP {error.code}; no outputs published") from None
    except (URLError, OSError, ValueError):
        raise ValueError("GFW connection failed; no outputs published") from None


class Client:
    """One request budget and pacing clock, shared by both AIS match filters."""

    def __init__(self, settings, raw_dir, fetch=None, clock=time.monotonic, sleep=time.sleep):
        self.settings, self.raw_dir = settings, Path(raw_dir)
        self.fetch, self.clock, self.sleep = fetch or fetch_bytes, clock, sleep
        self.requests, self.last_request = 0, None
        self.inputs = []
        self._cache_dir = None

    def call(self, path, query, body):
        if path not in ("/4wings/report", "/events"):
            raise ValueError("GFW endpoint not allowed")
        if self.requests >= self.settings["max_requests"]:
            raise ValueError("GFW request budget exhausted; results are incomplete")
        token = os.environ.get("GFW_TOKEN")
        if not token:
            raise ValueError("GFW_TOKEN is required")
        if any(ord(char) < 33 or ord(char) > 126 for char in token):
            raise ValueError("GFW_TOKEN must contain only printable non-space ASCII characters")
        url = self.settings["base_url"] + path + "?" + urlencode(query)
        data = json.dumps(body, allow_nan=False).encode()
        request = Request(url, data=data, method="POST", headers={
            "Authorization": f"Bearer {token}", "User-Agent": USER_AGENT,
            "Content-Type": "application/json", "Accept": "application/json"})
        if self.last_request is not None:
            delay = self.settings["request_interval_seconds"] - (self.clock() - self.last_request)
            if delay > 0:
                self.sleep(delay)
        self.last_request = self.clock()
        self.requests += 1
        raw = self.fetch(request, self.settings["timeout_seconds"])
        # Cache exact response bytes, including malformed responses, before decoding.
        if self._cache_dir is None:
            self.raw_dir.mkdir(parents=True, exist_ok=True)
            self._cache_dir = Path(tempfile.mkdtemp(prefix="request-", dir=self.raw_dir))
        digest = hashlib.sha256(url.encode() + data).hexdigest()[:16]
        target = self._cache_dir / f"{self.requests:02d}-{digest}.json"
        with target.open("xb") as output:
            output.write(raw)
        target.with_suffix(".request.json").write_text(json.dumps({
            "url": url, "method": "POST", "body": body, "user_agent": USER_AGENT,
        }, allow_nan=False) + "\n")
        self.inputs.append(str(target))
        try:
            page = json.loads(raw)
        except (ValueError, UnicodeError):
            raise ValueError("GFW response is not JSON; no outputs published") from None
        if not isinstance(page, dict) or not isinstance(page.get("entries"), list):
            raise ValueError("GFW response lacks entries; no outputs published")
        return page

    def pages(self, path, query, body):
        offset = 0
        while True:
            params = dict(query)
            if path == "/events" or offset:
                params.update(offset=offset, limit=self.settings["page_size"])
            page = self.call(path, params, body)
            yield page
            following, total = page.get("nextOffset"), page.get("total")
            if total is not None and (type(total) is not int or total < 0):
                raise ValueError("invalid GFW pagination total")
            # Some GFW collections return nextOffset == total on the last page.
            count = len(page["entries"])
            if following is None or (total is not None and offset + count >= total):
                if total is not None and offset + count < total:
                    raise ValueError("GFW pagination ended early; results are incomplete")
                return
            if type(following) is not int or following <= offset or not count:
                raise ValueError("GFW pagination did not advance; results are incomplete")
            if following != offset + count:
                raise ValueError("GFW pagination skipped entries; results are incomplete")
            offset = following


def coordinates(row):
    lon, lat = float(row["lon"]), float(row["lat"])
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("invalid GFW coordinates")
    return lon, lat


def sar_features(client, bbox, start, end):
    settings = client.settings
    cells = {}
    for matched in (True, False):
        query = {"datasets[0]": settings["sar_dataset"], "format": "JSON",
                 "spatial-resolution": settings["spatial_resolution"],
                 "temporal-resolution": settings["temporal_resolution"],
                 "spatial-aggregation": "false", "date-range": f"{start},{end}",
                 "filters[0]": f"matched='{str(matched).lower()}'"}
        for page in client.pages("/4wings/report", query, {"geojson": bbox_polygon(bbox)}):
            for entry in page["entries"]:
                for dataset, rows in entry.items():
                    if dataset.split(":")[0] != "public-global-sar-presence":
                        raise ValueError("unexpected GFW SAR dataset")
                    for row in rows:
                        lon, lat = coordinates(row)
                        period = utc(row["date"], naive=True)
                        if period.minute or period.second or period.microsecond:
                            raise ValueError("SAR date is not an hourly aggregation bin")
                        if not start <= period.date() < end:
                            raise ValueError("SAR aggregation date outside requested interval")
                        count = row["detections"]
                        if (isinstance(count, bool) or not isinstance(count, (int, float))
                                or not math.isfinite(count) or count < 0 or int(count) != count):
                            raise ValueError("SAR detections must be a nonnegative integer count")
                        key = (lon, lat, iso(period))
                        cell = cells.setdefault(key, {True: 0, False: 0, "datasets": set()})
                        cell[matched] += int(count)
                        cell["datasets"].add(dataset)
    size = GRID_DEGREES[settings["spatial_resolution"]]
    features = []
    for (lon, lat, period), counts in sorted(cells.items()):
        west, east = round(lon - size / 2, 6), round(lon + size / 2, 6)
        south, north = round(lat - size / 2, 6), round(lat + size / 2, 6)
        features.append({"type": "Feature", "geometry": bbox_polygon([west, south, east, north]),
                         "properties": {
                             "kind": DENSITY_KIND, "datasets": sorted(counts["datasets"]),
                             "detections": counts[True] + counts[False],
                             "ais_matched": counts[True], "ais_unmatched": counts[False],
                             "lon": lon, "lat": lat, "cell_resolution_degrees": size,
                             "spatial_resolution": settings["spatial_resolution"],
                             "aggregation_period": settings["temporal_resolution"],
                             "period_start": period,
                             "period_end": iso(utc(period) + timedelta(hours=1)),
                         }})
    return features


def gap_features(client, bbox, start, end):
    """Event positions are representative locations, not tracks during AIS loss."""
    body = {"datasets": [client.settings["gaps_dataset"]],
            "startDate": str(start), "endDate": str(end),
            "geometry": bbox_polygon(bbox), "timeFilterMode": "OVERLAP"}
    events = {}
    window_start = datetime.combine(start, datetime.min.time(), timezone.utc)
    window_end = datetime.combine(end, datetime.min.time(), timezone.utc)
    for page in client.pages("/events", {}, body):
        datasets = page.get("metadata", {}).get("datasets", [client.settings["gaps_dataset"]])
        if (len(datasets) != 1 or
                datasets[0].split(":")[0] != "public-global-gaps-events"):
            raise ValueError("unexpected GFW gaps dataset")
        for event in page["entries"]:
            if event["type"].lower() not in ("gap", "gap_start"):
                raise ValueError("unexpected event type in GFW gaps dataset")
            identifier = event["id"]
            if not isinstance(identifier, str) or not identifier:
                raise ValueError("GFW gap event requires an id")
            lon, lat = coordinates(event["position"])
            start_time = utc(event["start"])
            end_time = utc(event["end"]) if event.get("end") else None
            if end_time is not None and end_time < start_time:
                raise ValueError("GFW gap ends before it starts")
            # The API uses OVERLAP: an event may begin before the query window.
            if (start_time >= window_end or
                    (end_time is not None and end_time <= window_start)):
                raise ValueError("GFW gap does not overlap the requested interval")
            vessel = event["vessel"]
            vessel_id = vessel.get("id") or None
            ssvid = vessel.get("ssvid")
            # ssvid is not necessarily an MMSI; preserve other identities as ssvid.
            mmsi = str(vessel.get("mmsi") or ssvid or "")
            mmsi = mmsi if re.fullmatch(r"[0-9]{9}", mmsi) else None
            if not vessel_id and not mmsi:
                raise ValueError("GFW gap requires a vessel id or MMSI")
            feature = {"type": "Feature", "id": identifier,
                       "geometry": {"type": "Point", "coordinates": [lon, lat]},
                       "properties": {
                           "kind": "GFW AIS gap event", "dataset": datasets[0],
                           "event_id": identifier, "vessel_id": vessel_id,
                           "mmsi": mmsi, "ssvid": ssvid,
                           "start": iso(start_time), "end": iso(end_time) if end_time else None,
                           "lon": lon, "lat": lat,
                           "position_kind": "GFW representative event position, not an AIS track",
                       }}
            if identifier in events and events[identifier] != feature:
                raise ValueError("conflicting GFW gap event id")
            events[identifier] = feature
    return sorted(events.values(), key=lambda f: (f["properties"]["start"], f["id"]))


def output_names(kind, start, end):
    if kind not in ("sar", "gaps"):
        raise ValueError("GFW kind must be sar or gaps")
    stem = f"{'sar_grid' if kind == 'sar' else 'gaps'}_{start}_{end}"
    return stem + ".geojson", stem + ".summary.json"


def ensure_new_outputs(directory, names):
    for name in names:
        target = directory / name
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"refusing to overwrite {target}; preserve it or choose another MARIS_DATA")


def write_outputs(directory, names, collection, summary):
    ensure_new_outputs(directory, names)
    directory.mkdir(parents=True, exist_ok=True)
    published = []
    with tempfile.TemporaryDirectory(prefix=".gfw-", dir=directory) as temporary:
        for name, payload in zip(names, (collection, summary)):
            (Path(temporary) / name).write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n")
        try:
            for name in names:
                target = directory / name
                os.link(Path(temporary) / name, target)
                published.append(target)
        except OSError:
            for target in published:
                target.unlink()
            raise


def collect(kind, settings, bbox, start, end, data_dir, config_path, client=None):
    started = time.monotonic()
    if start >= end:
        raise ValueError("--start must precede --end (end is exclusive)")
    bbox_polygon(bbox)
    names = output_names(kind, start, end)
    directory = Path(data_dir) / "gfw"
    ensure_new_outputs(directory, names)
    client = client or Client(settings, Path(data_dir) / "raw" / "gfw")
    is_sar = kind == "sar"
    features = (sar_features if is_sar else gap_features)(client, bbox, start, end)
    date_field = "period_start" if is_sar else "start"
    newest = max((f["properties"][date_field] for f in features), default=None)
    summary = {
        "kind": DENSITY_KIND if is_sar else "GFW AIS gap event",
        "dataset": settings["sar_dataset" if is_sar else "gaps_dataset"],
        "bbox": list(bbox), "start_inclusive": str(start), "end_exclusive": str(end),
        "features": len(features), "requests": client.requests,
        "newest_date_available": newest,
        "newest_date_scope": ("newest returned " + ("aggregation bin" if is_sar else "event start")
                              + " in the requested bbox/date range; not global dataset freshness"),
        "suitable_for_precision_recall": False,
        "settings": settings, "inputs": {"config": str(config_path), "raw_responses": client.inputs},
        "outputs": list(names), "generated_at": iso(datetime.now(timezone.utc)),
        "runtime_seconds": round(time.monotonic() - started, 3),
    }
    if is_sar:
        summary.update({key: sum(f["properties"][key] for f in features)
                        for key in ("detections", "ais_matched", "ais_unmatched")})
    write_outputs(directory, names, {"type": "FeatureCollection", "features": features}, summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("sar", "gaps"))
    parser.add_argument("--bbox", nargs=4, type=float, required=True, metavar=("W", "S", "E", "N"))
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="UTC date, inclusive")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="UTC date, exclusive")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        settings = load_config(args.config)
        summary = collect(args.kind, settings, args.bbox, args.start, args.end,
                          data_root(), args.config)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(f"GFW {args.kind}: {summary['features']} features, {summary['requests']} requests; "
          f"output={summary['outputs'][0]}")


if __name__ == "__main__":
    main()
