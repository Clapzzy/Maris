"""Read the cached pitch artifacts; prepare radar overlays only via the offline CLI."""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import yaml

from maris.scene_id import acquisition_in_interval, data_root
ROOT = Path(__file__).resolve().parents[1]
STEPS = ("preprocess", "detect", "ais_lookup", "match", "risk", "alerts")
SHIP_FILES = ("risk.geojson", "match.geojson", "detect.geojson")
COLORS = {"low": "green", "medium": "orange", "high": "red"}
DEMO_STEPS = (("scene", "The radar scene"), ("detections", "Radar detections"),
              ("ais", "Compare with AIS"), ("risk", "Infrastructure and risk"),
              ("alert", "Draft for review"))
DETECTOR_LABELS = {"cfar": "CFAR", "xview3": "xView3", "hybrid": "Hybrid"}
REPLAY_SUMMARY_MAX_BYTES = 1024 * 1024


def demo_options(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Cached Maris replay")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--scene")
    options, _ = parser.parse_known_args(argv)
    return options


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_settings(path=ROOT / "config.yaml"):
    return yaml.safe_load(Path(path).read_text())


def scene_time(scene):
    match = re.fullmatch(r"S1[ABCD]_[A-Z0-9_]+_(\d{8}T\d{6})_\d{8}T\d{6}_\d{6}_[0-9A-F]{6}_[0-9A-F]{4}", scene)
    if not match:
        raise ValueError(f"not an official Sentinel-1 product name: {scene}")
    return datetime.strptime(match[1], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)


def run_path(data_dir, scene):
    scene_time(scene)
    path = Path(data_dir) / "runs" / scene
    if path.resolve().parent != (Path(data_dir) / "runs").resolve():
        raise ValueError("scene folder escapes runs")
    return path


def discover_scenes(data_dir):
    runs = Path(data_dir) / "runs"
    scenes = []
    for folder in sorted(runs.iterdir(), reverse=True) if runs.is_dir() else []:
        if not folder.is_dir():
            continue
        try:
            run_path(data_dir, folder.name)
        except ValueError:
            continue
        files = [p.name for p in folder.iterdir() if p.is_file()]
        if any(name in files for name in SHIP_FILES) or any(
                name.endswith((".summary.json", ".parquet", ".tif", ".png")) for name in files):
            scenes.append({"scene_id": folder.name, "has_risk": "risk.geojson" in files})
    return sorted(scenes, key=lambda item: not item["has_risk"])


def detector_roots(data_dir, scene):
    """Offer only finished tagged pipelines; the ordinary root stays CFAR."""
    run_path(data_dir, scene)
    roots = {"cfar": Path(data_dir)}
    for method in ("xview3", "hybrid"):
        candidate = Path(data_dir) / "detectors" / method
        run = run_path(candidate, scene)
        try:
            summary = read_json(run / "run.summary.json")
            detected = read_json(run / "detect.summary.json")
            for document in (summary, detected):
                check_provenance(document, scene, run)
                if document.get("scene_id") != scene or document.get("product_name", scene) != scene:
                    raise ValueError("tagged result needs matching scene provenance")
            if (summary.get("status") != "ok" or summary.get("detector") != method
                    or summary.get("thresholds", {}).get("method") != method
                    or not detected.get("method", "").startswith(method + ":")):
                continue
            required = ("detect.geojson", "match.geojson", "risk.geojson",
                        "alerts/alerts.json", "app.png", "demo-radar-focus.png")
            if all((run / name).is_file() for name in required):
                roots[method] = candidate
        except (OSError, ValueError, KeyError, TypeError):
            # A running, failed or damaged variant must not masquerade as ready.
            continue
    return roots


def select_detector(data_dir, scene):
    """Shared Demo/Explore switch; rendering reads precomputed files only."""
    import streamlit as st

    roots = detector_roots(data_dir, scene)
    key = f"detector_{scene}"
    if st.session_state.get(key) not in roots:
        st.session_state[key] = "cfar"
    method = st.selectbox("Detector", list(roots), format_func=DETECTOR_LABELS.__getitem__, key=key)
    st.text(f"Detector: {DETECTOR_LABELS[method]}")
    return roots[method]


def check_provenance(document, scene, source):
    name = document.get("scene_id", document.get("product_name"))
    if name is not None and name != scene:
        raise ValueError(f"{source}: scene provenance disagrees with {scene}")
    # AIS lookup uses acquisition_time_utc for the midpoint. Preserve it separately.
    stamp = document.get("acquisition_time")
    if stamp and not acquisition_in_interval(stamp, scene):
        raise ValueError(f"{source}: acquisition_time disagrees with product name")


def load_collection(path, scene=None):
    document = read_json(path)
    if document.get("type") != "FeatureCollection":
        raise ValueError(f"{path}: expected FeatureCollection")
    if scene:
        check_provenance(document, scene, path)
        for feature in document["features"]:
            check_provenance(feature.get("properties") or {}, scene, path)
    return document


def summary_counts(summary):
    for key in ("counts_by_category", "category_counts", "counts"):
        value = summary.get(key)
        if isinstance(value, dict):
            return value
    return {}


def replay_summary_counts(data_dir, scene):
    """Read aggregate evidence independently of the full replay."""
    run = run_path(data_dir, scene)
    summaries = {}
    for step in ("match", "alerts"):
        name = f"{step}.summary.json"
        try:
            path = safe_asset(run, name)
            if path is None or (run / name).is_symlink():
                continue
            with path.open("rb") as stream:
                raw = stream.read(REPLAY_SUMMARY_MAX_BYTES + 1)
            if len(raw) > REPLAY_SUMMARY_MAX_BYTES:
                continue
            document = json.loads(raw)
            if not isinstance(document, dict) or document.get("step") != step:
                continue
            if document.get("scene_id", document.get("product_name")) != scene:
                continue
            if document.get("product_name", scene) != scene or not document.get("acquisition_time"):
                continue
            check_provenance(document, scene, path)
            summaries[step] = document
        except (OSError, ValueError, TypeError, RecursionError):
            continue
    match = summaries.get("match", {})
    coverage = match.get("coverage")
    categories = summary_counts(match)
    values = {
        "AIS reports received": (coverage.get("reports") if isinstance(coverage, dict)
                                 and coverage.get("archive_present") is True else None),
        "Unverified (no AIS coverage)": categories.get("no_ais_coverage"),
        "Dark": categories.get("dark"),
        "Drafted alerts": summaries.get("alerts", {}).get("count"),
    }
    return {label: value if type(value) is int and value >= 0 else None
            for label, value in values.items()}


def load_scene(data_dir, scene, settings=None):
    run = run_path(data_dir, scene)
    if not run.is_dir():
        raise FileNotFoundError(run)
    settings = settings or load_settings()
    summaries = {}
    for path in sorted(run.glob("*.summary.json")):
        document = read_json(path)
        check_provenance(document, scene, path)
        summaries[path.name.removesuffix(".summary.json")] = document
    source = next((name for name in SHIP_FILES if (run / name).is_file()), None)
    ships = load_collection(run / source, scene) if source else {"type": "FeatureCollection", "features": []}
    instant = scene_time(scene)
    zone = settings["scenes"]["display_timezone"]
    present = {
        "preprocess": (run / "prep.tif").is_file(),
        "detect": (run / "detect.geojson").is_file(),
        "ais_lookup": (run / "ais_at_scene.parquet").is_file(),
        "match": (run / "match.geojson").is_file(),
        "risk": (run / "risk.geojson").is_file(),
        "alerts": (run / "alerts").is_dir(),
    }
    return {"scene_id": scene, "acquisition_time": instant.isoformat(),
            "utc": instant.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "local": instant.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M:%S %Z"),
            "timezone": zone, "source": source, "ships": ships, "summaries": summaries,
            "category_counts": summary_counts(summaries.get("match", {})),
            "missing": [step for step in STEPS if not present[step]],
            "has_risk": present["risk"]}


def ship_color(properties, has_risk):
    return COLORS.get(str(properties.get("level", properties.get("risk_level", ""))).lower(), "grey") if has_risk else "grey"


def safe_asset(run, relative):
    """Only return local files inside this scene; never follow an outside link."""
    if not relative or Path(str(relative)).is_absolute():
        return None
    path = (Path(run) / str(relative)).resolve()
    if not path.is_relative_to(Path(run).resolve()) or not path.is_file():
        return None
    return path


def load_context(data_dir, settings=None):
    settings = settings or load_settings()
    placeholders = ROOT / settings["context"]["placeholder_dir"]
    layers = {}
    for name in ("cables", "pipelines", "eez"):
        path = Path(data_dir) / "context" / f"{name}.geojson"
        fallback = not path.is_file()
        if fallback:
            path = placeholders / f"{name}.geojson"
        collection = load_collection(path) if path.is_file() else {"type": "FeatureCollection", "features": []}
        for feature in collection["features"]:
            props = feature.setdefault("properties", {})
            placeholder = props.get("placeholder") or props.get("source") == "placeholder"
            props["placeholder"] = bool(placeholder)
            props["display_name"] = str(props.get("name", name)) + (" [placeholder]" if placeholder else " [approximate]" if props.get("approximate") else "")
        layers[name] = collection
    return layers


def load_ais(data_dir, scene, ships, has_matching):
    import pyarrow.parquet as pq

    path = run_path(data_dir, scene) / "ais_at_scene.parquet"
    if not path.is_file():
        return []
    table = pq.read_table(path)
    metadata = table.schema.metadata or {}
    if b"scene_id" in metadata and metadata[b"scene_id"].decode() != scene:
        raise ValueError("AIS Parquet scene provenance disagrees")
    matched = {str(f["properties"].get("mmsi")) for f in ships["features"]
               if f["properties"].get("category") == "matched"}
    rows = table.to_pylist()
    for row in rows:
        check_provenance(row, scene, path)
        row["matched"] = str(row.get("mmsi")) in matched if has_matching else None
    return rows


def ship_id(feature):
    props = feature.get("properties") or {}
    return str(feature.get("id", props.get("id", props.get("detection_id", props.get("mmsi", "ship")))))


@lru_cache(maxsize=8)
def _cached_ship_types(path, scene, signature):
    """Cache only parsed precomputed fields; the stat signature invalidates it."""
    from maris.shiptype import feature_id, read_scene

    return {feature_id(f): f for f in read_scene(path, scene)["features"]}


def ship_type_fields(data_dir, scene, ident, feature=None):
    """Overlay type fields only; reject stale ordinal IDs at another position."""
    props = (feature or {}).get("properties", {})
    keys = ("type_class", "type_source", "type_confidence", "type_label")
    fields = {key: props[key] for key in keys if key in props}
    path = safe_asset(run_path(data_dir, scene), "shiptype.geojson")
    if path is None:
        return fields
    info = path.stat()
    cached = _cached_ship_types(path, scene, (info.st_mtime_ns, info.st_size)).get(str(ident))
    if cached is None:
        return fields
    if feature is not None and (cached["geometry"] != feature.get("geometry") or any(
            cached["properties"].get(key) != props.get(key) for key in ("mmsi", "category"))):
        raise ValueError("shiptype.geojson: ship identity disagrees with displayed ship")
    return {key: cached["properties"][key] for key in keys if key in cached["properties"]}


def ship_details(data_dir, scene, feature):
    from maris.shiptype import with_type_text

    run = run_path(data_dir, scene)
    props = feature.get("properties") or {}
    ident = ship_id(feature)
    chip = safe_asset(run, props.get("chip_path", f"chips/{ident}.png"))
    alerts = []
    ids = {ident}
    if props.get("mmsi") is not None:
        ids.add(str(props["mmsi"]))
    directory = run / "alerts"
    if directory.is_dir():
        for path in sorted(directory.iterdir()):
            if not safe_asset(run, path.relative_to(run)):
                continue
            if path.suffix in {".txt", ".md"} and path.stem in ids:
                alerts.append(path.read_text())
            elif path.suffix == ".json":
                document = read_json(path)
                records = document if isinstance(document, list) else document.get("alerts", [document])
                for record in records:
                    if not isinstance(record, dict):
                        continue
                    check_provenance(record, scene, path)
                    references = {str(record[key]) for key in ("ship_id", "detection_id", "id", "mmsi") if record.get(key) is not None}
                    if ids & references or (not references and path.stem in ids):
                        alerts.append(record.get("text", record.get("draft", record.get("message", json.dumps(record, ensure_ascii=False)))))
    type_fields = ship_type_fields(data_dir, scene, ident, feature)
    return {"id": ident, "category": props.get("category", "unclassified"), **type_fields,
            "mmsi": props.get("mmsi") if props.get("mmsi") is not None else "no AIS",
            "length_m": props.get("length_m"),
            "reasons": with_type_text(props.get("reasons", "Risk reasons unavailable"), type_fields),
            "chip": chip.read_bytes() if chip else None, "alerts": alerts}


def overlay_signature(source, max_pixels, retired=None):
    if source.is_file():
        info = source.stat()
        return {"source_size": info.st_size, "source_mtime_ns": info.st_mtime_ns, "max_pixels": max_pixels}
    if retired is not None and source.name in retired:
        return dict(retired[source.name], max_pixels=max_pixels)
    raise ValueError("Radar overlay cache is stale; prepare a fresh run before the pitch")


def demo_overlay_signature(run, settings, retired=None):
    limit = settings["demo"]["radar_max_px"]
    return {"prep": overlay_signature(run / "prep.tif", limit, retired),
            "mask": overlay_signature(run / "mask.tif", limit, retired),
            "focus_inputs": {name: overlay_signature(run / name, limit) if (run / name).is_file() else None
                             for name in ("detect.geojson", "match.geojson", "ais_at_scene.parquet")},
            "padding_m": settings["demo"]["focus_padding_m"],
            "resolution_m": settings["demo"]["radar_resolution_m"],
            "vv_db_range": settings["preprocess"]["vv_db_range"]}


def scan_retired_sources(run, scene, manifest, document):
    """Accept removed raster signatures only from a verified successful scan cleanup."""
    import hashlib

    cleanup_path = safe_asset(run, "scan-cleanup.summary.json")
    if cleanup_path is None:
        raise ValueError("Radar overlay cache is stale; scan cleanup manifest is missing")
    cleanup = read_json(cleanup_path)
    check_provenance(cleanup, scene, cleanup_path)
    if (cleanup.get("scene_id") != scene or cleanup.get("product_name") != scene
            or not cleanup.get("acquisition_time")):
        raise ValueError("Radar overlay cache is stale; cleanup scene identity is missing or inconsistent")
    if cleanup.get("step") != "scan-cleanup" or cleanup.get("status") != "ok" or cleanup.get("run_status") != "ok":
        raise ValueError("Radar overlay cache is stale; scan cleanup was not successful")
    for name, step in (("scan.summary.json", "scan"), ("run.summary.json", "run")):
        path = safe_asset(run, name)
        saved = read_json(path) if path else {}
        check_provenance(saved, scene, name)
        if (saved.get("step") != step or saved.get("status") != "ok"
                or saved.get("scene_id") != scene or saved.get("product_name") != scene
                or not saved.get("acquisition_time")):
            raise ValueError("Radar overlay cache is stale; successful scene-matched scan required")
    retired = cleanup.get("retired_sources", {})
    for name, signature in retired.items():
        if name not in {"prep.tif", "mask.tif"} or not any(
                item.get("path") == str(run / name) and item.get("bytes") == signature.get("source_size")
                and item.get("kind") == "file" for item in cleanup.get("deleted", [])):
            raise ValueError("Radar overlay cache is stale; unverified raster deletion")
    for name in (manifest.name, document["image"]):
        path = safe_asset(run, name)
        if path is None:
            raise ValueError("Radar overlay cache asset is missing")
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if digest != cleanup.get("assets_sha256", {}).get(name):
            raise ValueError("Radar overlay cache is stale; asset differs from scan cleanup")
    return retired


def load_overlay(data_dir, scene, settings=None, *, demo=False):
    settings = settings or load_settings()
    run = run_path(data_dir, scene)
    manifest = run / ("demo-radar-focus.summary.json" if demo else "app.summary.json")
    if not manifest.is_file():
        return None
    document = read_json(manifest)
    check_provenance(document, scene, manifest)
    source = run / "prep.tif"
    retired = (scan_retired_sources(run, scene, manifest, document)
               if not source.is_file() or (demo and not (run / "mask.tif").is_file()) else None)
    if document["signature"] != (demo_overlay_signature(run, settings, retired) if demo else overlay_signature(source, settings["preprocess"]["quicklook_max_px"], retired)):
        raise ValueError("Radar overlay cache is stale; prepare a fresh run before the pitch")
    image = safe_asset(run, document["image"])
    if image is None:
        raise ValueError("Radar overlay cache image is missing")
    return {"image": image.read_bytes(), "bounds": document["bounds"]}


def prepare_overlay(data_dir, scene, settings=None, *, demo=False):
    """Offline only: downsample prep.tif; never called by the Streamlit app."""
    import tempfile
    import time

    import numpy as np
    from PIL import Image, PngImagePlugin
    import rasterio
    from rasterio.enums import Resampling

    settings = settings or load_settings()
    run = run_path(data_dir, scene)
    image_name = "demo-radar-focus.png" if demo else "app.png"
    summary_name = "demo-radar-focus.summary.json" if demo else "app.summary.json"
    if (run / summary_name).is_file():
        load_overlay(data_dir, scene, settings, demo=demo)
        return read_json(run / summary_name)
    for name in (image_name, summary_name):
        if (run / name).exists():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    source = run / "prep.tif"
    limit = settings["demo"]["radar_max_px"] if demo else settings["preprocess"]["quicklook_max_px"]
    if type(limit) is not int or limit < 1:
        raise ValueError("radar display pixel limit must be positive")
    started = time.perf_counter()
    signature = demo_overlay_signature(run, settings) if demo else overlay_signature(source, limit)
    with rasterio.open(source) as raster:
        check_provenance(raster.tags(), scene, source)
        if raster.crs != rasterio.crs.CRS.from_epsg(4326) or raster.count != 3 or raster.dtypes != ("uint8",) * 3:
            raise ValueError("prep.tif must be three uint8 bands in EPSG:4326")
        if raster.transform.b or raster.transform.d or raster.transform.a <= 0 or raster.transform.e >= 0:
            raise ValueError("prep.tif must be north-up")
        window = None
        if demo:
            from pyproj import Geod
            from rasterio.windows import Window, from_bounds, bounds as window_bounds
            detections, ais = demo_positions(data_dir, scene)
            fallback = [[raster.bounds.bottom, raster.bounds.left], [raster.bounds.top, raster.bounds.right]]
            (south, west), (north, east) = demo_focus_bounds(
                detections, ais, fallback, settings["demo"]["focus_padding_m"])
            # Snap outward to source pixels, then clip to the available radar grid.
            import math
            crop = from_bounds(west, south, east, north, raster.transform)
            left, top = max(0, math.floor(crop.col_off)), max(0, math.floor(crop.row_off))
            right = min(raster.width, math.ceil(crop.col_off + crop.width))
            bottom = min(raster.height, math.ceil(crop.row_off + crop.height))
            if right <= left or bottom <= top:
                raise ValueError("demo focus bounds do not intersect cached radar")
            window = Window(left, top, right - left, bottom - top)
            west, south, east, north = window_bounds(window, raster.transform)
            resolution = settings["demo"]["radar_resolution_m"]
            if resolution <= 0:
                raise ValueError("demo.radar_resolution_m must be positive")
            geod = Geod(ellps="WGS84")
            metres_wide = geod.inv(west, (south + north) / 2, east, (south + north) / 2)[2]
            metres_high = geod.inv(west, south, west, north)[2]
            width = min(window.width, max(1, math.ceil(metres_wide / resolution)))
            height = min(window.height, max(1, math.ceil(metres_high / resolution)))
            # Never upsample the radar; the display cap may require coarser sampling.
            scale = min(1, limit / max(width, height))
            width, height = max(1, round(width * scale)), max(1, round(height * scale))
            gray = raster.read(1, window=window, out_shape=(height, width), resampling=Resampling.nearest)
            rgb = np.repeat(gray[:, :, None], 3, axis=2)
            bounds = [[south, west], [north, east]]
        else:
            scale = min(1, limit / max(raster.width, raster.height))
            width, height = max(1, round(raster.width * scale)), max(1, round(raster.height * scale))
            rgb = raster.read(out_shape=(3, height, width), resampling=Resampling.nearest).transpose(1, 2, 0)
            bounds = [[raster.bounds.bottom, raster.bounds.left], [raster.bounds.top, raster.bounds.right]]
        alpha = raster.dataset_mask(window=window, out_shape=(height, width), resampling=Resampling.nearest)
        if demo:
            with rasterio.open(run / "mask.tif") as mask:
                check_provenance(mask.tags(), scene, run / "mask.tif")
                if (mask.crs, mask.transform, mask.width, mask.height, mask.count) != (
                        raster.crs, raster.transform, raster.width, raster.height, 1):
                    raise ValueError("mask.tif must share the prep.tif grid")
                keep = mask.read(1, window=window, out_shape=(height, width), resampling=Resampling.nearest) == 1
            alpha = np.where(keep & (alpha > 0), 255, 0).astype("uint8")
        rgba = np.dstack((rgb, alpha))
    document = {"scene_id": scene, "acquisition_time": scene_time(scene).isoformat(),
                "step": "demo-radar" if demo else "app", "image": image_name, "bounds": bounds,
                "signature": signature, "width": width, "height": height,
                "input_files": [str(source)], "thresholds": {"quicklook_max_px": limit}}
    if demo:
        document["display_source"] = "prep.tif band 1: VV dB"
        document["input_files"].append(str(run / "mask.tif"))
        document["input_files"].extend(str(run / name) for name, info in signature["focus_inputs"].items() if info)
        document["thresholds"]["radar_resolution_m"] = settings["demo"]["radar_resolution_m"]
        document["source_window"] = dict(col_off=window.col_off, row_off=window.row_off,
                                         width=window.width, height=window.height)
        document["thresholds"]["vv_db_range"] = settings["preprocess"]["vv_db_range"]
        document["mask_rule"] = "mask.tif=1 and valid prep pixels; excluded pixels transparent"
    with tempfile.TemporaryDirectory(prefix=".app-", dir=run) as temporary:
        stage = Path(temporary)
        tags = PngImagePlugin.PngInfo()
        for key in ("scene_id", "acquisition_time"):
            tags.add_text(key, document[key])
        Image.fromarray(rgba).save(stage / image_name, pnginfo=tags)
        document["runtime_seconds"] = round(time.perf_counter() - started, 4)
        (stage / summary_name).write_text(json.dumps(document, indent=2) + "\n")
        os.link(stage / image_name, run / image_name)
        try:
            os.link(stage / summary_name, run / summary_name)
        except OSError:
            (run / image_name).unlink()
            raise
    return document


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", required=True)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    root = data_root()
    try:
        settings = load_settings(args.config)
        summary = dict(prepare_overlay(root, args.scene, settings),
                       radar=prepare_overlay(root, args.scene, settings, demo=True),
                       basemap=prepare_demo_basemap(root, args.scene, settings),
                       chip=prepare_demo_chip(root, args.scene, settings))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"app preparation: {error}\n")
    print(json.dumps(summary))


def basemap_signature(data_dir, settings):
    source = Path(data_dir) / "context/land.gpkg"
    info = source.stat()
    return {"source_size": info.st_size, "source_mtime_ns": info.st_mtime_ns,
            "bbox": settings["aoi"]["bbox"],
            "land_simplify_degrees": settings["demo"]["land_simplify_degrees"]}


def load_demo_basemap(data_dir, scene, settings):
    run = run_path(data_dir, scene)
    manifest = safe_asset(run, "demo.summary.json")
    if not manifest:
        return None
    document = read_json(manifest)
    check_provenance(document, scene, manifest)
    if document["signature"] != basemap_signature(data_dir, settings):
        raise ValueError("Demo basemap cache is stale; prepare a fresh run before the pitch")
    path = safe_asset(run, document["image_layer"])
    if not path:
        raise ValueError("Demo basemap layer is missing")
    return {"collection": load_collection(path, scene), "attribution": document["attribution"]}


def prepare_demo_basemap(data_dir, scene, settings):
    """Bounded local land conversion, exclusively in the preparation CLI."""
    import tempfile
    import time

    from shapely.geometry import mapping
    from maris.landmask import read_land

    run = run_path(data_dir, scene)
    manifest = run / "demo.summary.json"
    if manifest.is_file():
        load_demo_basemap(data_dir, scene, settings)
        return read_json(manifest)
    if (run / "demo-land.geojson").exists():
        raise FileExistsError("refusing to overwrite demo-land.geojson")
    source = Path(data_dir) / "context/land.gpkg"
    if not source.is_file():
        return None
    tolerance = settings["demo"]["land_simplify_degrees"]
    if type(tolerance) not in (int, float) or not 0 <= tolerance < 1:
        raise ValueError("demo.land_simplify_degrees must be between zero and one")
    started = time.perf_counter()
    signature = basemap_signature(data_dir, settings)
    polygons = read_land(source, settings["aoi"]["bbox"])
    features = [{"type": "Feature", "properties": {},
                 "geometry": mapping(polygon.simplify(tolerance, preserve_topology=True))}
                for polygon in polygons]
    provenance = Path(data_dir) / "context/landmask.summary.json"
    land_summary = read_json(provenance) if provenance.is_file() else {}
    metadata = {"scene_id": scene, "acquisition_time": scene_time(scene).isoformat()}
    collection = dict(metadata, type="FeatureCollection", features=features)
    summary = dict(metadata, step="demo", image_layer="demo-land.geojson", signature=signature,
                   attribution=land_summary.get("attribution", "Cached land polygons"),
                   count=len(features), input_files=[str(source)],
                   thresholds={"land_simplify_degrees": tolerance},
                   runtime_seconds=round(time.perf_counter() - started, 4))
    with tempfile.TemporaryDirectory(prefix=".demo-", dir=run) as temporary:
        stage = Path(temporary)
        (stage / "demo-land.geojson").write_text(json.dumps(collection) + "\n")
        (stage / "demo.summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        os.link(stage / "demo-land.geojson", run / "demo-land.geojson")
        try:
            os.link(stage / "demo.summary.json", manifest)
        except OSError:
            (run / "demo-land.geojson").unlink()
            raise
    return summary


def load_map_assets():
    """Leaflet ships in the pinned wheel; data URLs keep the browser offline."""
    return _map_assets_cached()


@lru_cache(maxsize=1)
def _map_assets_cached():
    import base64
    from importlib.metadata import distribution

    package = distribution("django-leaflet")
    directory = package.locate_file("leaflet/static/leaflet")

    def uri(content, mime):
        return f"data:{mime};base64," + base64.b64encode(content).decode("ascii")

    css = (directory / "leaflet.css").read_text()
    css = re.sub(r'url\(["\']?(images/[^)"\']+)["\']?\)',
                 lambda match: 'url("' + uri((directory / match[1]).read_bytes(), "image/png") + '")', css)
    script = (directory / "leaflet.js").read_text()
    script = re.sub(r"//# sourceMappingURL=.*", "", script)
    return {"js": [("leaflet", uri(script.encode(), "text/javascript"))],
            "css": [("leaflet", uri(css.encode(), "text/css"))]}


def load_view(data_dir, scene, settings=None, *, include_details=True):
    """All scene files needed by the thin UI, with optional layers diagnosed."""
    settings = settings or load_settings()
    loaded = load_scene(data_dir, scene, settings)
    loaded["settings"] = settings
    loaded["context"] = load_context(data_dir, settings)
    loaded["assets"] = load_map_assets()
    loaded["warnings"] = []
    for key, operation in (
        ("overlay", lambda: load_overlay(data_dir, scene, settings)),
        ("ais", lambda: load_ais(data_dir, scene, loaded["ships"], loaded["source"] in {"risk.geojson", "match.geojson"})),
    ):
        try:
            loaded[key] = operation()
        except (OSError, ValueError, KeyError) as error:
            loaded["warnings"].append(f"{key}: {error}")
            loaded[key] = None if key == "overlay" else []
    loaded["details"] = ({ship_id(feature): ship_details(data_dir, scene, feature)
                          for feature in loaded["ships"]["features"]} if include_details else {})
    return loaded


def display_measurements(value):
    """Round cached prose for display; preserve the underlying evidence and scores."""
    if isinstance(value, list):
        return [display_measurements(item) for item in value]

    def rounded(match):
        prefix = match["prefix"] or ""
        number = float(match["number"])
        if prefix and match["unit"].lower() == "m":
            return f"{prefix}{number:.0f} m"
        distance_km = number if match["unit"].lower() == "km" else number / 1000
        return f"{prefix}{distance_km:.1f} km"

    return re.sub(r"(?P<prefix>\blength\s*:?\s*|~)?(?P<number>\d+(?:\.\d+)?(?:e[+-]?\d+)?)\s*(?P<unit>km|m)\b",
                  rounded, str(value), flags=re.IGNORECASE)


def demo_metrics(summary, source, key):
    """Display recorded counts only, never infer a count from a plotted layer."""
    counts = summary_counts(summary) if key == "categories" else summary.get(key, {})
    if not isinstance(counts, dict):
        counts = {"Radar detections": counts} if key == "count" and counts is not None else {}
    labels = {"no_ais_coverage": "Unverified (no AIS coverage)", "suspected_spoofing": "AIS mismatch", "unmatched_radar": "Radar only",
              "ais_only_small": "AIS small", "ais_only": "AIS only", "not_observable": "Outside radar"}
    return [{"label": labels.get(label, str(label).replace("_", " ")), "value": value, "source": source}
            for label, value in counts.items()
            if type(value) in (int, float)]


def demo_footprint(data_dir, scene, view):
    """Prefer the catalogue footprint; never call a processing bbox a scene footprint."""
    catalogue = Path(data_dir) / "scenes.json"
    if catalogue.is_file():
        records = read_json(catalogue)
        if isinstance(records, dict):
            records = records.get("scenes", [])
        records = [record for record in records
                   if record.get("product_name", record.get("scene_id")) == scene]
        if len(records) > 1:
            raise ValueError("duplicate scene records in scenes.json")
        if records and records[0].get("footprint"):
            return {"geometry": records[0]["footprint"], "label": "Scene footprint",
                    "source": "scenes.json"}
    summary = view["summaries"].get("ais_lookup", {})
    if summary.get("footprint"):
        label = "Scene footprint" if summary.get("scene_source") == "catalogue" else "AIS analysis area"
        return {"geometry": summary["footprint"], "label": label,
                "source": "ais_lookup.summary.json"}
    if view["overlay"]:
        (south, west), (north, east) = view["overlay"]["bounds"]
        return {"geometry": {"type": "Polygon", "coordinates": [
            [[west, south], [east, south], [east, north], [west, north], [west, south]]]},
            "label": "Cached radar coverage (scene footprint unavailable)", "source": "app.summary.json"}
    return None


def demo_positions(data_dir, scene):
    """Use the same detection and observable AIS evidence for preparation and replay."""
    run = run_path(data_dir, scene)
    empty = {"type": "FeatureCollection", "features": []}
    collections = {name: load_collection(run / f"{name}.geojson", scene)
                   if (run / f"{name}.geojson").is_file() else empty for name in ("detect", "match")}
    ais = load_ais(data_dir, scene, collections["match"], (run / "match.geojson").is_file())
    excluded = {str(f["properties"].get("mmsi")) for f in collections["match"]["features"]
                if f["properties"].get("category") == "not_observable"}
    return collections["detect"]["features"], [row for row in ais if str(row.get("mmsi")) not in excluded]


def demo_focus_bounds(detections, ais, fallback, padding_m):
    """One stable view for radar, AIS and risk; excluded AIS never expands it."""
    from pyproj import Geod

    points = [f["geometry"]["coordinates"][:2] for f in detections
              if f.get("geometry", {}).get("type") == "Point"]
    points.extend((row["lon"], row["lat"]) for row in ais)
    if not points:
        return fallback
    west, east = min(p[0] for p in points), max(p[0] for p in points)
    south, north = min(p[1] for p in points), max(p[1] for p in points)
    geod = Geod(ellps="WGS84")
    # Use the northern edge for conservative east/west padding in the Black Sea.
    return [[geod.fwd(west, south, 180, padding_m)[1], geod.fwd(west, north, 270, padding_m)[0]],
            [geod.fwd(east, north, 0, padding_m)[1], geod.fwd(east, north, 90, padding_m)[0]]]


def chip_display_metadata(content, scale_bar_m):
    """Use recorded chip scale only; never infer it from the displayed image size."""
    import io
    from PIL import Image

    if not content:
        return None
    with Image.open(io.BytesIO(content)) as image:
        details = json.loads(image.info.get("chip", "{}"))
        if details.get("scale_bar_m") == scale_bar_m:
            bar = details.get("scale_bar_pixels")
            fraction = (bar[2] - bar[0]) / image.width if bar else (
                scale_bar_m / details["chip_size_m"] if details.get("chip_size_m") else None)
            if fraction and 0 < fraction < 1:
                return {"scale_bar_m": scale_bar_m, "scale_fraction": fraction, "embedded_scale": False}
            return {"scale_bar_m": scale_bar_m, "scale_fraction": None, "embedded_scale": True}
        pixel_size = float(image.info.get("pixel_size_m", 0))
        fraction = scale_bar_m / (image.width * pixel_size) if pixel_size > 0 else None
        if fraction and 0 < fraction < 1:
            return {"scale_bar_m": scale_bar_m, "scale_fraction": fraction, "embedded_scale": False}
    return None


def alert_evidence(scene, alert, record, settings):
    """Attach cached position/time and native chip scale to either review-card path."""
    props = record.get("properties", record)
    geometry = record.get("geometry") or {}
    alert["position"] = (geometry.get("coordinates", [])[:2] if geometry.get("type") == "Point"
                         else [props["lon"], props["lat"]] if props.get("lon") is not None and props.get("lat") is not None else None)
    alert["position_source"] = props.get("position_source", props.get("source", "radar"))
    alert["acquisition_time"] = props.get("acquisition_time", scene_time(scene).isoformat())
    alert["chip_display"] = chip_display_metadata(alert["chip"], settings["alerts"]["scale_bar_m"])
    return alert


def demo_alert(data_dir, scene, settings=None):
    """Use the first ranked draft, or the highest-scored cached risk ship."""
    from maris.shiptype import with_type_text

    settings = settings or load_settings()
    run = run_path(data_dir, scene)
    path = safe_asset(run, "alerts/alerts.json")
    if path:
        document = read_json(path)
        if isinstance(document, dict):
            check_provenance(document, scene, path)
        records = document if isinstance(document, list) else document.get("alerts", [])
        for record in records:
            check_provenance(record, scene, path)
        if records:
            record = records[0]
            ident = str(record.get("id", record.get("ship_id", record.get("detection_id", "Candidate"))))
            chip_name = record.get("chip")
            chip = None
            if chip_name:
                chip = safe_asset(run, chip_name) or safe_asset(run, f"alerts/{chip_name}")
            draft = safe_asset(run, "alerts/alert_1.md")
            alert = {"id": ident, "fallback": False, "source": "alerts/alerts.json",
                    "text": draft.read_text() if draft else record.get("text", record.get("draft", record.get("reasons", "Draft text unavailable"))),
                    "text_source": "alerts/alert_1.md" if draft else "alerts/alerts.json",
                    "chip": chip.read_bytes() if chip else None,
                    "chip_file": str(chip.relative_to(run)) if chip else None,
                    "chip_source": str(chip.relative_to(run)) if chip else None}
            type_fields = ship_type_fields(data_dir, scene, ident)
            alert.update(type_fields)
            alert["text"] = with_type_text(alert["text"], type_fields)
            if type_fields:
                alert["text_source"] += " + shiptype.geojson"
            return alert_evidence(scene, alert, record, settings)
    path = safe_asset(run, "risk.geojson")
    features = load_collection(path, scene)["features"] if path else []
    if not features:
        return None

    def ranking(feature):
        props = feature.get("properties") or {}
        distance = props.get("nearest_infrastructure_distance_m")
        return (-float(props.get("points", 0)), float(distance) if distance is not None else float("inf"), ship_id(feature))

    feature = min(features, key=ranking)
    detail = ship_details(data_dir, scene, feature)
    alert = {"id": detail["id"], "fallback": True, "source": "risk.geojson",
            "text": detail["reasons"], "text_source": "risk.geojson", "chip": detail["chip"],
            "chip_file": (feature.get("properties") or {}).get("chip_path", f"chips/{detail['id']}.png"),
            "chip_source": "risk.geojson · chip_path" if detail["chip"] else None}
    if detail.get("type_label"):
        alert["type_label"] = detail["type_label"]
        if safe_asset(run, "shiptype.geojson"):
            alert["text_source"] += " + shiptype.geojson"
    return alert_evidence(scene, alert, feature, settings)


def demo_chip_cache(run, alert, settings):
    """Content-addressed display assets preserve all original radar evidence."""
    import hashlib

    width = settings["demo"]["chip_display_px"]
    if type(width) is not int or width < 320:
        raise ValueError("demo.chip_display_px must be at least 320")
    signature = {"source_sha256": hashlib.sha256(alert["chip"]).hexdigest(),
                 "display_px": width, "rendering": "red-channel-grayscale-nearest-v1"}
    key = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()[:24]
    return run / f"demo-chip-{key}.png", run / f"demo-chip-{key}.summary.json", signature


def load_demo_chip(data_dir, scene, alert, settings):
    if not alert or not alert["chip"]:
        return None
    image, manifest, signature = demo_chip_cache(run_path(data_dir, scene), alert, settings)
    if not manifest.is_file():
        return None
    document = read_json(manifest)
    check_provenance(document, scene, manifest)
    if document["signature"] != signature or not image.is_file():
        raise ValueError("Demo review chip cache is stale or missing")
    return image.read_bytes()


def prepare_demo_chip(data_dir, scene, settings=None):
    """Prepare a real >=320px grayscale PNG, independent of browser image CSS."""
    import io
    import tempfile
    import time
    from PIL import Image, PngImagePlugin

    started = time.perf_counter()
    settings = settings or load_settings()
    alert = demo_alert(data_dir, scene, settings)
    if not alert or not alert["chip"]:
        return None
    run = run_path(data_dir, scene)
    image, manifest, signature = demo_chip_cache(run, alert, settings)
    if manifest.is_file():
        load_demo_chip(data_dir, scene, alert, settings)
        return read_json(manifest)
    if image.exists():
        raise FileExistsError(f"refusing to overwrite {image}")
    with Image.open(io.BytesIO(alert["chip"])) as source:
        check_provenance(source.info, scene, alert["chip_file"])
        # CFAR PNG R is the fixed-range VV dB band, not RGB luminance.
        # Alert PNGs are already VV grayscale with drawn evidence annotations.
        gray = source.convert("RGB").getchannel("R")
        width = max(source.width, signature["display_px"])
        height = round(source.height * width / source.width)
        display = gray.resize((width, height), resample=Image.Resampling.NEAREST)
    document = {"scene_id": scene, "acquisition_time": scene_time(scene).isoformat(),
                "step": "demo-chip", "image": image.name, "signature": signature,
                "width": width, "height": height, "resampling": "nearest",
                "display_source": "cached chip red channel: VV dB grayscale",
                "input_files": [alert["chip_file"]],
                "thresholds": {"chip_display_px": signature["display_px"]}}
    with tempfile.TemporaryDirectory(prefix=".app-chip-", dir=run) as temporary:
        stage = Path(temporary)
        tags = PngImagePlugin.PngInfo()
        for key in ("scene_id", "acquisition_time"):
            tags.add_text(key, document[key])
        display.save(stage / image.name, pnginfo=tags)
        document["runtime_seconds"] = round(time.perf_counter() - started, 4)
        (stage / manifest.name).write_text(json.dumps(document, indent=2) + "\n")
        os.link(stage / image.name, image)
        try:
            os.link(stage / manifest.name, manifest)
        except OSError:
            image.unlink()
            raise
    return document


def load_demo_view(data_dir, scene, settings=None):
    """Read a complete five-step story; rendering never prepares or fetches anything."""
    view = load_view(data_dir, scene, settings, include_details=False)
    try:
        view["overlay"] = load_overlay(data_dir, scene, view["settings"], demo=True)
    except (OSError, ValueError, KeyError) as error:
        view["warnings"].append(f"demo radar: {error}")
        view["overlay"] = None
    captions = view["settings"].get("demo", {}).get("captions", {})
    if any(not isinstance(captions.get(key), str) or not captions[key].strip() for key, _ in DEMO_STEPS):
        raise ValueError("demo.captions must contain a sentence for each demo step")
    run = run_path(data_dir, scene)
    summaries = view["summaries"]
    alerts_summary = safe_asset(run, "alerts/alerts.summary.json")
    if alerts_summary:
        summaries["alerts"] = read_json(alerts_summary)
        check_provenance(summaries["alerts"], scene, alerts_summary)
    empty = {"type": "FeatureCollection", "features": []}
    collections = {name: load_collection(run / f"{name}.geojson", scene)
                   if (run / f"{name}.geojson").is_file() else empty
                   for name in ("detect", "match", "risk")}
    try:
        view["ais"] = load_ais(data_dir, scene, collections["match"], (run / "match.geojson").is_file())
    except (OSError, ValueError, KeyError) as error:
        view["warnings"].append(f"ais: {error}")
        view["ais"] = []
    excluded = {str(f["properties"].get("mmsi")) for f in collections["match"]["features"]
                if f["properties"].get("category") == "not_observable"}
    view["ais"] = [row for row in view["ais"] if str(row.get("mmsi")) not in excluded]
    west, south, east, north = view["settings"]["aoi"]["bbox"]
    view["focus_bounds"] = demo_focus_bounds(
        collections["detect"]["features"], view["ais"],
        view["overlay"]["bounds"] if view["overlay"] else [[south, west], [north, east]],
        view["settings"]["demo"]["focus_padding_m"])
    view["footprint"] = demo_footprint(data_dir, scene, view)
    try:
        view["land"] = load_demo_basemap(data_dir, scene, view["settings"])
    except (OSError, ValueError, KeyError) as error:
        view["warnings"].append(f"basemap: {error}")
        view["land"] = None
    metadata_source = next((f"{name}.summary.json" for name in
                            ("fetch", "grd", "preprocess", "detect", "match", "risk", "app")
                            if summaries.get(name, {}).get("scene_id", summaries.get(name, {}).get("product_name")) == scene), None)
    local = scene_time(scene).astimezone(ZoneInfo(view["timezone"]))
    platform = "Sentinel-1" + scene[2]
    view["scene_label"] = f"{platform}, {local.strftime('%d %b %H:%M')} Sofia, Copernicus" if view["timezone"] == "Europe/Sofia" else f"{platform}, {view['local']}, Copernicus"
    view["metadata_source"] = metadata_source
    alert = demo_alert(data_dir, scene, view["settings"])
    if alert and alert["chip"]:
        alert["display_chip"] = load_demo_chip(data_dir, scene, alert, view["settings"])
        if alert["display_chip"] is None:
            view["warnings"].append("Review chip display cache unavailable; run maris.app_data --prepare before the pitch")
    metrics = {
        "scene": [],
        "detections": demo_metrics(summaries.get("detect", {}), "detect.summary.json", "count"),
        "ais": demo_metrics(summaries.get("match", {}), "match.summary.json", "categories"),
        "risk": demo_metrics(summaries.get("risk", {}), "risk.summary.json", "counts_by_level"),
        "alert": demo_metrics(summaries.get("risk", {}), "risk.summary.json", "counts_by_level"),
    }
    stages = {"scene": empty, "detections": collections["detect"],
              "ais": collections["match"], "risk": collections["risk"], "alert": empty}
    view["steps"] = [{"key": key, "title": title, "caption": captions[key],
                      "ships": stages[key], "metrics": metrics[key],
                      "ship_source": {"detections": "detect.geojson", "ais": "match.geojson", "risk": "risk.geojson"}.get(key),
                      "radar": key in {"detections", "ais", "risk"},
                      "show_ais": key == "ais", "infrastructure": key == "risk",
                      "alert": alert if key == "alert" else None}
                     for key, title in DEMO_STEPS]
    # Missing files remain visible as missing evidence; never substitute later stages.
    for step in view["steps"]:
        step["available"] = ((run / step["ship_source"]).is_file() if step["ship_source"]
                             else bool(view["footprint"]) if step["key"] == "scene" else alert is not None)
    return view


if __name__ == "__main__":
    main()
