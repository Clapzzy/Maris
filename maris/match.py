"""Pair radar detections with received AIS and classify unmatched positions."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import math
import os
import sqlite3
from pathlib import Path
import tempfile
import time

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import rasterio
from rasterio.warp import transform
from rasterio.windows import Window
from scipy.optimize import linear_sum_assignment
import yaml

from maris.preprocess import scene_metadata, validate_tags
from maris.scene_id import data_root


ROOT = Path(__file__).resolve().parents[1]
EARTH_RADIUS_M = 6371008.8  # Mean Earth radius; spherical great-circle distances.
CATEGORIES = ("matched", "dark", "ais_only_small", "suspected_spoofing",
              "ais_only", "ignored", "port", "unmatched_radar", "not_observable",
              "no_ais_coverage")
OUTPUTS = ("match.geojson", "match.png", "match.summary.json")


def load_settings(path=ROOT / "config.yaml"):
    with Path(path).open() as source:
        settings = yaml.safe_load(source)["match"]
    for key in ("max_distance_m", "port_radius_m", "small_length_m", "spoof_min_length_m",
                "spoof_radius_m", "quicklook_width_inches", "quicklook_height_inches",
                "quicklook_dpi", "marker_size", "coverage_radius_m"):
        value = settings[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"invalid match.{key}")
    if type(settings["min_coverage_reports"]) is not int or settings["min_coverage_reports"] < 0:
        raise ValueError("invalid match.min_coverage_reports")
    if settings["small_length_m"] >= settings["spoof_min_length_m"]:
        raise ValueError("match.small_length_m must be below spoof_min_length_m")
    from matplotlib.colors import is_color_like

    if set(settings["colours"]) != set(CATEGORIES) or not all(
            is_color_like(value) for value in settings["colours"].values()):
        raise ValueError("invalid match.colours")
    return settings


def coordinates(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2 or any(
            type(number) not in (int, float) or not math.isfinite(number) for number in value):
        raise ValueError("position must contain finite longitude/latitude")
    lon, lat = value
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("position outside longitude/latitude bounds")
    return lon, lat


def distance_matrix(first, second):
    """Vectorised haversine, returning metres in a len(first) x len(second) matrix."""
    a = np.radians(np.asarray(first, dtype=float).reshape(-1, 2))
    b = np.radians(np.asarray(second, dtype=float).reshape(-1, 2))
    delta = b[None, :, :] - a[:, None, :]
    haversine = (np.sin(delta[:, :, 1] / 2) ** 2
                 + np.cos(a[:, None, 1]) * np.cos(b[None, :, 1])
                 * np.sin(delta[:, :, 0] / 2) ** 2)
    return 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(np.clip(haversine, 0, 1)))


def context_points(features, layer):
    """Expand task-009 Point/MultiPoint context; never silently drop bad features."""
    result = []
    for feature in features:
        geometry, properties = feature["geometry"], feature["properties"]
        if geometry["type"] not in {"Point", "MultiPoint"}:
            raise ValueError(f"{layer} context must use Point or MultiPoint")
        radius = properties.get("radius_m")
        if layer == "ignore" and (type(radius) not in (int, float)
                                 or not math.isfinite(radius) or radius <= 0):
            raise ValueError("ignore radius_m must be positive and finite")
        points = ([geometry["coordinates"]] if geometry["type"] == "Point"
                  else geometry["coordinates"])
        if not points:
            raise ValueError(f"empty {layer} context geometry")
        result.extend((coordinates(point), properties) for point in points)
    return result


def ais_observability(path, ais, metadata):
    """Sample only AIS pixels: preprocess mask value 1 is radar-valid sea."""
    positions = [coordinates([row["lon"], row["lat"]]) for row in ais]
    observable = []
    with rasterio.open(path) as mask:
        if mask.count != 1 or mask.crs is None:
            raise ValueError("mask.tif must have one band and a CRS")
        validate_tags(mask.tags(), metadata, "mask.tif", required=True)
        if not positions:
            return []
        xs, ys = transform("EPSG:4326", mask.crs, *zip(*positions))
        for x, y in zip(xs, ys):
            if not math.isfinite(x) or not math.isfinite(y):
                observable.append(False)
                continue
            row, col = mask.index(x, y)
            if not (0 <= row < mask.height and 0 <= col < mask.width):
                observable.append(False)
                continue
            pixel = mask.read(1, window=Window(col, row, 1, 1), masked=True)[0, 0]
            observable.append(not np.ma.is_masked(pixel) and bool(pixel == 1))
    return observable


def match_features(radar, ais, settings, ports=(), ignore=(), ais_observable=None,
                   coverage_reports=None):
    """Maximise in-gate pairs, then minimise their total great-circle distance.

    Pairing precedes context classification. Only unpaired detections can be
    ignored/port/dark. A detection near AIS already assigned elsewhere is
    unmatched_radar, since silence cannot be inferred from that competition.
    Only observable AIS participates in pairing, darkness or spoofing searches.
    The scene CLI supplies mask membership; direct callers may supply prefiltered AIS.
    """
    radar_ids = [feature.get("id", feature["properties"].get("id")) for feature in radar]
    if (any(not isinstance(value, str) or not value for value in radar_ids)
            or len(set(radar_ids)) != len(radar_ids)):
        raise ValueError("radar detections need unique nonempty string IDs")
    radar_positions = []
    for feature in radar:
        if feature["geometry"]["type"] != "Point":
            raise ValueError("radar detections must use Point geometry")
        radar_positions.append(coordinates(feature["geometry"]["coordinates"]))
    ais_positions = [coordinates([row["lon"], row["lat"]]) for row in ais]
    mmsis = [row["mmsi"] for row in ais]
    if any(type(value) is not int or value <= 0 for value in mmsis) or len(set(mmsis)) != len(mmsis):
        raise ValueError("AIS needs one row per positive integer MMSI")
    for row in ais:
        length = row["length"]
        if length is not None and (type(length) not in (int, float)
                                   or not math.isfinite(length) or length <= 0):
            raise ValueError("AIS length must be positive metres or null for unknown")
    if ais_observable is None:
        ais_observable = [True] * len(ais)
    if len(ais_observable) != len(ais) or any(type(value) is not bool for value in ais_observable):
        raise ValueError("AIS observability needs one boolean per AIS row")
    excluded_ais = [row for row, visible in zip(ais, ais_observable) if not visible]
    ais = [row for row, visible in zip(ais, ais_observable) if visible]
    ais_positions = [position for position, visible in zip(ais_positions, ais_observable) if visible]
    # Direct callers can supply raw reports (including repeated MMSIs). Without
    # them only the explicitly supplied observable rows demonstrate reception.
    reception = ais if coverage_reports is None else coverage_reports
    coverage_counts = np.zeros(len(radar), dtype=int)
    # Bound memory even for dense scene windows; never build radar x all reports.
    for offset in range(0, len(reception), 1000):
        positions = [coordinates([r["lon"], r["lat"]]) for r in reception[offset:offset + 1000]]
        coverage_counts += np.count_nonzero(
            distance_matrix(radar_positions, positions) <= settings["coverage_radius_m"], axis=1)
    distances = distance_matrix(radar_positions, ais_positions)
    gate = settings["max_distance_m"]
    # One infeasible edge costs more than every feasible edge combined.
    # All assignments have min(shape) edges, so feasible pair count wins first.
    penalty = (min(distances.shape) + 1) * gate
    costs = np.where(distances <= gate, distances, penalty)
    rows, cols = linear_sum_assignment(costs)
    pairs = {int(i): int(j) for i, j in zip(rows, cols)
             if distances[i, j] <= settings["max_distance_m"]}
    paired_ais = set(pairs.values())
    unmatched = [i for i in range(len(radar)) if i not in pairs]
    port_points = context_points(ports, "ports")
    ignore_points = context_points(ignore, "ignore")
    port_distances = distance_matrix(radar_positions, [point for point, _ in port_points])
    ignore_distances = distance_matrix(radar_positions, [point for point, _ in ignore_points])
    features = []
    for i, feature in enumerate(radar):
        properties = dict(feature["properties"], detection_id=radar_ids[i], source="radar",
                          mmsi=None, distance_m=None,
                          ais_coverage_reports=int(coverage_counts[i]))
        if ais:
            nearest = int(np.argmin(distances[i]))
            properties.update(nearest_ais_mmsi=ais[nearest]["mmsi"],
                              nearest_ais_distance_m=float(distances[i, nearest]))
        if i in pairs:
            j = pairs[i]
            properties.update(category="matched", mmsi=ais[j]["mmsi"],
                              distance_m=float(distances[i, j]), ais=dict(ais[j]))
        else:
            ignored = [j for j, (_, item) in enumerate(ignore_points)
                       if ignore_distances[i, j] <= item["radius_m"]]
            near_ports = [j for j in range(len(port_points))
                          if port_distances[i, j] <= settings["port_radius_m"]]
            if ignored:
                j = min(ignored, key=lambda j: ignore_distances[i, j])
                properties.update(category="ignored", exclusion=ignore_points[j][1],
                                  exclusion_distance_m=float(ignore_distances[i, j]))
            elif near_ports:
                j = min(near_ports, key=lambda j: port_distances[i, j])
                properties.update(category="port", exclusion=port_points[j][1],
                                  exclusion_distance_m=float(port_distances[i, j]))
            elif ais and float(np.min(distances[i])) <= settings["max_distance_m"]:
                properties["category"] = "unmatched_radar"
            else:
                properties["category"] = (
                    "dark" if len(reception) >= settings["min_coverage_reports"]
                    and coverage_counts[i] > 0 else "no_ais_coverage")
        features.append(dict(type="Feature", id=radar_ids[i], geometry=feature["geometry"],
                             properties=properties))
    for j, row in enumerate(ais):
        if j in paired_ais:
            continue
        properties = dict(row, source="ais", distance_m=None, length_unknown=row["length"] is None,
                          nearest_unmatched_radar_id=None, nearest_unmatched_radar_distance_m=None)
        if unmatched:
            nearest = min(unmatched, key=lambda i: distances[i, j])
            properties.update(nearest_unmatched_radar_id=radar_ids[nearest],
                              nearest_unmatched_radar_distance_m=float(distances[nearest, j]))
        if row["length"] is None or row["length"] < settings["small_length_m"]:
            properties["category"] = "ais_only_small"
        elif (row["length"] > settings["spoof_min_length_m"] and unmatched
              and properties["nearest_unmatched_radar_distance_m"] <= settings["spoof_radius_m"]):
            properties["category"] = "suspected_spoofing"
        else:
            properties["category"] = "ais_only"
        features.append(dict(type="Feature", id=f"ais-{row['mmsi']}", properties=properties,
                             geometry=dict(type="Point", coordinates=[row["lon"], row["lat"]])))
    for row in excluded_ais:
        features.append(dict(type="Feature", id=f"ais-{row['mmsi']}",
                             properties=dict(row, source="ais", category="not_observable",
                                             distance_m=None, length_unknown=row["length"] is None,
                                             nearest_unmatched_radar_id=None,
                                             nearest_unmatched_radar_distance_m=None),
                             geometry=dict(type="Point", coordinates=[row["lon"], row["lat"]])))
    return features


def utc_time(value):
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("acquisition time must include a timezone")
    return parsed.astimezone(timezone.utc)


def read_collection(path):
    with path.open() as source:
        collection = json.load(source)
    if (collection.get("type") != "FeatureCollection"
            or not isinstance(collection.get("features"), list)
            or any(feature.get("type") != "Feature" for feature in collection["features"])):
        raise ValueError(f"{path.name} must contain a GeoJSON FeatureCollection")
    return collection


def read_inputs(run, metadata):
    """Check detect start/end and task-007 AIS target/row/Parquet provenance."""
    detections = read_collection(run / "detect.geojson")
    for item in [detections] + [feature["properties"] for feature in detections["features"]]:
        if item.get("scene_id") != metadata["scene_id"]:
            raise ValueError("detect.geojson scene_id missing or disagrees with requested scene")
        for key in ("acquisition_time", "acquisition_end"):
            if key not in item or utc_time(item[key]) != utc_time(metadata[key]):
                raise ValueError(f"detect.geojson {key} missing or disagrees with product name")
    table = pq.read_table(run / "ais_at_scene.parquet")
    required = {"mmsi": pa.int64(), "lon": pa.float64(), "lat": pa.float64(),
                "length": pa.float64(), "scene_id": pa.string(),
                "acquisition_time_utc": pa.timestamp("us", tz="UTC")}
    for key, kind in required.items():
        if key not in table.column_names or table.schema.field(key).type != kind:
            raise ValueError(f"ais_at_scene.parquet requires task-007 column {key}: {kind}")
    tags = table.schema.metadata or {}
    if tags.get(b"scene_id") != metadata["scene_id"].encode():
        raise ValueError("AIS Parquet scene_id missing or disagrees with requested scene")
    if b"acquisition_time_utc" not in tags:
        raise ValueError("AIS Parquet acquisition_time_utc missing")
    target = utc_time(tags[b"acquisition_time_utc"].decode())
    # Product-name times have whole-second precision; task 007 may use the
    # catalogue's finer-precision midpoint. Require it to lie inside the pass.
    if not utc_time(metadata["acquisition_time"]) <= target <= utc_time(metadata["acquisition_end"]):
        raise ValueError("AIS acquisition_time_utc is outside product acquisition interval")
    rows = table.to_pylist()
    for row in rows:
        if row["scene_id"] != metadata["scene_id"]:
            raise ValueError("AIS row scene_id disagrees with requested scene")
        if row["acquisition_time_utc"] is None or utc_time(row["acquisition_time_utc"]) != target:
            raise ValueError("AIS row acquisition_time_utc disagrees with Parquet metadata")
        row["acquisition_time_utc"] = target.isoformat()
    return detections["features"], rows, dict(metadata, acquisition_time_utc=target.isoformat())


def read_context(data):
    layers, details, paths = {}, {}, []
    for layer in ("ports", "ignore"):
        path = data / "context" / f"{layer}.geojson"
        if path.exists():
            collection = read_collection(path)
            layers[layer] = collection["features"]
            paths.append(path)
            details[layer] = dict(present=True, feature_count=len(layers[layer]),
                                 source=collection.get("source"),
                                 placeholder=collection.get("source") == "placeholder" or any(
                                     feature["properties"].get("placeholder", False)
                                     or feature["properties"].get("source") == "placeholder"
                                     for feature in layers[layer]))
        else:
            layers[layer] = []
            details[layer] = dict(present=False, feature_count=0, source=None, placeholder=False)
    return layers, details, paths


def reception_coverage(data, metadata, config_path):
    """Raw reports inside the unbuffered footprint, not projected ship positions."""
    from maris.ais_lookup import resolve_scene
    from shapely.geometry import Point, shape
    from shapely.prepared import prep

    archive = data / "ais" / "ais.sqlite"
    config = yaml.safe_load(Path(config_path).read_text())
    target = utc_time(metadata["acquisition_time_utc"])
    padding = timedelta(minutes=config["ais_lookup"]["window_minutes"])
    low, high = target - padding, target + padding
    inputs, reports = [], []
    provenance = "unavailable (no AIS archive)"
    if archive.is_file():
        _, footprint, provenance = resolve_scene(data / "scenes.json", metadata["scene_id"],
                                                 input_files=inputs)
        polygon = prep(shape(footprint))
        with closing(sqlite3.connect(archive.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute("SELECT mmsi, timestamp_utc, lon, lat FROM positions "
                              "WHERE timestamp_utc >= ? AND timestamp_utc < ?",
                              ((low - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                               (high + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S")))
            for mmsi, stamp, lon, lat in rows:
                if low <= utc_time(stamp) <= high and polygon.covers(Point(lon, lat)):
                    reports.append(dict(mmsi=mmsi, lon=lon, lat=lat))
        inputs.append(str(archive))
    return reports, dict(reports=len(reports), distinct_mmsis=len({r["mmsi"] for r in reports}),
                         window_start_utc=low.isoformat(), window_end_utc=high.isoformat(),
                         archive_present=archive.is_file(), footprint_source=provenance), inputs


def write_quicklook(path, features, metadata, settings, context):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    figure = Figure(figsize=(settings["quicklook_width_inches"], settings["quicklook_height_inches"]),
                    dpi=settings["quicklook_dpi"], layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots()
    for category in CATEGORIES:
        points = [feature["geometry"]["coordinates"] for feature in features
                  if feature["properties"]["category"] == category]
        if points:
            lon, lat = zip(*points)
            axes.scatter(lon, lat, s=settings["marker_size"], c=settings["colours"][category],
                         label=f"{category} ({len(points)})")
    if features:
        axes.legend(fontsize="small")
    else:
        axes.text(.5, .5, "No radar detections or AIS positions", ha="center", va="center",
                  transform=axes.transAxes)
    axes.set(xlabel="Longitude (degrees)", ylabel="Latitude (degrees)")
    axes.set_title(f"{metadata['scene_id']}\nAIS at {metadata['acquisition_time_utc']}", fontsize=8)
    axes.grid(alpha=.3)
    missing = [layer for layer, detail in context.items() if not detail["present"]]
    notes = "Received AIS only; dark/spoofing labels are heuristic."
    if missing:
        notes += " Missing context: " + ", ".join(missing) + "."
    if any(detail["placeholder"] for detail in context.values()):
        notes += " Context includes placeholders."
    figure.supxlabel(notes, fontsize=7)
    figure.savefig(path, metadata={key: str(value) for key, value in metadata.items()})


def publish(stage, run):
    published = []
    try:
        for name in OUTPUTS:
            destination = run / name
            os.link(stage / name, destination)
            published.append(destination)
    except OSError:
        for destination in reversed(published):
            destination.unlink()
        raise


def match_scene(scene, data, config_path=ROOT / "config.yaml"):
    started = time.perf_counter()
    metadata = scene_metadata(scene)
    settings = load_settings(config_path)
    data = Path(data).resolve()
    run = data / "runs" / scene
    for name in OUTPUTS:
        if (run / name).exists() or (run / name).is_symlink():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    radar, ais, metadata = read_inputs(run, metadata)
    ais_observable = ais_observability(run / "mask.tif", ais, metadata)
    reception, coverage, coverage_paths = reception_coverage(data, metadata, config_path)
    layers, context, context_paths = read_context(data)
    features = match_features(radar, ais, settings, ports=layers["ports"], ignore=layers["ignore"],
                              ais_observable=ais_observable, coverage_reports=reception)
    coverage["reports_by_detection"] = {
        f["id"]: f["properties"]["ais_coverage_reports"] for f in features
        if f["properties"]["source"] == "radar"}
    for feature in features:
        feature["properties"].update(metadata)
    counts = {category: sum(feature["properties"]["category"] == category for feature in features)
              for category in CATEGORIES}
    summary = dict(metadata, step="match", counts_by_category=counts, radar_count=len(radar),
                   ais_count=len(ais), paired_count=counts["matched"], output_count=len(features),
                   ais_only_small_unknown_length_count=sum(
                       item["properties"]["category"] == "ais_only_small"
                       and item["properties"]["length_unknown"] for item in features),
                   thresholds=settings, context=context, coverage=coverage,
                   input_files=[str(run / "detect.geojson"), str(run / "ais_at_scene.parquet"),
                                str(run / "mask.tif")]
                               + [str(path) for path in context_paths] + coverage_paths,
                   config_file=str(Path(config_path).resolve()), output_files=list(OUTPUTS),
                   pairing="Hungarian minimum total great-circle distance, then reject above max_distance_m",
                   distance_model=dict(name="spherical haversine", earth_radius_m=EARTH_RADIUS_M),
                   distance_m="Accepted pair distance; null for unpaired positions. Nearest distances have named fields.",
                   observability_rule="Only mask.tif value 1 is observable sea; outside/zero/masked pixels are not_observable AIS, excluded from pairing and all neighbour searches.",
                   context_rule="Only unpaired radar: ignore before port; matched ships keep their pairing.",
                   spoofing_rule="Observable AIS only, length strictly above threshold; nearest of all unpaired radar within radius.",
                   time_rule="Detection start/end agree with product name; AIS target lies in acquisition interval.",
                   interpretation="Dark means no matching AIS where AIS was received; scene report threshold and local reception required. Heuristic, not proof.")
    with tempfile.TemporaryDirectory(prefix=".match-", dir=run) as temporary:
        stage = Path(temporary)
        (stage / "match.geojson").write_text(json.dumps(
            dict(type="FeatureCollection", **metadata, features=features), indent=2, allow_nan=False) + "\n")
        write_quicklook(stage / "match.png", features, metadata, settings, context)
        summary["runtime_seconds"] = time.perf_counter() - started
        (stage / "match.summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        publish(stage, run)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        summary = match_scene(args.scene, data_root(), args.config)
        print(json.dumps(summary, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, pa.ArrowException,
            rasterio.errors.RasterioError) as error:
        parser.exit(1, f"match: {error}\n")


if __name__ == "__main__":
    main()
