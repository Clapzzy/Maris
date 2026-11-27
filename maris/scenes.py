"""Catalogue Sentinel-1 IW_GRDH_1S scenes; --list reads the saved catalogue."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zoneinfo import ZoneInfo

import yaml


from maris.scene_id import canonical, data_root


ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"


def utc(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("catalogue and AIS timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def iso(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def validate_box(box):
    west, south, east, north = box
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("invalid bounding box")


def load_config(path):
    with Path(path).open() as source:
        config = yaml.safe_load(source)
    validate_box(config["aoi"]["bbox"])
    for box in config["hotspots"].values():
        validate_box(box)
    settings = config["scenes"]
    if settings["endpoint"] != ENDPOINT:
        raise ValueError("catalogue endpoint must be the public CDSE Products endpoint")
    for key in ("page_size", "max_requests"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"invalid scenes.{key}")
    if settings["max_requests"] > 100:
        raise ValueError("catalogue request budget exceeds 100")
    for key in ("request_interval_seconds", "timeout_seconds", "ais_padding_minutes"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"invalid scenes.{key}")
    if settings["request_interval_seconds"] < 1:
        raise ValueError("catalogue requests must be at least one second apart")
    return config


def query_url(config, start, end):
    west, south, east, north = config["aoi"]["bbox"]
    ring = f"{west} {south},{east} {south},{east} {north},{west} {north},{west} {south}"
    filters = ["Collection/Name eq 'SENTINEL-1'",
               "Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'productType' "
               "and att/OData.CSC.StringAttribute/Value eq 'IW_GRDH_1S')",
               f"ContentDate/Start ge {iso(start)}", f"ContentDate/Start lt {iso(end)}",
               f"OData.CSC.Intersects(area=geography'SRID=4326;POLYGON(({ring}))')"]
    return config["scenes"]["endpoint"] + "?" + urlencode({
        "$filter": " and ".join(filters), "$expand": "Attributes",
        "$orderby": "ContentDate/Start asc", "$top": config["scenes"]["page_size"],
    })


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("catalogue redirect refused")


def fetch_json(url, timeout):
    with build_opener(NoRedirect()).open(url, timeout=timeout) as response:
        return json.load(response)


class Catalogue:
    """One budget and pacing clock for every request, including nextLink pages."""

    def __init__(self, settings, fetch=None, clock=time.monotonic, sleep=time.sleep):
        self.settings, self.fetch = settings, fetch or fetch_json
        self.clock, self.sleep = clock, sleep
        self.requests = 0
        self.last_request = None

    def products(self, url):
        seen = set()
        while url:
            parts = urlsplit(url)
            if (parts.scheme, parts.netloc, parts.path) != (
                    "https", "catalogue.dataspace.copernicus.eu", "/odata/v1/Products"):
                raise ValueError("catalogue paging link leaves the allowed endpoint")
            if url in seen:
                raise ValueError("catalogue paging loop")
            if self.requests >= self.settings["max_requests"]:
                raise ValueError("catalogue request budget exhausted; results are incomplete")
            if self.last_request is not None:
                delay = self.settings["request_interval_seconds"] - (self.clock() - self.last_request)
                if delay > 0:
                    self.sleep(delay)
            self.last_request = self.clock()
            self.requests += 1
            seen.add(url)
            page = self.fetch(url, self.settings["timeout_seconds"])
            yield from page["value"]
            next_url = page.get("@odata.nextLink")
            url = urljoin(url, next_url) if next_url else None


def segment_hits_box(a, b, box):
    """Clip a segment to an inclusive rectangle (Liang–Barsky slab test)."""
    low, high = 0, 1
    for origin, finish, minimum, maximum in (
            (a[0], b[0], box[0], box[2]), (a[1], b[1], box[1], box[3])):
        delta = finish - origin
        if delta == 0:
            if not minimum <= origin <= maximum:
                return False
        else:
            first, last = sorted(((minimum - origin) / delta, (maximum - origin) / delta))
            low, high = max(low, first), min(high, last)
            if low > high:
                return False
    return True


def inside_ring(point, ring):
    x, y = point
    inside = False
    for a, b in zip(ring, ring[1:]):
        if (a[1] > y) != (b[1] > y):
            cross_x = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x < cross_x:
                inside = not inside
    return inside


def intersects(footprint, box):
    """Intersect actual polygon rings, including holes; touching counts."""
    if footprint["type"] == "Polygon":
        polygons = [footprint["coordinates"]]
    elif footprint["type"] == "MultiPolygon":
        polygons = footprint["coordinates"]
    else:
        raise ValueError("catalogue footprint must be a Polygon or MultiPolygon")
    corners = [(box[x], box[y]) for x in (0, 2) for y in (1, 3)]
    for rings in polygons:
        if not rings or any(len(ring) < 4 or ring[0] != ring[-1] for ring in rings):
            raise ValueError("catalogue polygon rings must be closed")
        if any(segment_hits_box(a, b, box) for ring in rings for a, b in zip(ring, ring[1:])):
            return True
        if any(inside_ring(point, rings[0]) and
               not any(inside_ring(point, hole) for hole in rings[1:]) for point in corners):
            return True
    return False


def normalize(product, hotspots):
    attributes = {item["Name"]: item.get("Value") for item in product.get("Attributes", [])}
    start, stop = utc(product["ContentDate"]["Start"]), utc(product["ContentDate"]["End"])
    if stop < start:
        raise ValueError("catalogue acquisition ends before it starts")
    footprint = product["GeoFootprint"]
    return {
        "product_name": canonical(product["Name"]), "id": product["Id"],
        "start_time": iso(start), "stop_time": iso(stop), "footprint": footprint,
        "orbit_direction": attributes.get("orbitDirection"),
        "relative_orbit": attributes.get("relativeOrbitNumber"),
        "s3_path": product.get("S3Path"),
        "hotspots": [name for name, box in hotspots.items() if intersects(footprint, box)],
    }


def ais_bounds(path):
    """Archive min/max, across positions and static messages, in one read snapshot.

    These are temporal bounds only: they do not establish gap-free reception.
    The logger writes canonical UTC timestamps, so indexed SQL min/max applies.
    """
    if not path.exists():
        return {"status": "missing", "min_time": None, "max_time": None}
    bounds = []
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as reader:
        reader.execute("BEGIN")
        for table in ("positions", "static_data"):
            first, last = reader.execute(
                f"SELECT min(timestamp_utc), max(timestamp_utc) FROM {table}"
            ).fetchone()
            if first is not None:
                bounds.extend((utc(first), utc(last)))
    return {"status": "available" if bounds else "empty",
            "min_time": iso(min(bounds)) if bounds else None,
            "max_time": iso(max(bounds)) if bounds else None}


def covered(scene, bounds, padding_minutes):
    if bounds["min_time"] is None or bounds["max_time"] is None:
        return False
    padding = timedelta(minutes=padding_minutes)
    return (utc(bounds["min_time"]) <= utc(scene["start_time"]) - padding and
            utc(bounds["max_time"]) >= utc(scene["stop_time"]) + padding)


def collect(config, start, end, data_dir, config_path, client=None):
    """Collect fully before publishing, so failed/budget-limited runs stay absent."""
    started = time.monotonic()
    if start >= end:
        raise ValueError("--start must precede --end (end is exclusive)")
    settings = config["scenes"]
    client = client or Catalogue(settings)
    url = query_url(config, start, end)
    by_id = {}
    bounds = ais_bounds(data_dir / "ais" / "ais.sqlite")
    for product in client.products(url):
        scene = normalize(product, config["hotspots"])
        scene["in_ais_window"] = covered(scene, bounds, settings["ais_padding_minutes"])
        if scene["id"] in by_id and by_id[scene["id"]] != scene:
            raise ValueError("catalogue returned conflicting metadata for one product ID")
        by_id[scene["id"]] = scene
    result = sorted(by_id.values(), key=lambda scene: (utc(scene["start_time"]), scene["id"]))
    summary = {
        "source": settings["endpoint"], "query_url": url,
        "start_inclusive": iso(start), "end_exclusive": iso(end),
        "aoi_bbox": config["aoi"]["bbox"], "hotspots": config["hotspots"],
        "scene_count": len(result),
        "in_ais_window_count": sum(scene["in_ais_window"] for scene in result),
        "hotspot_counts": {name: sum(name in scene["hotspots"] for scene in result)
                           for name in config["hotspots"]},
        "ais_archive": bounds,
        "ais_window_definition": "archive min/max covers start-padding to stop+padding; gaps not assessed",
        "thresholds": {key: settings[key] for key in (
            "ais_padding_minutes", "page_size", "max_requests", "request_interval_seconds", "timeout_seconds")},
        "requests": client.requests,
        "inputs": {"config": str(config_path), "ais": str(data_dir / "ais" / "ais.sqlite")},
        "outputs": ["scenes.json", "scenes.summary.json"],
        "generated_at": iso(datetime.now(timezone.utc)),
        "runtime_seconds": round(time.monotonic() - started, 3),
    }
    return result, summary


def ensure_new_outputs(data_dir):
    for name in ("scenes.json", "scenes.summary.json"):
        target = data_dir / name
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"refusing to overwrite {target}; preserve it or choose another MARIS_DATA")


def write_outputs(data_dir, catalogue, summary):
    ensure_new_outputs(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    # Stage both valid JSON files first, then publish without replacing any data.
    published = []
    with tempfile.TemporaryDirectory(prefix=".scenes-", dir=data_dir) as temporary:
        staged = Path(temporary)
        for name, payload in (("scenes.json", catalogue), ("scenes.summary.json", summary)):
            (staged / name).write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n")
        try:
            for name in ("scenes.json", "scenes.summary.json"):
                target = data_dir / name
                os.link(staged / name, target)
                published.append(target)
        except OSError:
            for target in published:
                target.unlink()
            raise


def list_scenes(catalogue, timezone_name):
    zone = ZoneInfo(timezone_name)
    for scene in sorted(catalogue, key=lambda scene: (utc(scene["start_time"]), scene["id"])):
        local = utc(scene["start_time"]).astimezone(zone).isoformat(timespec="seconds")
        satellite = scene["product_name"].split("_", 1)[0]
        hotspots = ",".join(scene["hotspots"]) or "-"
        print(f"{local} {satellite} hotspots={hotspots} AIS={'yes' if scene['in_ais_window'] else 'no'}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--start", type=date.fromisoformat, help="first UTC date, inclusive")
    parser.add_argument("--end", type=date.fromisoformat, help="last UTC date, exclusive")
    parser.add_argument("--list", action="store_true", help="list saved scenes in Sofia time, offline")
    args = parser.parse_args(argv)
    if args.list and (args.start or args.end):
        parser.error("--list cannot be combined with --start/--end")
    if not args.list and (args.start is None or args.end is None):
        parser.error("provide both --start and --end, or --list")
    data_dir = data_root()
    try:
        config = load_config(args.config)
        if args.list:
            list_scenes(json.loads((data_dir / "scenes.json").read_text()),
                        config["scenes"]["display_timezone"])
            return
        ensure_new_outputs(data_dir)
        start = datetime.combine(args.start, datetime.min.time(), timezone.utc)
        end = datetime.combine(args.end, datetime.min.time(), timezone.utc)
        catalogue, summary = collect(config, start, end, data_dir, args.config)
        write_outputs(data_dir, catalogue, summary)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
        parser.error(str(error))
    print(f"Scenes={len(catalogue)} AIS-covered={summary['in_ais_window_count']} output={data_dir / 'scenes.json'}")


if __name__ == "__main__":
    main()
