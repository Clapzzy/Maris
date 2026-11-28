"""Estimate received AIS positions at a Sentinel-1 scene's acquisition midpoint."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from itertools import groupby
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

import pyarrow as pa
import pyarrow.parquet as pq
from pyproj import Geod, Transformer
import rasterio
from rasterio.warp import transform_bounds
from shapely.geometry import Point, box, mapping, shape
from shapely.ops import transform
import yaml


from maris.scene_id import canonical, data_root, interval, run_dir

ROOT = Path(__file__).resolve().parents[1]
GEOD = Geod(ellps="WGS84")


def utc_time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("time must include a timezone")
    return parsed.astimezone(timezone.utc)


def iso_time(value):
    return value.isoformat(timespec="microseconds")


def load_settings(path):
    with Path(path).open() as source:
        settings = yaml.safe_load(source)["ais_lookup"]
    for key in ("window_minutes", "footprint_buffer_m"):
        value = settings[key]
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"invalid ais_lookup.{key}")
    if settings["window_minutes"] == 0:
        raise ValueError("ais_lookup.window_minutes must be positive")
    return settings


def metric_footprint(footprint):
    """Use a local metre CRS so polygon edges/corners get a distance buffer."""
    polygon = shape(footprint)
    if polygon.geom_type not in {"Polygon", "MultiPolygon"} or polygon.is_empty or not polygon.is_valid:
        raise ValueError("footprint must be a valid nonempty Polygon or MultiPolygon")
    west, south, east, north = polygon.bounds
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("footprint coordinates must be longitude/latitude")
    centre = polygon.centroid
    project = Transformer.from_crs(
        "EPSG:4326",
        f"+proj=aeqd +lat_0={centre.y} +lon_0={centre.x} +datum=WGS84 +units=m",
        always_xy=True,
    ).transform
    return transform(project, polygon), project


def estimate(reports, target):
    """Return one position, or None when one-sided motion is unavailable.

    SOG/COG come from the nearest report (earlier wins a tie). An exact-time
    report is an interpolation with zero gap. Report count includes all messages
    in the window, including reports of different message types at the same time.
    """
    timed = [(utc_time(report["timestamp_utc"]), report) for report in reports]
    nearest_time, nearest = min(timed, key=lambda item: (abs((item[0] - target).total_seconds()), item[0]))
    before = next(((when, report) for when, report in reversed(timed) if when <= target), None)
    after = next(((when, report) for when, report in timed if when >= target), None)
    seconds = abs((target - nearest_time).total_seconds())
    if nearest_time == target:
        lon, lat, method = nearest["lon"], nearest["lat"], "interpolated"
    elif before is not None and after is not None:
        start, first = before
        end, last = after
        fraction = (target - start).total_seconds() / (end - start).total_seconds()
        lon = first["lon"] + fraction * (last["lon"] - first["lon"])
        lat = first["lat"] + fraction * (last["lat"] - first["lat"])
        method = "interpolated"
    else:
        sog, cog = nearest["sog"], nearest["cog"]
        if sog is None or (sog != 0 and cog is None):
            return None
        # AIS SOG is knots: one knot is exactly 1852 metres/hour.
        distance = sog * 1852 / 3600 * seconds
        course = (cog or 0) + (180 if nearest_time > target else 0)
        lon, lat, _ = GEOD.fwd(nearest["lon"], nearest["lat"], course, distance)
        method = "projected"
    return {"mmsi": nearest["mmsi"], "lon": lon, "lat": lat, "method": method,
            "seconds_to_nearest_report": seconds, "report_count": len(reports),
            **{key: nearest[key] for key in ("sog", "cog", "name", "ship_type", "length")}}


def lookup(path, target, footprint, settings):
    polygon, project = metric_footprint(footprint)
    window = timedelta(minutes=settings["window_minutes"])
    start, end = iso_time(target - window), iso_time(target + window)
    counts = {"interpolated": 0, "projected": 0}
    outside = unavailable = vessels = reports_count = 0
    rows = []
    # mode=ro never creates an absent archive and cannot change its schema/data.
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        reports = db.execute("""
            SELECT p.*, s.name, s.ship_type, s.length
            FROM positions p LEFT JOIN static_data s ON p.mmsi = s.mmsi
            WHERE p.timestamp_utc >= ? AND p.timestamp_utc <= ?
            ORDER BY p.mmsi, p.timestamp_utc, p.message_type, p.lat, p.lon
        """, (start, end))
        for _, group in groupby(reports, key=lambda report: report["mmsi"]):
            track = list(group)
            vessels += 1
            reports_count += len(track)
            row = estimate(track, target)
            if row is None:
                unavailable += 1
                continue
            point = Point(*project(row["lon"], row["lat"]))
            if polygon.distance(point) > settings["footprint_buffer_m"]:
                outside += 1
                continue
            rows.append(row)
            counts[row["method"]] += 1
    return rows, {"counts_by_method": counts, "ships_dropped_outside_footprint": outside,
                  "ships_dropped_missing_motion": unavailable, "candidate_ships": vessels,
                  "reports_in_window": reports_count, "output_ships": len(rows),
                  "window_start_utc": start, "window_end_utc": end}


def scene_from_raster(data, scene):
    """Use product time and georeferencing only; never load radar pixels."""
    directory = run_dir(scene, data)
    raster = next((directory / name for name in ("sigma0.tif", "prep.tif")
                   if (directory / name).exists()), None)
    if raster is None:
        raise ValueError("scene is not listed and no sigma0.tif or prep.tif exists; "
                         "supply --time ISO --bbox W S E N")
    with rasterio.open(raster) as source:
        if source.crs is None:
            raise ValueError(f"{raster} has no CRS for scene bbox")
        tags = source.tags()
        for key in ("scene_id", "product_name"):
            if key in tags and canonical(tags[key]) != scene:
                raise ValueError(f"{raster} {key} disagrees with requested scene")
        bounds = transform_bounds(source.crs, "EPSG:4326", *source.bounds)
    footprint = mapping(box(*bounds))
    metric_footprint(footprint)
    start, stop = interval(scene)
    target = start + (stop - start) / 2
    print(f"AIS lookup: scene is not listed; derived acquisition midpoint {iso_time(target)} "
          f"from product name and bbox {bounds} from {raster} (raster metadata only)",
          file=sys.stderr, flush=True)
    return target, footprint, raster


def resolve_scene(catalogue, scene, explicit_time=None, bbox=None, *, input_files=None):
    """Prefer current/archived catalogues, then explicit inputs or raster bounds."""
    scene = canonical(scene)
    if (explicit_time is None) != (bbox is None):
        raise ValueError("--time and --bbox must be supplied together")
    catalogues = [catalogue] + sorted(
        path for path in catalogue.parent.glob("scenes*.json")
        if path != catalogue and not path.name.endswith(".summary.json")
    )
    found = []
    for path in catalogues:
        if not path.exists():
            continue
        with path.open() as source:
            records = json.load(source)
        if isinstance(records, dict):
            records = records["scenes"]
        if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
            raise ValueError(f"{path.name} must contain a scene list")
        found = [record for record in records if canonical(record.get("name", record.get("product_name"))) == scene]
        if len(found) > 1:
            raise ValueError(f"duplicate scene in catalogue: {path}")
        if found:
            if input_files is not None:
                input_files.append(str(path))
            break
    if found:
        if explicit_time is not None:
            raise ValueError("--time/--bbox overrides are only allowed for unlisted scenes")
        record = found[0]
        if "mid_time" in record:
            target = utc_time(record["mid_time"])
        else:
            def field(*names):
                for name in names:
                    if name in record:
                        return record[name]
                raise ValueError(f"catalogue scene is missing {names[0]}")

            start = utc_time(field("start", "start_time", "start_utc"))
            stop = utc_time(field("stop", "stop_time", "stop_utc", "end_time", "end"))
            if stop < start:
                raise ValueError("catalogue scene stop precedes start")
            target = start + (stop - start) / 2
        footprint = record["footprint"]
        provenance = "catalogue"
    elif explicit_time is not None:
        target = utc_time(explicit_time)
        west, south, east, north = bbox
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("invalid --bbox; expected W S E N in longitude/latitude")
        footprint = mapping(box(west, south, east, north))
        provenance = "explicit_time_bbox"
    else:
        target, footprint, raster = scene_from_raster(catalogue.parent, scene)
        provenance = "product_name_raster_bounds"
        if input_files is not None:
            input_files.append(str(raster))
    metric_footprint(footprint)  # Validate before creating any run output.
    return target, footprint, provenance


OUTPUT_SCHEMA = pa.schema([
    ("mmsi", pa.int64()), ("lon", pa.float64()), ("lat", pa.float64()),
    ("method", pa.string()), ("seconds_to_nearest_report", pa.float64()),
    ("report_count", pa.int64()), ("sog", pa.float64()), ("cog", pa.float64()),
    ("name", pa.string()), ("ship_type", pa.int64()), ("length", pa.float64()),
    ("scene_id", pa.string()), ("acquisition_time_utc", pa.timestamp("us", tz="UTC")),
])


def write_scene(data, scene, settings, config_path, explicit_time=None, bbox=None):
    started = time.monotonic()
    scene = canonical(scene)
    data = Path(data).resolve()
    catalogue = data / "scenes.json"
    scene_inputs = []
    target, footprint, provenance = resolve_scene(
        catalogue, scene, explicit_time, bbox, input_files=scene_inputs)
    archive = data / "ais" / "ais.sqlite"
    directory = run_dir(scene, data)
    parquet_path = directory / "ais_at_scene.parquet"
    summary_path = directory / "ais_lookup.summary.json"
    for path in (parquet_path, summary_path):
        if path.exists():
            raise FileExistsError(f"refusing to overwrite existing output: {path}")
    rows, summary = lookup(archive, target, footprint, settings)
    rows = [{**row, "scene_id": scene, "acquisition_time_utc": target} for row in rows]
    table = pa.Table.from_pylist(rows, schema=OUTPUT_SCHEMA).replace_schema_metadata({
        b"scene_id": scene.encode(), b"acquisition_time_utc": iso_time(target).encode(),
        b"sog_units": b"knots", b"cog_units": b"degrees clockwise from true north",
        b"length_units": b"metres",
    })
    summary.update({
        "scene_id": scene, "acquisition_time_utc": iso_time(target), "scene_source": provenance,
        "footprint": footprint, "thresholds": dict(settings),
        "input_files": [str(archive), str(Path(config_path).resolve())] + scene_inputs,
        "output_files": [str(parquet_path)],
        "semantics": {
            "sog_cog": "nearest report; earlier wins ties; knots/degrees",
            "exact_time": "interpolated with zero seconds to nearest report",
            "report_count": "all position messages in inclusive time window",
            "static_data": "latest archive snapshot, not historical static metadata",
            "footprint_buffer": "distance in local azimuthal equidistant metres",
            "missing_motion": "one-sided nonzero displacement needs SOG and COG",
        },
        "interpretation": "Received AIS only; missing vessels do not establish dark ships.",
    })
    directory.mkdir(parents=True, exist_ok=True)
    # Stage complete files before publishing; exclusive links refuse replacements.
    temporary_paths = []
    published_paths = []
    try:
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".parquet", delete=False) as temporary:
            staged_parquet = Path(temporary.name)
            temporary_paths.append(staged_parquet)
        pq.write_table(table, staged_parquet)
        summary["runtime_seconds"] = round(time.monotonic() - started, 3)
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, suffix=".json", delete=False) as temporary:
            staged_summary = Path(temporary.name)
            temporary_paths.append(staged_summary)
            json.dump(summary, temporary, indent=2, allow_nan=False)
            temporary.write("\n")
        for staged, final in ((staged_parquet, parquet_path), (staged_summary, summary_path)):
            os.link(staged, final)
            published_paths.append(final)
    except BaseException:
        for path in published_paths:
            path.unlink()
        raise
    finally:
        for path in temporary_paths:
            path.unlink(missing_ok=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--time", help="UTC acquisition time for an unlisted scene (ISO with timezone)")
    parser.add_argument("--bbox", nargs=4, type=float, metavar=("W", "S", "E", "N"))
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args()
    try:
        settings = load_settings(args.config)
        data = data_root()
        summary = write_scene(data, args.scene, settings, args.config, args.time, args.bbox)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, yaml.YAMLError,
            rasterio.errors.RasterioError) as error:
        parser.error(f"AIS lookup: {error}")
    print(f"AIS at scene={args.scene} ships={summary['output_ships']} "
          f"interpolated={summary['counts_by_method']['interpolated']} "
          f"projected={summary['counts_by_method']['projected']} "
          f"outside={summary['ships_dropped_outside_footprint']}")


if __name__ == "__main__":
    main()
