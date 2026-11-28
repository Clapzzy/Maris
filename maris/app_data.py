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

from maris.scene_id import data_root
ROOT = Path(__file__).resolve().parents[1]
STEPS = ("preprocess", "detect", "ais_lookup", "match", "risk", "alerts")
SHIP_FILES = ("risk.geojson", "match.geojson", "detect.geojson")
COLORS = {"low": "green", "medium": "orange", "high": "red"}
DEMO_STEPS = (("scene", "The radar scene"), ("detections", "Radar detections"),
              ("ais", "Compare with AIS"), ("risk", "Infrastructure and risk"),
              ("alert", "Draft for review"))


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


def check_provenance(document, scene, source):
    name = document.get("scene_id", document.get("product_name"))
    if name is not None and name != scene:
        raise ValueError(f"{source}: scene provenance disagrees with {scene}")
    # AIS lookup uses acquisition_time_utc for the midpoint. Preserve it separately.
    stamp = document.get("acquisition_time")
    if stamp and datetime.fromisoformat(stamp.replace("Z", "+00:00")) != scene_time(scene):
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


def ship_details(data_dir, scene, feature):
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
    return {"id": ident, "category": props.get("category", "unclassified"),
            "mmsi": props.get("mmsi") if props.get("mmsi") is not None else "no AIS",
            "length_m": props.get("length_m"), "reasons": props.get("reasons", "Risk reasons unavailable"),
            "chip": chip.read_bytes() if chip else None, "alerts": alerts}


def overlay_signature(source, max_pixels):
    info = source.stat()
    return {"source_size": info.st_size, "source_mtime_ns": info.st_mtime_ns, "max_pixels": max_pixels}


def load_overlay(data_dir, scene, settings=None):
    settings = settings or load_settings()
    run = run_path(data_dir, scene)
    manifest = run / "app.summary.json"
    if not manifest.is_file():
        return None
    document = read_json(manifest)
    check_provenance(document, scene, manifest)
    source = run / "prep.tif"
    if not source.is_file() or document["signature"] != overlay_signature(source, settings["preprocess"]["quicklook_max_px"]):
        raise ValueError("Radar overlay cache is stale; prepare a fresh run before the pitch")
    image = safe_asset(run, document["image"])
    if image is None:
        raise ValueError("Radar overlay cache image is missing")
    return {"image": image.read_bytes(), "bounds": document["bounds"]}


def prepare_overlay(data_dir, scene, settings=None):
    """Offline only: downsample prep.tif; never called by the Streamlit app."""
    import tempfile
    import time

    import numpy as np
    from PIL import Image, PngImagePlugin
    import rasterio
    from rasterio.enums import Resampling

    settings = settings or load_settings()
    run = run_path(data_dir, scene)
    if (run / "app.summary.json").is_file():
        load_overlay(data_dir, scene, settings)
        return read_json(run / "app.summary.json")
    for name in ("app.png", "app.summary.json"):
        if (run / name).exists():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    source = run / "prep.tif"
    limit = settings["preprocess"]["quicklook_max_px"]
    if type(limit) is not int or limit < 1:
        raise ValueError("preprocess.quicklook_max_px must be positive")
    started = time.perf_counter()
    signature = overlay_signature(source, limit)
    with rasterio.open(source) as raster:
        check_provenance(raster.tags(), scene, source)
        if raster.crs != rasterio.crs.CRS.from_epsg(4326) or raster.count != 3 or raster.dtypes != ("uint8",) * 3:
            raise ValueError("prep.tif must be three uint8 bands in EPSG:4326")
        if raster.transform.b or raster.transform.d or raster.transform.a <= 0 or raster.transform.e >= 0:
            raise ValueError("prep.tif must be north-up")
        scale = min(1, limit / max(raster.width, raster.height))
        width, height = max(1, round(raster.width * scale)), max(1, round(raster.height * scale))
        rgb = raster.read(out_shape=(3, height, width), resampling=Resampling.nearest).transpose(1, 2, 0)
        alpha = raster.dataset_mask(out_shape=(height, width), resampling=Resampling.nearest)
        rgba = np.dstack((rgb, alpha))
        bounds = [[raster.bounds.bottom, raster.bounds.left], [raster.bounds.top, raster.bounds.right]]
    document = {"scene_id": scene, "acquisition_time": scene_time(scene).isoformat(),
                "step": "app", "image": "app.png", "bounds": bounds,
                "signature": signature, "width": width, "height": height,
                "input_files": [str(source)], "thresholds": {"quicklook_max_px": limit}}
    with tempfile.TemporaryDirectory(prefix=".app-", dir=run) as temporary:
        stage = Path(temporary)
        tags = PngImagePlugin.PngInfo()
        for key in ("scene_id", "acquisition_time"):
            tags.add_text(key, document[key])
        Image.fromarray(rgba).save(stage / "app.png", pnginfo=tags)
        document["runtime_seconds"] = round(time.perf_counter() - started, 4)
        (stage / "app.summary.json").write_text(json.dumps(document, indent=2) + "\n")
        os.link(stage / "app.png", run / "app.png")
        try:
            os.link(stage / "app.summary.json", run / "app.summary.json")
        except OSError:
            (run / "app.png").unlink()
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
                       basemap=prepare_demo_basemap(root, args.scene, settings))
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


def demo_metrics(summary, source, key):
    """Display recorded counts only, never infer a count from a plotted layer."""
    counts = summary_counts(summary) if key == "categories" else summary.get(key, {})
    if not isinstance(counts, dict):
        counts = {"Radar detections": counts} if key == "count" and counts is not None else {}
    return [{"label": str(label).replace("_", " "), "value": value, "source": source}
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


def demo_alert(data_dir, scene):
    """Use the first ranked draft, or the highest-scored cached risk ship."""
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
            return {"id": ident, "fallback": False, "source": "alerts/alerts.json",
                    "text": draft.read_text() if draft else record.get("text", record.get("draft", record.get("reasons", "Draft text unavailable"))),
                    "text_source": "alerts/alert_1.md" if draft else "alerts/alerts.json",
                    "chip": chip.read_bytes() if chip else None,
                    "chip_source": str(chip.relative_to(run)) if chip else None}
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
    return {"id": detail["id"], "fallback": True, "source": "risk.geojson",
            "text": detail["reasons"], "text_source": "risk.geojson", "chip": detail["chip"],
            "chip_source": "risk.geojson · chip_path" if detail["chip"] else None}


def load_demo_view(data_dir, scene, settings=None):
    """Read a complete five-step story; rendering never prepares or fetches anything."""
    view = load_view(data_dir, scene, settings, include_details=False)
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
    alert = demo_alert(data_dir, scene)
    metrics = {
        "scene": [],
        "detections": demo_metrics(summaries.get("detect", {}), "detect.summary.json", "count"),
        "ais": demo_metrics(summaries.get("match", {}), "match.summary.json", "categories"),
        "risk": demo_metrics(summaries.get("risk", {}), "risk.summary.json", "counts_by_level"),
        "alert": demo_metrics(summaries.get("alerts", {}), "alerts/alerts.summary.json", "counts_by_level"),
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
