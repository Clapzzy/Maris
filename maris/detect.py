"""Detect ships with CFAR, xView3 or hybrid inference and publish scene artifacts."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import resource
import sys
import tempfile
import time

import numpy as np
from PIL import Image, ImageDraw
import rasterio
from rasterio.enums import Resampling
from rasterio.windows import Window
import yaml

from maris.scene_id import data_root, run_dir
from maris.cfar import tiled_candidates
from maris.preprocess import ROOT, png_metadata, scene_metadata, validate_input, validate_tags


OUTPUTS = ("detect.geojson", "chips", "detect.png", "detect.summary.json")


def load_config(path=ROOT / "config.yaml"):
    with Path(path).open() as source:
        config = yaml.safe_load(source)
    settings = config["detect"]
    for key in ("guard_radius_px", "background_radius_px", "min_background_pixels",
                "min_blob_pixels", "chip_size_px", "quicklook_max_px", "circle_radius_px",
                "tile_size_px", "gdal_cache_mb"):
        if type(settings[key]) is not int or settings[key] < 0:
            raise ValueError(f"invalid detect.{key}")
    if not settings["background_radius_px"] > settings["guard_radius_px"]:
        raise ValueError("background radius must exceed guard radius")
    for key in ("min_background_pixels", "min_blob_pixels", "chip_size_px",
                "quicklook_max_px", "circle_radius_px", "tile_size_px", "gdal_cache_mb"):
        if settings[key] == 0:
            raise ValueError(f"detect.{key} must be positive")
    ring_area = ((2 * settings["background_radius_px"] + 1) ** 2
                 - (2 * settings["guard_radius_px"] + 1) ** 2)
    if settings["min_background_pixels"] > ring_area:
        raise ValueError("minimum background count exceeds ring area")
    for key in ("min_looks", "max_looks", "pfa", "pixel_size_m"):
        if (type(settings[key]) not in (int, float) or not math.isfinite(settings[key])
                or settings[key] <= 0):
            raise ValueError(f"invalid detect.{key}")
    if settings["pfa"] >= 1:
        raise ValueError("detect.pfa must be between zero and one")
    if settings["min_looks"] > settings["max_looks"]:
        raise ValueError("detect.min_looks must not exceed max_looks")
    for key in ("merge_distance_m", "merge_length_factor", "merge_blob_dilation_m"):
        if (type(settings[key]) not in (int, float) or not math.isfinite(settings[key])
                or settings[key] < 0):
            raise ValueError(f"invalid detect.{key}")
    contrast = settings["min_peak_contrast_db"]
    if type(contrast) not in (int, float) or not math.isfinite(contrast) or contrast < 0:
        raise ValueError("invalid detect.min_peak_contrast_db")
    floor = settings["min_peak_vv_db"]
    if floor is not None and (type(floor) not in (int, float) or not math.isfinite(floor)):
        raise ValueError("invalid detect.min_peak_vv_db")
    if type(settings["require_vh_cfar"]) is not bool:
        raise ValueError("invalid detect.require_vh_cfar")
    limits = settings["quicklook_db_range"]
    if (not isinstance(limits, list) or len(limits) != 2
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in limits)
            or limits[0] >= limits[1]):
        raise ValueError("invalid detect.quicklook_db_range")
    edges = settings["length_histogram_edges_m"]
    if (not isinstance(edges, list) or len(edges) < 2
            or any(type(value) not in (int, float) or not math.isfinite(value) or value < 0
                   for value in edges)
            or any(a >= b for a, b in zip(edges, edges[1:]))):
        raise ValueError("invalid detect.length_histogram_edges_m")
    return config


def validate_rasters(power, prepared, mask, metadata):
    validate_input(power, metadata)
    for source, count, name in ((prepared, 3, "prep.tif"), (mask, 1, "mask.tif")):
        if source.count != count or source.dtypes != ("uint8",) * count:
            raise ValueError(f"{name} must have {count} uint8 band(s)")
        if (source.shape != power.shape or source.crs != power.crs
                or source.transform != power.transform):
            raise ValueError(f"{name} grid must match sigma0.tif exactly")
        validate_tags(source.tags(), metadata, name, required=True)


def write_chips(stage, prepared, detections, settings, metadata):
    directory = stage / "chips"
    directory.mkdir()
    size = settings["chip_size_px"]
    for index, detection in enumerate(detections, 1):
        detection["id"] = f"ship-{index:06d}"
        detection["chip_path"] = f"chips/{detection['id']}.png"
        row, col = (math.floor(detection[key] + .5) for key in ("pixel_row", "pixel_col"))
        top, left = row - size // 2, col - size // 2
        rgb = prepared.read(window=Window(left, top, size, size), boundless=True,
                            fill_value=0).transpose(1, 2, 0)
        tags = dict(metadata, method="cfar", detection_id=detection["id"],
                    pixel_row=detection["pixel_row"], pixel_col=detection["pixel_col"],
                    x_offset=left, y_offset=top, pixel_size_m=settings["pixel_size_m"],
                    padding="zero outside source raster")
        Image.fromarray(rgb).save(stage / detection["chip_path"], pnginfo=png_metadata(tags))


def write_quicklook(stage, power, detections, settings, metadata, method="cfar"):
    scale = min(1, settings["quicklook_max_px"] / max(power.width, power.height))
    width, height = max(1, round(power.width * scale)), max(1, round(power.height * scale))
    vv = power.read(1, out_shape=(height, width), resampling=Resampling.average)
    valid = np.isfinite(vv) & (vv > 0)
    low, high = settings["quicklook_db_range"]
    db = np.full(vv.shape, low, dtype="float64")
    db[valid] = 10 * np.log10(vv[valid])
    grey = np.rint(np.clip((db-low) / (high-low), 0, 1) * 255).astype("uint8")
    image = Image.fromarray(grey).convert("RGB")
    draw = ImageDraw.Draw(image)
    radius = settings["circle_radius_px"]
    for detection in detections:
        # Map pixel centres, including the half-pixel offset during downsampling.
        x = (detection["pixel_col"] + .5) * width / power.width - .5
        y = (detection["pixel_row"] + .5) * height / power.height - .5
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), outline="red", width=1)
    image.save(stage / "detect.png", pnginfo=png_metadata(dict(metadata, method=method,
               count=len(detections), legend=f"red circles: {'CFAR' if method == 'cfar' else method} candidates",
               display_source="sigma0.tif band 1: VV dB", db_range=[low, high],
               resampling="area average in linear power, then 10*log10; invalid black")))


def publish(stage, run):
    """Link staged outputs without replacement; the summary is the completion marker."""
    linked = []
    own_chips = False
    try:
        for name in OUTPUTS:
            if name == "chips":
                (run / name).mkdir()
                own_chips = True
                for chip in sorted((stage / name).iterdir()):
                    target = run / name / chip.name
                    os.link(chip, target)
                    linked.append(target)
            else:
                target = run / name
                os.link(stage / name, target)
                linked.append(target)
    except OSError:
        for target in reversed(linked):
            target.unlink()
        if own_chips:
            (run / "chips").rmdir()
        raise


def detect(scene, data_dir, config_path=ROOT / "config.yaml", method="cfar", ensemble="r34"):
    if method in ("xview3", "hybrid"):
        return detect_xview3(scene, data_dir, config_path, ensemble, hybrid=method == "hybrid")
    started = time.perf_counter()
    if method != "cfar":
        raise ValueError("only method cfar is available")
    metadata = scene_metadata(scene)
    settings = load_config(config_path)["detect"]
    run = run_dir(scene, data_dir)
    for name in OUTPUTS:
        if (run / name).exists() or (run / name).is_symlink():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    inputs = [run / name for name in ("sigma0.tif", "prep.tif", "mask.tif")]
    with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2), \
            rasterio.open(inputs[0]) as power, rasterio.open(inputs[1]) as prepared, \
            rasterio.open(inputs[2]) as mask:
        validate_rasters(power, prepared, mask, metadata)
        detections, pixel_counts = tiled_candidates(power, mask, settings)
        with tempfile.TemporaryDirectory(prefix=".detect-", dir=run) as temporary:
            stage = Path(temporary)
            write_chips(stage, prepared, detections, settings, metadata)
            features = []
            for detection in detections:
                lon, lat = power.transform @ (detection["pixel_col"] + .5,
                                              detection["pixel_row"] + .5)
                properties = dict(detection, **metadata, method=method, lon=lon, lat=lat,
                                  pixel_size_m=settings["pixel_size_m"], confidence_unit="dB")
                features.append(dict(type="Feature", id=detection["id"], properties=properties,
                                     geometry=dict(type="Point", coordinates=[lon, lat])))
            collection = dict(type="FeatureCollection", **metadata, features=features)
            (stage / "detect.geojson").write_text(json.dumps(collection, indent=2, allow_nan=False) + "\n")
            write_quicklook(stage, power, detections, settings, metadata)
            lengths = [item["length_m"] for item in detections]
            edges = settings["length_histogram_edges_m"]
            counts, _ = np.histogram(lengths, bins=edges)
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            peak_mib = peak / (1024**2 if sys.platform == "darwin" else 1024)
            summary = dict(metadata, step="detect", method=method, count=len(detections),
                length_histogram=dict(edges_m=edges, counts=counts.tolist(),
                    underflow=sum(value < edges[0] for value in lengths),
                    overflow=sum(value > edges[-1] for value in lengths)),
                thresholds=settings, pixel_size_m=settings["pixel_size_m"],
                input_files=[str(path) for path in inputs], output_files=list(OUTPUTS),
                config_file=str(Path(config_path).resolve()), crs=power.crs.to_string(),
                transform=list(power.transform)[:6], width=power.width, height=power.height,
                **pixel_counts,
                power_source="sigma0.tif band 1: native linear VV; no inversion of clipped RGB",
                vh_power_source=("sigma0.tif band 2: native linear VH"
                                 if settings["require_vh_cfar"] else None),
                background_rule="valid positive finite sea samples in square ring; clipped at image edges",
                threshold_rule="VV > Gamma survival quantile at pfa; shape=clipped(mean^2/variance), scale=mean/shape",
                pfa_interpretation="per-pixel plug-in Gamma model; fitted moments and spatial correlation can change empirical false-alarm probability",
                connectivity=8, position_rule="single blob: pixel-footprint centroid; merged blobs: brightest VV pixel (ties: first row/column); row/col index centres start at zero",
                cluster_rule="8-connected Gamma exceedances; minimum blob pixels and minimum peak contrast in dB after tile merging; transitive clustering of accepted blobs",
                candidate_guard_rule="after complete VV components pass area/contrast, before spatial clustering: peak VV sigma0 strictly above min_peak_vv_db (null disables), then if require_vh_cfar at least one VV component pixel must independently exceed VH Gamma CFAR using the same pfa/ring/look settings; disabled guards remove zero; counts are sequential, before/after count unmerged blobs",
                merge_rule="original blob centres within max(merge_distance_m, merge_length_factor * larger length_m) OR actual footprints dilated by merge_blob_dilation_m touch; distances use nominal pixel_size_m",
                length_rule="longest side of minimum rotated rectangle of the union of original pixel footprints * nominal pixel_size_m; dilation excluded",
                confidence_rule="peak 10*log10(VV / local ring mean) over blob, in dB",
                chip_rule="native RGB; nearest detection-position pixel at size//2; zero-pad outside image",
                quicklook_rule="bounded area-average of linear VV, then dB grayscale in quicklook_db_range; invalid black; red circles",
                memory_mode="halo windows; live boundary components; bounded GDAL cache",
                tile_halo_px=settings["background_radius_px"],
                peak_memory_mib=round(peak_mib, 3),
                peak_memory_method="getrusage(RUSAGE_SELF).ru_maxrss; process lifetime high-water RSS, including imports",
                provenance="acquisition times parsed from official product name; input tags checked",
                runtime_seconds=time.perf_counter() - started)
            (stage / "detect.summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
            publish(stage, run)
    return summary


def detect_xview3(scene, data_dir, config_path, ensemble="r34", *, hybrid=False):
    """Publish the shared windowed model's results in the pipeline contract."""
    from maris import xview3_trial as trial
    from maris.preprocess import sigma0_to_rgb

    started = time.perf_counter()
    config = load_config(config_path)
    settings, metadata = config["detect"], scene_metadata(scene)
    run = run_dir(scene, data_dir)
    trial.shared.ensure_new(run, OUTPUTS)
    candidates, cfar_counts = None, None
    if hybrid:
        from contextlib import ExitStack
        with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2), ExitStack() as stack:
            power = stack.enter_context(rasterio.open(run / "sigma0.tif"))
            validate_input(power, metadata)
            mask = trial.shared.open_sea_mask(stack, run, power, metadata)
            candidates, cfar_counts = tiled_candidates(power, mask, settings)
    features, summary = trial.infer_scene(scene, data_dir, config_path=config_path,
                                         ensemble=ensemble, hybrid_candidates=candidates)
    method = f"{'hybrid' if hybrid else 'xview3'}:{summary['models']}"
    if hybrid:
        summary.update(cfar_counts=cfar_counts, cfar_thresholds=settings,
            length_rule="cfar+xview3: CFAR footprint length retained; xview3: maximum predicted component length; nonpositive model length=null",
            position_rule="cfar+xview3: native CFAR position retained; xview3: centroid on warped 10m model grid",
            confidence_rule="cfar+xview3: maximum vessel probability in radius; original CFAR contrast remains cfar_confidence_db; xview3: peak centre regression /255")
    with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2), \
            rasterio.open(run / "sigma0.tif") as power, \
            tempfile.TemporaryDirectory(prefix=".detect-", dir=run) as temporary:
        stage = Path(temporary)
        (stage / "chips").mkdir()
        detections = []
        size = settings["chip_size_px"]
        for index, feature in enumerate(features, 1):
            props = feature["properties"]
            lon, lat = feature["geometry"]["coordinates"]
            col, row = ~power.transform @ (lon, lat)
            identifier = f"ship-{index:06d}"
            props.update(id=identifier, pixel_row=row-.5, pixel_col=col-.5,
                         chip_path=f"chips/{identifier}.png", method=method,
                         pixel_size_m=settings["pixel_size_m"],
                         confidence_unit=props["score_unit"])
            props.setdefault("pixel_count", None)
            feature["id"] = identifier
            top, left = math.floor(row)-size//2, math.floor(col)-size//2
            values = power.read([1, 2], window=Window(left, top, size, size),
                                boundless=True, fill_value=float("nan"))
            rgb, _ = sigma0_to_rgb(values, config["preprocess"])
            Image.fromarray(rgb.transpose(1, 2, 0)).save(stage / props["chip_path"],
                pnginfo=png_metadata(dict(metadata, method=method, detection_id=identifier,
                                         x_offset=left, y_offset=top)))
            detections.append(props)
        trial.shared.write_json(stage / "detect.geojson",
            dict(type="FeatureCollection", **metadata, features=features))
        write_quicklook(stage, power, detections, settings, metadata, method=method)
        lengths = [d["length_m"] for d in detections if d["length_m"] is not None]
        edges = settings["length_histogram_edges_m"]
        summary.update(step="detect", method=method, output_files=list(OUTPUTS),
            inference_runtime_seconds=summary["runtime_seconds"],
            runtime_seconds=time.perf_counter()-started,
            peak_rss_mb=trial.shared.peak_rss_mb(summary["thresholds"]),
            crs=power.crs.to_string(), transform=list(power.transform)[:6],
            width=power.width, height=power.height, pixel_size_m=settings["pixel_size_m"],
            chip_rule="native sigma0 RGB using preprocess ranges; zero-pad outside source",
            render_thresholds=dict(detect=settings, preprocess=config["preprocess"]),
            length_histogram=dict(edges_m=edges, counts=np.histogram(lengths, bins=edges)[0].tolist(),
                unknown=len(detections)-len(lengths), underflow=sum(v < edges[0] for v in lengths),
                overflow=sum(v > edges[-1] for v in lengths)))
        trial.shared.write_json(stage / "detect.summary.json", summary)
        publish(stage, run)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--method", choices=["cfar", "xview3", "hybrid"], default="cfar")
    parser.add_argument("--ensemble", choices=["r34", "full"], default="r34")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        summary = detect(args.scene, data_root(), args.config, args.method, args.ensemble)
        print(json.dumps(summary, allow_nan=False))
    except (ValueError, OSError, RuntimeError, ImportError, KeyError, TypeError, rasterio.errors.RasterioError) as error:
        parser.exit(1, f"detect: {error}\n")


if __name__ == "__main__":
    main()
