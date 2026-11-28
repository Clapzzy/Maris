"""Extract observed AIS gaps and sustained slow motion from the local log only."""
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
import tempfile
import time

import numpy as np
from shapely import distance, points, segmentize
from shapely.geometry import Point, shape
from shapely.ops import transform
import yaml

from maris.context import load_layer
from maris.preprocess import scene_metadata
from maris.risk import load_land, ship_projection, utc_time
from maris.scene_id import ROOT, data_root


def load_config(path=ROOT / "config.yaml"):
    config = yaml.safe_load(Path(path).read_text())
    settings = config["aisgaps"]
    for key in ("min_gap_hours", "offshore_distance_m", "min_loiter_hours",
                "loiter_speed_knots", "loiter_distance_m", "max_loiter_report_gap_minutes"):
        value = settings[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"invalid aisgaps.{key}")
    return config


def read_reports(path, since, until):
    """Read a committed WAL snapshot; do not create, checkpoint or alter the log."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT mmsi, timestamp_utc, lon, lat, sog FROM positions "
                          "WHERE timestamp_utc >= ? AND timestamp_utc < ?",
                          ((since - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                           (until + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S")))
        reports = [dict(row, time=utc_time(row["timestamp_utc"])) for row in rows
                   if since <= utc_time(row["timestamp_utc"]) <= until]
    return sorted(reports, key=lambda r: (r["mmsi"], r["time"], r["lon"], r["lat"]))


def extract_events(reports, settings, land, layers, centre, segment):
    """Completed gaps and continuous observed loiter streaks, with no extrapolation.

    Distances use one local WGS84 AEQD projection, centred on the configured AOI.
    Loiter requires consecutive slow reports near the same nearest asset and no
    inter-report interval above the configured limit. Missing SOG breaks a streak.
    """
    if not reports:
        return []
    project = ship_projection(Point(*centre))
    xy = points(*project([r["lon"] for r in reports], [r["lat"] for r in reports]))
    offshore = (distance(xy, transform(project, segmentize(land, segment))) if land is not None
                else np.full(len(reports), np.nan))
    assets = [("cable" if layer == "cables" else "pipeline", f)
              for layer in ("cables", "pipelines") for f in layers[layer]]
    # Keep a report-sized vector per calculation, rather than a report x asset matrix.
    nearest = np.full(len(reports), -1, dtype=int)
    best = np.full(len(reports), np.inf)
    for i, (_, feature) in enumerate(assets):
        distances = distance(xy, transform(project, segmentize(shape(feature["geometry"]), segment)))
        closer = distances < best
        nearest[closer], best[closer] = i, distances[closer]
    annotated = [dict(row, offshore_distance_m=float(offshore[i]), asset=int(nearest[i]),
                      infrastructure_distance_m=float(best[i])) for i, row in enumerate(reports)]
    annotated.sort(key=lambda r: (r["mmsi"], r["time"], r["lon"], r["lat"]))
    events = []

    def emit(kind, track):
        first, last = track[0], track[-1]
        hours = (last["time"] - first["time"]).total_seconds() / 3600

        def position(row):
            return dict(lon=row["lon"], lat=row["lat"], timestamp_utc=row["time"].isoformat(),
                        offshore_distance_m=(row["offshore_distance_m"]
                            if math.isfinite(row["offshore_distance_m"]) else None))

        coords = [[r["lon"], r["lat"]] for r in (first, last)]
        geometry = (dict(type="Point", coordinates=coords[0]) if coords[0] == coords[1]
                    else dict(type="LineString", coordinates=coords))
        props = dict(mmsi=first["mmsi"], start=first["time"].isoformat(),
                     end=last["time"].isoformat(), source="own AIS log", kind=kind,
                     duration_hours=hours, last_position=position(first), next_position=position(last))
        if kind == "gap":
            props["gap_hours"] = hours
        else:
            asset_kind, feature = assets[first["asset"]]
            props.update(loiter_hours=hours, report_count=len(track), infrastructure_kind=asset_kind,
                         infrastructure_name=feature["properties"]["name"],
                         infrastructure_source=feature["properties"].get("source"),
                         infrastructure_placeholder=bool(feature["properties"].get("placeholder")),
                         max_infrastructure_distance_m=max(r["infrastructure_distance_m"] for r in track),
                         max_report_gap_minutes=max((b["time"] - a["time"]).total_seconds() / 60
                                                    for a, b in zip(track, track[1:])))
        events.append(dict(type="Feature", id=f"ownlog-{kind}-{first['mmsi']}-{props['start']}",
                           geometry=geometry, properties=props))

    for _, grouped in groupby(annotated, key=lambda r: r["mmsi"]):
        track = list(grouped)
        for first, last in zip(track, track[1:]):
            hours = (last["time"] - first["time"]).total_seconds() / 3600
            if (hours >= settings["min_gap_hours"]
                    and first["offshore_distance_m"] > settings["offshore_distance_m"]
                    and last["offshore_distance_m"] > settings["offshore_distance_m"]):
                emit("gap", [first, last])
        streak = []

        def finish():
            if (len(streak) >= 2 and (streak[-1]["time"] - streak[0]["time"]).total_seconds()
                    >= settings["min_loiter_hours"] * 3600):
                emit("loiter", streak)

        for row in track:
            sog = row["sog"]
            slow = (sog is not None and math.isfinite(sog) and 0 <= sog < settings["loiter_speed_knots"]
                    and row["infrastructure_distance_m"] <= settings["loiter_distance_m"])
            continuous = (streak and row["asset"] == streak[-1]["asset"]
                          and (row["time"] - streak[-1]["time"]).total_seconds()
                          <= settings["max_loiter_report_gap_minutes"] * 60)
            if not slow or not continuous:
                finish()
                streak = []
            if slow:
                streak.append(row)
        finish()
    return sorted(events, key=lambda f: (f["properties"]["start"], f["id"]))


def date_or_time(value):
    value = str(value)
    return utc_time(value + "T00:00:00+00:00" if len(value) == 10 else value)


def aisgaps(data, config_path=ROOT / "config.yaml", *, scene=None, since=None, until=None, out=None):
    started = time.perf_counter()
    config = load_config(config_path)
    data = Path(data).resolve()
    metadata = scene_metadata(scene) if scene else {}
    if scene:
        if until is not None or out is not None:
            raise ValueError("--scene fixes the cutoff and output; do not supply --until/--out")
        until = utc_time(metadata["acquisition_time"])
        since = (date_or_time(since) if since else
                 until - timedelta(days=config["risk"]["thresholds"]["gap_lookback_days"]))
        out = data / "runs" / scene / "aisgaps.geojson"
    else:
        if since is None or out is None:
            raise ValueError("provide --scene or both --since and --out")
        since = date_or_time(since)
        until = date_or_time(until) if until else datetime.now(timezone.utc)
        out = Path(out).resolve()
    if since > until:
        raise ValueError("since must not follow until")
    summary_path = out.with_suffix(".summary.json")
    for path in (out, summary_path):
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"refusing to overwrite {path}")
    archive = data / "ais" / "ais.sqlite"
    warnings, inputs = [], []
    if archive.is_file():
        reports = read_reports(archive, since, until)
        inputs.append(str(archive))
    else:
        reports = []
        warnings.append("AIS history unavailable: no local archive")
    land_path = data / "context" / "land.gpkg"
    land = load_land(land_path) if land_path.is_file() else None
    if land_path.is_file():
        inputs.append(str(land_path))
    if land is None:
        warnings.append("Offshore gaps unavailable: no land polygons")
    layers = {}
    for layer in ("cables", "pipelines"):
        path = data / "context" / f"{layer}.geojson"
        layers[layer] = load_layer(path, layer) if path.is_file() else []
        if path.is_file():
            inputs.append(str(path))
    if not any(layers.values()):
        warnings.append("Loiter evidence unavailable: no infrastructure")
    west, south, east, north = config["aoi"]["bbox"]
    features = extract_events(reports, config["aisgaps"], land, layers,
                              ((west + east) / 2, (south + north) / 2),
                              config["risk"]["line_segment_degrees"])
    for f in features:
        f["properties"].update(metadata)
    document = dict(type="FeatureCollection", **metadata, source="own AIS log",
                    since=since.isoformat(), until=until.isoformat(), features=features)
    summary = dict(metadata, step="aisgaps", source="own AIS log", since=since.isoformat(),
                   until=until.isoformat(), reports=len(reports),
                   distinct_mmsis=len({r["mmsi"] for r in reports}),
                   counts_by_kind={k: sum(f["properties"]["kind"] == k for f in features)
                                   for k in ("gap", "loiter")},
                   thresholds=config["aisgaps"], input_files=inputs, warnings=warnings,
                   output_files=[str(out), str(summary_path)], config_file=str(Path(config_path).resolve()),
                   distance_method="AOI-centred WGS84 AEQD; densified context geometries",
                   interpretation="Observed absences in our reception, not proof of deliberate AIS shutdown",
                   runtime_seconds=time.perf_counter() - started)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".aisgaps-", dir=out.parent) as temporary:
        stage = Path(temporary)
        linked = []
        try:
            for name, destination, content in (("events", out, document), ("summary", summary_path, summary)):
                path = stage / name
                path.write_text(json.dumps(content, indent=2, allow_nan=False) + "\n")
                os.link(path, destination)
                linked.append(destination)
        except OSError:
            for path in reversed(linked):
                path.unlink()
            raise
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene")
    parser.add_argument("--since", help="UTC date or timestamp with offset")
    parser.add_argument("--until", help="UTC date or timestamp; defaults to now outside scene replay")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        summary = aisgaps(data_root(), args.config, scene=args.scene, since=args.since,
                          until=args.until, out=args.out)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
        parser.exit(1, f"aisgaps: {error}\n")
    print(json.dumps(summary, allow_nan=False))


if __name__ == "__main__":
    main()
