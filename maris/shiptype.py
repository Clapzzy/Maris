"""Conservative vessel types from AIS, then radar model heads, then size.

ITU AIS ship_type table used here (task 040): 30 fishing; 31–32 towing;
36 sailing / 37 pleasure; 52 tug; 60–69 passenger; 70–79 cargo; 80–89 tanker.
Service codes: 33 dredging, 34 diving, 50 pilot, 51 SAR, 53 port tender,
54 anti-pollution, 55 law enforcement, 58 medical, 59 noncombatant.
20–29 WIG, 35 military, 40–49 high-speed craft and 90–99 other map to other.
0/unavailable, reserved and invalid codes remain unknown. AIS declarations
are not independent verification. Size alone never separates cargo/tanker
or fishing/service/pleasure, so ambiguous size classes remain unknown.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import time

import yaml

from maris.preprocess import scene_metadata
from maris.scene_id import acquisition_in_interval, canonical

ROOT = Path(__file__).resolve().parents[1]
CLASSES = ("cargo", "tanker", "fishing", "passenger", "tug/service", "pleasure",
           "other", "unknown", "merchant")
OUTPUTS = ("shiptype.geojson", "shiptype.summary.json")


def load_settings(path=ROOT / "config.yaml"):
    settings = yaml.safe_load(Path(path).read_text())["shiptype"]
    for key in ("small_length_m", "service_length_m", "large_length_m", "model_match_distance_m"):
        if type(settings[key]) not in (float, int) or not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"invalid shiptype.{key}")
    if not settings["small_length_m"] < settings["service_length_m"] < settings["large_length_m"]:
        raise ValueError("shiptype length thresholds must increase")
    value = settings["fishing_threshold"]
    if type(value) not in (float, int) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("invalid shiptype.fishing_threshold")
    return settings


def ais_class(code):
    if isinstance(code, bool):
        return "unknown"
    try:
        numeric = float(code)
        code = int(numeric)
    except (TypeError, ValueError, OverflowError):
        return "unknown"
    if code != numeric:
        return "unknown"
    if code == 30:
        return "fishing"
    if code in {31, 32, 33, 34, 50, 51, 52, 53, 54, 55, 58, 59}:
        return "tug/service"
    if code in {36, 37}:
        return "pleasure"
    for start, end, name in ((60, 69, "passenger"), (70, 79, "cargo"), (80, 89, "tanker")):
        if start <= code <= end:
            return name
    if 20 <= code <= 29 or code == 35 or 40 <= code <= 49 or 90 <= code <= 99:
        return "other"
    return "unknown"


def probability(value):
    if isinstance(value, bool):
        return float(value)
    if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1:
        return float(value)
    return None


def positive_length(*values):
    for value in values:
        if type(value) in (int, float) and math.isfinite(value) and value > 0:
            return float(value)
    return None


def has_model_method(properties):
    return str(properties.get("method", "")).startswith(("xview3:", "hybrid:"))


def classify(properties, settings, static=None, model=None):
    """Return type fields only; never use the nearest unpaired AIS identity."""
    ais = properties.get("ais") or properties
    has_ais = properties.get("mmsi") is not None and properties.get("category") not in {
        "dark", "unmatched_radar", "port", "ignored"}
    if has_ais:
        # The database is the latest archive snapshot, as in ais_lookup.
        code = (static or {}).get("ship_type")
        kind = ais_class(code)
        if kind == "unknown":
            code = ais.get("ship_type")
            kind = ais_class(code)
        if kind != "unknown":
            return dict(type_class=kind, type_source="ais", type_confidence="high",
                        type_label=f"likely {kind} (AIS)", type_ais_code=int(float(code)))
    evidence = model if model is not None else properties
    vessel = probability(evidence.get("is_vessel"))
    fishing = probability(evidence.get("is_fishing"))
    if (has_model_method(evidence) and vessel is not None
            and vessel > settings["fishing_threshold"] and fishing is not None):
        kind = "fishing" if fishing > settings["fishing_threshold"] else "unknown"
        score = probability(evidence.get("fishing_score" if kind == "fishing" else "vessel_score"))
        if score is None:
            score = probability(evidence.get("score"))
        # A boolean classification is evidence, but is not itself a model score.
        if score is not None:
            return dict(type_class=kind, type_source="xview3", type_confidence=score,
                        type_label=("probably fishing (radar model)" if kind == "fishing" else
                                    "vessel; type unknown (radar model)"))
    length = positive_length(properties.get("length_m"), ais.get("length") if has_ais else None,
                             (static or {}).get("length") if has_ais else None)
    label = "type unknown (size only; length unavailable)"
    if length is not None:
        if length < settings["small_length_m"]:
            label = "small: pleasure or fishing (size only)"
        elif length <= settings["service_length_m"]:
            label = "fishing or service (size only)"
        elif length > settings["large_length_m"]:
            label = "large: cargo or tanker (size only)"
        else:
            label = "type unknown (size only)"
    return dict(type_class="unknown", type_source="size", type_confidence="low", type_label=label)


def with_type_text(text, properties):
    """Append the cached evidence wording once, preserving points and draft text."""
    label = properties.get("type_label")
    if not label or properties.get("type_source") not in {"ais", "xview3", "size", "classify"}:
        return text
    if isinstance(text, list):
        return text if label in text else [*text, label]
    return str(text) if label in str(text) else f"{text}; {label}"


def feature_id(feature):
    props = feature["properties"]
    return feature.get("id", props.get("detection_id", props.get("id")))


def read_scene(path, scene):
    """Require identified WGS84 points and provenance on the file and each ship."""
    document = json.loads(Path(path).read_text())
    if document.get("type") != "FeatureCollection" or not isinstance(document.get("features"), list):
        raise ValueError(f"{path}: expected FeatureCollection")
    crs = document.get("crs", {}).get("properties", {}).get("name")
    if crs not in (None, "EPSG:4326", "urn:ogc:def:crs:OGC:1.3:CRS84", "urn:ogc:def:crs:EPSG::4326"):
        raise ValueError(f"{path}: expected WGS84")
    seen = set()
    for record in (document, *(f["properties"] for f in document["features"])):
        if (record.get("scene_id") != scene or record.get("product_name", scene) != scene
                or not record.get("acquisition_time")
                or not acquisition_in_interval(record["acquisition_time"], scene)):
            raise ValueError(f"{path}: scene provenance disagrees or is missing")
    for feature in document["features"]:
        ident = feature_id(feature)
        if not isinstance(ident, str) or not ident or ident in seen:
            raise ValueError(f"{path}: ships need unique string IDs")
        seen.add(ident)
        geometry = feature.get("geometry") or {}
        coords = geometry.get("coordinates", [])
        if (feature.get("type") != "Feature" or geometry.get("type") != "Point" or len(coords) != 2
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in coords)
                or not (-180 <= coords[0] <= 180 and -90 <= coords[1] <= 90)):
            raise ValueError(f"{path}: expected finite WGS84 Point")
    return document


def shared_root(data):
    """Tagged detector runs share the original archive without linking AIS."""
    data = Path(data)
    return data.parent.parent if data.parent.name == "detectors" and data.name in {"xview3", "hybrid"} else data


def read_static(path, features):
    if not path.is_file():
        return {}
    ids = {str(f["properties"]["mmsi"]) for f in features if f["properties"].get("mmsi") is not None}
    result = {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        for mmsi in sorted(ids):
            row = connection.execute(
                "SELECT mmsi, ship_type, name, length FROM static_data WHERE mmsi = ?", (mmsi,)).fetchone()
            if row is not None:
                result[mmsi] = dict(row)
    return result


def select_model(data, scene, explicit=None):
    """Prefer native heads, then tagged xView3, hybrid, then named trial files.

    One file is selected, never mixed model ensembles. --model-file pins a trial.
    """
    run = Path(data) / "runs" / scene
    shared = shared_root(data)
    paths = ([Path(explicit)] if explicit is not None else [
        run / "detect.geojson",
        shared / "detectors" / "xview3" / "runs" / scene / "detect.geojson",
        shared / "detectors" / "hybrid" / "runs" / scene / "detect.geojson",
        *sorted((shared / "runs" / scene).glob("detections_xview3*.geojson")),
    ])
    for path in dict.fromkeys(paths):
        if explicit is not None or path.is_file():
            document = read_scene(path, scene)
            if explicit is not None or any(has_model_method(f["properties"])
                    and f["properties"].get("is_fishing") is not None for f in document["features"]):
                return path, document["features"]
    return None, []


def associate_models(features, models, distance_m):
    """Only unique one-to-one neighbours inside the geodesic gate are evidence.

    A sparse ECEF chord search bounds memory; final distances are WGS84 geodesic.
    IDs in independent detector runs are ordinal, and never identify a ship.
    """
    from pyproj import Geod, Transformer
    from scipy.spatial import cKDTree

    if not features or not models:
        return {}
    transform = Transformer.from_crs(4979, 4978, always_xy=True)
    geod = Geod(ellps="WGS84")
    positions = [f["geometry"]["coordinates"] for f in models]
    tree = cKDTree([transform.transform(*p, 0) for p in positions])
    pairs = {}
    uses = Counter()
    for index, feature in enumerate(features):
        point = feature["geometry"]["coordinates"]
        nearby = tree.query_ball_point(transform.transform(*point, 0), distance_m)
        nearby = [j for j in nearby if abs(geod.inv(*point, *positions[j])[2]) <= distance_m]
        for j in nearby:
            uses[j] += 1
        if len(nearby) == 1:
            pairs[index] = nearby[0]
    return {i: models[j] for i, j in pairs.items() if uses[j] == 1}


def shiptype(scene, data_dir, config_path=ROOT / "config.yaml", model_file=None):
    started = time.perf_counter()
    scene = canonical(scene)
    data = Path(data_dir)
    run = data / "runs" / scene
    for name in OUTPUTS:
        if (run / name).exists() or (run / name).is_symlink():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    settings = load_settings(config_path)
    source = run / ("risk.geojson" if (run / "risk.geojson").is_file() else "match.geojson")
    document = read_scene(source, scene)
    metadata = dict(scene_metadata(scene), product_name=scene,
                    acquisition_time=document["acquisition_time"])
    archive = shared_root(data) / "ais" / "ais.sqlite"
    static = read_static(archive, document["features"])
    model_path, models = select_model(data, scene, model_file)
    associated = associate_models(document["features"], models, settings["model_match_distance_m"])
    from maris.classify import ship_evidence
    classifier, classifier_gate = ship_evidence(run, scene, config_path)
    result = deepcopy(document)
    result.update(metadata)
    for index, feature in enumerate(result["features"]):
        props = feature["properties"]
        record = static.get(str(props.get("mmsi")))
        fields = classify(props, settings, static=record)
        # Native heads on this detection take precedence over another detector.
        if fields["type_source"] == "size" and index in associated:
            evidence = associated[index]
            fields = classify(props, settings, static=record, model=evidence["properties"])
            if fields["type_source"] == "xview3":
                fields.update(type_model_file=str(model_path), type_model_id=feature_id(evidence))
        cached = classifier.get(feature_id(feature))
        if (fields["type_source"] == "size" and cached is not None
                and cached.get("geometry") == feature["geometry"]):
            evidence = cached["properties"]
            kind = evidence["type_model"]
            fields = dict(type_class=kind, type_source="classify",
                          type_confidence=evidence["type_model_score"],
                          type_label=f"probable type: {kind} (experimental)",
                          type_model_file=str(run / "classify.geojson"),
                          type_model_id=feature_id(cached))
        props.update(metadata, **fields)
        if "reasons" in props:
            props["reasons"] = with_type_text(props["reasons"], fields)
    features = result["features"]
    inputs = [str(source)] + ([str(archive)] if archive.is_file() else []) + ([str(model_path)] if model_path else [])
    inputs += [str(run / name) for name in ("classify.geojson", "classify.summary.json") if (run / name).is_file()]
    summary = dict(metadata, step="shiptype", count=len(features),
        counts_by_type=dict(Counter(f["properties"]["type_class"] for f in features)),
        counts_by_source=dict(Counter(f["properties"]["type_source"] for f in features)),
        thresholds=settings, input_files=inputs, output_files=list(OUTPUTS),
        config_file=str(Path(config_path).resolve()), model_file=str(model_path) if model_path else None,
        model_associations=len(associated),
        classifier_gate=classifier_gate,
        classifier_limitations="OpenSARShip Chinese ports; Black Sea domain shift unmeasured",
        confidence_rule="AIS=high (declared, not verified); xView3=head score, else centre score (uncalibrated); classifier=softmax (uncalibrated); size=low",
        size_rule="ambiguous groups retain type_class=unknown; see type_label",
        ais_static_rule="latest archive snapshot, not historical metadata",
        model_selection_rule="native heads, then first available: detect, tagged xview3, tagged hybrid, sorted trials; --model-file overrides external selection",
        warnings=(["AIS archive unavailable; using retained AIS metadata"] if not archive.is_file() else [])
                 + (["No external xView3 heads; using native heads or size"] if model_path is None else []))
    with tempfile.TemporaryDirectory(prefix=".shiptype-", dir=run) as temporary:
        stage = Path(temporary)
        (stage / OUTPUTS[0]).write_text(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n")
        summary["runtime_seconds"] = time.perf_counter() - started
        (stage / OUTPUTS[1]).write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        linked = []
        try:
            for name in OUTPUTS:
                os.link(stage / name, run / name)
                linked.append(run / name)
        except OSError:
            for path in reversed(linked):
                path.unlink()
            raise
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--model-file", type=Path, help="pin a scene-tagged xView3 GeoJSON")
    args = parser.parse_args(argv)
    try:
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        summary = shiptype(args.scene, os.environ["MARIS_DATA"], args.config, args.model_file)
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as error:
        parser.exit(1, f"shiptype: {error}\n")
    print(json.dumps(summary, allow_nan=False))


if __name__ == "__main__":
    main()
