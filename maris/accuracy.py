"""Score detector precision and recall against held-out ship labels."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import tempfile
import time

import numpy as np
from scipy.optimize import linear_sum_assignment
from shapely import get_coordinates, union_all
from shapely.errors import GEOSException
from shapely.geometry import Point, shape
import yaml

from maris.match import EARTH_RADIUS_M, coordinates, distance_matrix, utc_time
from maris.preprocess import scene_metadata


ROOT = Path(__file__).resolve().parents[1]
SIZE_CLASSES = ("small", "medium", "large", "unknown")
SPLITS = ("test", "validation", "val", "train")


def load_settings(path=ROOT / "config.yaml"):
    settings = yaml.safe_load(Path(path).read_text())["accuracy"]
    for key in ("max_distance_m", "small_length_m", "large_length_m"):
        value = settings[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"invalid accuracy.{key}")
    if settings["small_length_m"] >= settings["large_length_m"]:
        raise ValueError("accuracy.small_length_m must be below large_length_m")
    return settings


def centre(feature):
    """GeoJSON Point or Polygon box; use the centre of the box bounds."""
    geometry = feature["geometry"]
    if geometry["type"] == "Point":
        return coordinates(geometry["coordinates"])
    if geometry["type"] != "Polygon":
        raise ValueError("ship geometry must be a Point or Polygon box")
    try:
        polygon = shape(geometry)
    except (GEOSException, IndexError, TypeError) as error:
        raise ValueError("invalid Polygon box") from error
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        raise ValueError("invalid Polygon box")
    for ring in geometry["coordinates"]:
        for point in ring:
            coordinates(point)
    west, south, east, north = polygon.bounds
    return coordinates([(west + east) / 2, (south + north) / 2])


def length_m(feature):
    value = feature["properties"].get("length_m")
    if value is not None and (type(value) not in (int, float)
                              or not math.isfinite(value) or value <= 0):
        raise ValueError("length_m must be positive finite metres or null")
    return value


def size_class(length, settings):
    if length is None:
        return "unknown"
    if length < settings["small_length_m"]:
        return "small"
    if length <= settings["large_length_m"]:
        return "medium"
    return "large"


def metrics(tp, fp, fn):
    return dict(tp=tp, fp=fp, fn=fn, misses=fn,
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None,
                f1=2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None)


def labelled_region(areas):
    """Validate WGS84 survey polygons; a boundary position is inside."""
    if isinstance(areas, dict) and areas.get("type") == "FeatureCollection":
        areas = areas.get("features")
    if not isinstance(areas, list) or not areas:
        raise ValueError("labelled_areas must contain nonempty area polygons")
    polygons = []
    for item in areas:
        try:
            polygon = shape(item["geometry"] if item.get("type") == "Feature" else item)
            coords = get_coordinates(polygon)
            if (polygon.geom_type not in ("Polygon", "MultiPolygon") or polygon.is_empty
                    or not polygon.is_valid or polygon.area <= 0 or not np.all(np.isfinite(coords))
                    or np.any(np.abs(coords[:, 0]) > 180) or np.any(np.abs(coords[:, 1]) > 90)):
                raise ValueError("invalid area polygon")
        except (GEOSException, AttributeError, KeyError, TypeError, ValueError, IndexError) as error:
            raise ValueError("labelled_areas must be valid WGS84 polygons") from error
        polygons.append(polygon)
    return union_all(polygons)


def score_features(detections, labels, settings, label_indices=None, labelled_areas=None):
    """Maximise in-gate pair count, then minimise their total haversine distance.

    Invalid edges have a constant cost exceeding any possible sum of valid
    edges. A rectangular Hungarian assignment therefore cannot sacrifice a
    valid pair to reduce distance. Match all labels first; when label_indices
    is supplied, score only those labels and their pairs, plus detections
    unmatched globally. Pairs belonging to other splits are excluded. With
    labelled_areas, remove outside detections first, and exclude neutral labels
    and their pairs. Assignment indices always refer to the input collections.
    """
    original_count = len(detections)
    source_indices = list(range(original_count))
    if labelled_areas is not None:
        region = labelled_region(labelled_areas)
        source_indices = [i for i, feature in enumerate(detections) if region.covers(Point(centre(feature)))]
        detections = [detections[i] for i in source_indices]
        if any(not region.covers(shape(feature["geometry"])) for feature in labels):
            raise ValueError("labels must be inside labelled_areas")
    classes = ([feature["properties"].get("class", "ship") for feature in labels]
               if labelled_areas is not None else ["ship"] * len(labels))
    if any(not isinstance(category, str) or category.strip().lower() not in ("ship", "platform", "unsure")
           for category in classes):
        raise ValueError("label class must be ship, platform or unsure")
    neutral_labels = {j for j, category in enumerate(classes) if category.strip().lower() != "ship"}
    positions = [[centre(item) for item in items] for items in (detections, labels)]
    lengths = [[length_m(item) for item in items] for items in (detections, labels)]
    distances = distance_matrix(*positions)
    gate = settings["max_distance_m"]
    costs = np.where(distances <= gate, distances, (min(distances.shape) + 1) * gate)
    rows, cols = linear_sum_assignment(costs)
    pairs = {int(i): int(j) for i, j in zip(rows, cols) if distances[i, j] <= gate}
    paired_labels = set(pairs.values())
    selected = set(range(len(labels)) if label_indices is None else label_indices)
    selected -= neutral_labels
    counts = {name: dict(tp=0, fp=0, fn=0) for name in SIZE_CLASSES}
    sources = {outcome: dict(label=0, detection=0, unknown=0) for outcome in ("tp", "fp", "fn")}
    records = []

    def record(outcome, detection_index=None, label_index=None):
        label_length = lengths[1][label_index] if label_index is not None else None
        detection_length = lengths[0][detection_index] if detection_index is not None else None
        value, source = ((label_length, "label") if label_length is not None else
                         (detection_length, "detection") if detection_length is not None else
                         (None, "unknown"))
        category = size_class(value, settings)
        counts[category][outcome] += 1
        sources[outcome][source] += 1
        records.append(dict(outcome=outcome, detection_index=source_indices[detection_index]
                            if detection_index is not None else None, label_index=label_index,
                            size_class=category, length_m=value, length_source=source,
                            distance_m=float(distances[detection_index, label_index])
                            if outcome == "tp" else None))

    for i in range(len(detections)):
        if i not in pairs or pairs[i] in selected:
            record("tp" if i in pairs else "fp", i, pairs.get(i))
    for j in sorted(selected):
        if j not in paired_labels:
            record("fn", label_index=j)
    tp = len(paired_labels & selected)
    fp = len(detections) - len(pairs)
    report = dict(overall=metrics(tp, fp, len(selected) - tp),
                  by_size={name: metrics(**count) for name, count in counts.items()},
                  length_sources=sources, assignments=records,
                  detection_count=tp + fp, label_count=len(selected),
                  excluded_detection_count=original_count - len(detections) + len(pairs) - tp)
    if labelled_areas is not None or neutral_labels:
        report.update(excluded_outside_labelled_areas_count=original_count - len(detections),
                      excluded_non_ship_detection_count=sum(j in neutral_labels for j in pairs.values()))
    return report


def read_collection(path):
    collection = json.loads(path.read_text())
    if (not isinstance(collection, dict) or collection.get("type") != "FeatureCollection"
            or not isinstance(collection.get("features"), list)):
        raise ValueError(f"{path}: expected a GeoJSON FeatureCollection")
    crs = collection.get("crs")
    if crs is not None and crs not in (
            {"type": "name", "properties": {"name": "EPSG:4326"}},
            {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}):
        raise ValueError(f"{path}: coordinates must be WGS84 longitude/latitude")
    identifiers = []
    for feature in collection["features"]:
        if (not isinstance(feature, dict) or feature.get("type") != "Feature"
                or not isinstance(feature.get("properties"), dict)
                or not isinstance(feature.get("geometry"), dict)):
            raise ValueError(f"{path}: expected Features with properties and geometry")
        identifier = feature.get("id")
        if identifier is not None:
            if type(identifier) not in (str, int) or identifier == "":
                raise ValueError(f"{path}: feature IDs must be nonempty strings or integers")
            identifiers.append(identifier)
    if len(set(identifiers)) != len(identifiers):
        raise ValueError(f"{path}: duplicate feature IDs")
    return collection


def validate_provenance(item, metadata, name, required=True):
    if not isinstance(item, dict):
        raise ValueError(f"{name}: expected metadata object")
    for key in ("scene_id", "acquisition_time", "acquisition_end"):
        if key not in item:
            if required and key != "acquisition_end":
                raise ValueError(f"{name}: missing {key}")
            continue
        matches = (item[key] == metadata[key] if key == "scene_id" else
                   utc_time(item[key]) == utc_time(metadata[key]))
        if not matches:
            raise ValueError(f"{name}: {key} disagrees with requested scene")


def select_labels(collection, split):
    declared = collection.get("split")
    if declared is not None and declared not in SPLITS:
        raise ValueError("labels collection split must be test, validation, val or train")
    selected, indices, counts = [], [], {}
    for index, feature in enumerate(collection["features"]):
        value = feature["properties"].get("split", declared)
        if value not in SPLITS:
            raise ValueError("each label needs an explicit split on its properties or collection")
        if declared is not None and value != declared:
            raise ValueError("label split disagrees with collection split")
        counts[value] = counts.get(value, 0) + 1
        if value == split:
            selected.append(feature)
            indices.append(index)
    if not selected and (collection["features"] or declared != split):
        raise ValueError(f"labels file has no labels declared for split {split}")
    return selected, indices, counts


def markdown_table(report):
    settings = report["thresholds"]
    names = dict(small=f"<{settings['small_length_m']:g} m",
                 medium=f"{settings['small_length_m']:g}–{settings['large_length_m']:g} m",
                 large=f">{settings['large_length_m']:g} m", unknown="Unknown length")
    lines = [f"# Detector accuracy: {report['method']}", "",
             f"Scene: {report['scene_id']}", f"Acquired: {report['acquisition_time']}",
             f"Labels: {report['labels_file']} (split: {report['split']})", ""]
    if report["training_score"]:
        lines += ["**TRAIN SPLIT — --allow-train enabled; not a held-out score.**", ""]
    lines += ["| Size | TP | FP | Misses (FN) | Precision | Recall | F1 |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for name, result in [("Overall", report["overall"])] + [
            (names[key], report["by_size"][key]) for key in SIZE_CLASSES]:
        values = [str(result[key]) for key in ("tp", "fp", "fn")]
        values += ["—" if result[key] is None else f"{result[key]:.3f}"
                   for key in ("precision", "recall", "f1")]
        lines.append("| " + " | ".join([name] + values) + " |")
    lines += ["", report["pairing_rule"], "", report["length_rule"], "", report["split_rule"], "",
              "Undefined metrics have no denominator (JSON null; table —).", ""]
    if "area_rule" in report:
        lines += [report["area_rule"], "",
                  f"Excluded outside labelled areas: {report['excluded_outside_labelled_areas_count']}; "
                  f"excluded platform/unsure matches: {report['excluded_non_ship_detection_count']}.", ""]
    return "\n".join(lines)


def output_names(method):
    return (f"accuracy_{method}.json", f"accuracy_{method}.md", "accuracy.summary.json")


def publish(stage, run, names):
    published = []
    try:
        for name in names:
            destination = run / name
            os.link(stage / name, destination)
            published.append(destination)
    except OSError:
        for destination in reversed(published):
            destination.unlink()
        raise


def accuracy_scene(scene, labels_path, data, split="test", method="cfar", allow_train=False,
                   config_path=ROOT / "config.yaml"):
    started = time.perf_counter()
    metadata = scene_metadata(scene)
    settings = load_settings(config_path)
    if method not in ("cfar", "yolo") or split not in SPLITS:
        raise ValueError("invalid method or split")
    if split == "train" and not allow_train:
        raise ValueError("refusing train split; use --allow-train to print a training score")
    run = Path(data) / "runs" / scene
    names = output_names(method)
    for name in names:
        if (run / name).exists() or (run / name).is_symlink():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    labels_path = Path(labels_path).resolve()
    detection_path = run / "detect.geojson"
    detections, collection = read_collection(detection_path), read_collection(labels_path)
    for name, item in (("detections", detections), ("labels", collection)):
        validate_provenance(item, metadata, name)
        for feature in item["features"]:
            validate_provenance(feature["properties"], metadata, name, required=False)
    input_files = [str(detection_path), str(labels_path)]
    summary_path = run / "detect.summary.json"
    declared_method = detections.get("method")
    if summary_path.exists():
        summary = json.loads(summary_path.read_text())
        validate_provenance(summary, metadata, "detect summary")
        if summary.get("method") != method:
            raise ValueError("detect summary method disagrees with requested method")
        declared_method = summary["method"]
        input_files.append(str(summary_path))
    if detections.get("method", method) != method or (
            not detections["features"] and declared_method != method):
        raise ValueError("detections need method provenance agreeing with requested method")
    for feature in detections["features"]:
        if feature["geometry"].get("type") != "Point":
            raise ValueError("detector positions must be Point geometry")
        if feature["properties"].get("method", declared_method) != method:
            raise ValueError("detection method disagrees with requested method")
    _, indices, split_counts = select_labels(collection, split)
    labels = collection["features"]
    if "labelled_areas" in collection and collection["labelled_areas"] is None:
        raise ValueError("labelled_areas must contain nonempty area polygons")
    report = score_features(detections["features"], labels, settings, label_indices=indices,
                            labelled_areas=collection.get("labelled_areas"))
    for record in report["assignments"]:
        i, j = record["detection_index"], record["label_index"]
        record["detection_id"] = detections["features"][i].get("id", f"detection-{i}") if i is not None else None
        record["label_id"] = labels[j].get("id", f"label-{j}") if j is not None else None
    report.update(metadata, step="accuracy", method=method, split=split,
                  allow_train=allow_train, training_score=split == "train", labels_file=str(labels_path),
                  labels_file_count=len(collection["features"]), label_split_counts=split_counts,
                  detections_file_count=len(detections["features"]),
                  input_files=input_files, output_files=list(names), thresholds=settings,
                  config_file=str(Path(config_path).resolve()),
                  pairing_rule=(f"Hungarian one-to-one: maximise pairs within {settings['max_distance_m']:g} m "
                                "inclusive, then minimise total great-circle distance."),
                  distance_model=dict(name="spherical haversine", earth_radius_m=EARTH_RADIUS_M),
                  length_rule=("Size uses label length_m when present, otherwise detection length_m. "
                               "FP use detection length; misses without label length are unknown. "
                               "Polygon positions use box bounds centres; no length inferred from geometry."),
                  split_rule=("Match all scene detections against all labels before selecting a split. "
                              "Score only selected-split pairs and misses, plus detections unmatched globally. "
                              "Pairs from other splits are excluded; detection_count counts scored detections. "
                              "Labels must cover the full evaluated scene for meaningful precision. "
                              "Split declarations are supplied by the label author; training history is not verified."),
                  runtime_seconds=time.perf_counter() - started)
    if "labelled_areas" in collection:
        report["labelled_areas"] = collection["labelled_areas"]
        report["area_rule"] = ("Score only detection positions covered by labelled_areas, including boundaries. "
                               "Outside detections are excluded before matching. Platform/unsure labels and "
                               "their one-to-one matches contribute neither TP, FP nor FN. Only labelled "
                               "areas require complete ship labels.")
        report["split_rule"] = report["split_rule"].replace(
            "Match all scene detections", "Match detections inside labelled areas").replace(
            "Labels must cover the full evaluated scene for meaningful precision.",
            "Labels must cover all labelled areas for meaningful precision.")
    with tempfile.TemporaryDirectory(prefix=".accuracy-", dir=run) as temporary:
        stage = Path(temporary)
        encoded = json.dumps(report, indent=2, allow_nan=False) + "\n"
        (stage / names[0]).write_text(encoded)
        (stage / names[1]).write_text(markdown_table(report))
        # The inspector needs counts/provenance, not the potentially large assignment list.
        small_summary = {key: value for key, value in report.items() if key != "assignments"}
        (stage / names[2]).write_text(json.dumps(small_summary, indent=2, allow_nan=False) + "\n")
        publish(stage, run, names)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--split", choices=SPLITS, default="test")
    parser.add_argument("--method", choices=("cfar", "yolo"), default="cfar")
    parser.add_argument("--allow-train", action="store_true")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        report = accuracy_scene(args.scene, args.labels, os.environ["MARIS_DATA"], args.split,
                                args.method, args.allow_train, args.config)
        print(json.dumps(report, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"accuracy: {error}\n")


if __name__ == "__main__":
    main()
