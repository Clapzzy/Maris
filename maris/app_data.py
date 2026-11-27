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

ROOT = Path(__file__).resolve().parents[1]
STEPS = ("preprocess", "detect", "ais_lookup", "match", "risk", "alerts")
SHIP_FILES = ("risk.geojson", "match.geojson", "detect.geojson")
COLORS = {"low": "green", "medium": "orange", "high": "red"}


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
            placeholder = props.get("placeholder") or props.get("source") == "placeholder" or fallback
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
    root = os.environ.get("MARIS_DATA")
    if not root:
        parser.error("MARIS_DATA must point to the cached data directory")
    try:
        summary = prepare_overlay(root, args.scene, load_settings(args.config))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"app preparation: {error}\n")
    print(json.dumps(summary))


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


def load_view(data_dir, scene):
    """All scene files needed by the thin UI, with optional layers diagnosed."""
    settings = load_settings()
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
    loaded["details"] = {ship_id(feature): ship_details(data_dir, scene, feature)
                         for feature in loaded["ships"]["features"]}
    return loaded


if __name__ == "__main__":
    main()
