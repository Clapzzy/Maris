"""Windowed trial of selimsef's public xView3 ResNet34 VV/VH model.

Torch is optional and imported only by the real inference adapter.
"""

import argparse
from contextlib import ExitStack
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile
import time

import numpy as np
from pyproj import Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.warp import calculate_default_transform
from scipy import ndimage
from scipy.spatial import cKDTree
import yaml

from maris import yolo_trial as shared
from maris.preprocess import scene_metadata, validate_input
from maris.scene_id import data_root, run_dir

ROOT = Path(__file__).resolve().parents[1]


def load_settings(path=ROOT / "config.yaml"):
    settings = yaml.safe_load(Path(path).read_text())["xview3_trial"]
    for key in ("tile_size_px", "warp_memory_mb", "gdal_cache_mb", "max_candidates",
                "dilation_iterations", "crop_grid_rows", "crop_grid_cols", "crop_display_px"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"invalid xview3_trial.{key}")
    size, overlap = settings["tile_size_px"], settings["tile_overlap_px"]
    if (size % 32 or size > 1024 or type(overlap) is not int or not 0 < overlap < size):
        raise ValueError("tile size must be a multiple of 32 <=1024, exceeding positive overlap")
    for key in ("db_offset", "db_scale", "model_pixel_spacing_m", "peak_rss_limit_mb",
                "gpu_memory_limit_mb", "dedup_distance_px", "centre_scale", "match_distance_m",
                "offshore_distance_m", "large_ship_length_m", "crop_size_m"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"invalid xview3_trial.{key}")
    if settings["peak_rss_limit_mb"] >= 4096 or settings["gpu_memory_limit_mb"] >= 8192:
        raise ValueError("memory limits must stay under 4GB RSS and 8GB GPU")
    for key in ("centre_threshold", "class_pixel_threshold", "vessel_mean_threshold", "fishing_mean_threshold"):
        if not 0 <= settings[key] < settings["centre_scale"]:
            raise ValueError(f"invalid xview3_trial.{key}")
    if type(settings["class_min_pixels"]) is not int or settings["class_min_pixels"] < 0:
        raise ValueError("invalid class_min_pixels")
    if (settings["model"] != "val_only_TimmUnet_resnet34_77_xview"
            or settings["model_pixel_spacing_m"] != 10 or settings["band"] != 1
            or settings["centre_scale"] != 255):
        raise ValueError("adapter supports only the selected 10m VV/VH ResNet34 model; quicklook band=1")
    low, high = settings["db_range"]
    if not (math.isfinite(low) and math.isfinite(high) and low < high):
        raise ValueError("invalid comparison dB range")
    return settings


def normalize(power, settings):
    """Linear sigma0 -> dB -> upstream (dB+40)/15; invalid bands become zero.

    Preserve valid land context for the convolutional model. The sea mask gates
    output centres only. Missing either polarisation excludes a detection.
    """
    power = np.asarray(power, dtype=np.float32)
    if power.ndim != 3 or power.shape[0] != 2:
        raise ValueError("expected VV,VH in that order")
    valid = np.isfinite(power) & (power > 0)
    db = 10 * np.log10(np.where(valid, power, 1))
    image = (db + settings["db_offset"]) / settings["db_scale"]
    image[~valid] = 0
    return image.astype(np.float32), valid.all(axis=0)


def checkpoint_state(weights):
    """Load the pinned archive with restricted unpickling, including old NumPy scalar metadata."""
    import torch
    with torch.serialization.safe_globals([
            (np._core.multiarray.scalar, "numpy.core.multiarray.scalar"),
            np.dtype, np.dtypes.Float64DType]):
        checkpoint = torch.load(weights, map_location="cpu", weights_only=True)
    state = {key.removeprefix("module."): value
             for key, value in checkpoint.get("state_dict", checkpoint).items()}
    # This release predates the published forward: it also contains two unused
    # heads. Exclude only these eight known parameters; strict-load everything else.
    for head in ("object_mask", "conf_mask"):
        for layer in (1, 3):
            for parameter in ("weight", "bias"):
                state.pop(f"{head}.layer.{layer}.{parameter}", None)
    return state


class GPUModel:
    """Single checkpoint, batch 1, FP16; no implicit downloads or CPU fallback."""

    def __init__(self, weights, settings):
        import torch
        from third_party.xview3_selim.unet import TimmUnet

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable; run the trial as a command-center GPU job")
        self.torch = torch
        torch.set_num_threads(1)
        torch.backends.cudnn.benchmark = False
        torch.cuda.set_per_process_memory_fraction(settings["gpu_memory_limit_mb"] * 1024**2
            / torch.cuda.get_device_properties(0).total_memory)
        torch.cuda.reset_peak_memory_stats()
        self.model = TimmUnet(encoder="resnet34", in_chans=2, pretrained=False)
        state = checkpoint_state(weights)
        self.model.load_state_dict(state, strict=True)
        del state
        self.model = self.model.eval().cuda()
        self.gpu_name = torch.cuda.get_device_name(0)

    @property
    def gpu_peak_mb(self):
        return self.torch.cuda.max_memory_reserved() / 1024**2

    def predict(self, image, settings):
        torch = self.torch
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.float16):
            result = self.model(torch.from_numpy(image[None]).cuda())
            for key in ("vessel_mask", "fishing_mask"):
                result[key] = result[key].sigmoid()
            return {key: value[0, 0].float().cpu().numpy() for key, value in result.items()}


def model_grid(stack, source, mask, settings):
    """Lazy 10m UTM warps, bounded GDAL cache; no scene-sized Python arrays."""
    lon = (source.bounds.left + source.bounds.right) / 2
    lat = (source.bounds.top + source.bounds.bottom) / 2
    zone = min(60, max(1, int((lon + 180) // 6) + 1))
    crs = f"EPSG:{32600 + zone if lat >= 0 else 32700 + zone}"
    transform, width, height = calculate_default_transform(source.crs, crs,
        source.width, source.height, *source.bounds, resolution=settings["model_pixel_spacing_m"])
    kwargs = dict(crs=crs, transform=transform, width=width, height=height,
                  warp_mem_limit=settings["warp_memory_mb"])
    image = stack.enter_context(WarpedVRT(source, **kwargs, resampling=Resampling.bilinear,
                                         nodata=float("nan")))
    sea = stack.enter_context(WarpedVRT(mask, **kwargs, resampling=Resampling.nearest,
                                       src_nodata=0, nodata=0))
    return image, sea


def tile_detections(outputs, settings):
    """Upstream threshold/dilation/components, decoded per tile to bound memory.

    As upstream: quantise centre/classes to uint8, dilate once (cross), use
    8-connected regions, classify by area count OR region mean, max length.
    Score is peak centre regression /255, not a calibrated probability.
    """
    centre = np.clip(outputs["center_mask"], 0, settings["centre_scale"]).astype("uint8")
    vessel = (np.clip(outputs["vessel_mask"], 0, 1) * settings["centre_scale"]).astype("uint8")
    fishing = (np.clip(outputs["fishing_mask"], 0, 1) * settings["centre_scale"]).astype("uint8")
    regions = ndimage.binary_dilation(centre > settings["centre_threshold"],
                                     iterations=settings["dilation_iterations"])
    labels, _ = ndimage.label(regions, structure=np.ones((3, 3), dtype="uint8"))
    for index, region in enumerate(ndimage.find_objects(labels), 1):
        if region is None:
            continue
        selected = labels[region] == index
        rows, cols = np.nonzero(selected)
        row, col = rows.mean() + region[0].start, cols.mean() + region[1].start
        v, f = vessel[region][selected], fishing[region][selected]
        length = float(outputs["length_mask"][region][selected].max())
        yield dict(row=float(row), col=float(col),
            score=float(centre[region][selected].max() / settings["centre_scale"]),
            is_vessel=bool(np.count_nonzero(v > settings["class_pixel_threshold"]) > settings["class_min_pixels"]
                           or v.mean() > settings["vessel_mean_threshold"]),
            is_fishing=bool(np.count_nonzero(f > settings["class_pixel_threshold"]) > settings["class_min_pixels"]
                            or f.mean() > settings["fishing_mean_threshold"]),
            vessel_score=float(v.mean() / settings["centre_scale"]),
            fishing_score=float(f.mean() / settings["centre_scale"]),
            length_m=length if length > 0 else None)


def deduplicate(candidates, distance):
    if not candidates:
        return []
    tree = cKDTree([(d["col"], d["row"]) for d in candidates])
    suppressed = np.zeros(len(candidates), dtype=bool)
    kept = []
    for i in sorted(range(len(candidates)), key=lambda i: -candidates[i]["score"]):
        if not suppressed[i]:
            kept.append(candidates[i])
            suppressed[tree.query_ball_point(tree.data[i], distance)] = True
    return kept


def infer_windows(source, mask, model, settings):
    candidates = []
    total = processed = skipped = 0
    size = settings["tile_size_px"]
    for window in shared.windows(source.width, source.height, size, settings["tile_overlap_px"]):
        total += 1
        sea = shared.read_sea(mask, window)
        if not sea.any():
            skipped += 1
            continue
        image, valid = normalize(source.read([1, 2], window=window), settings)
        sea &= valid
        if not sea.any():
            skipped += 1
            continue
        # Decoder requires multiples of 32. Zero is upstream's normalised missing value.
        image = np.pad(image, ((0, 0), (0, size-image.shape[1]), (0, size-image.shape[2])))
        outputs = model.predict(image, settings)
        shared.peak_rss_mb(settings)
        for key in ("center_mask", "vessel_mask", "fishing_mask", "length_mask"):
            if outputs[key].shape != (size, size) or not np.isfinite(outputs[key]).all():
                raise ValueError(f"model returned invalid {key}")
        processed += 1
        for candidate in tile_detections(outputs, settings):
            row, col = candidate["row"], candidate["col"]
            if not (0 <= row < window.height and 0 <= col < window.width and sea[int(row), int(col)]):
                continue
            candidate["row"] += window.row_off
            candidate["col"] += window.col_off
            candidates.append(candidate)
            if len(candidates) > settings["max_candidates"]:
                raise RuntimeError("candidate memory limit exceeded; raise centre_threshold")
    return deduplicate(candidates, settings["dedup_distance_px"]), dict(
        tiles_total=total, tiles_processed=processed, tiles_skipped=skipped,
        candidates_before_dedup=len(candidates))


def detection_features(detections, source, metadata, model_name):
    to_lonlat = Transformer.from_crs(source.crs, 4326, always_xy=True).transform
    features = []
    for index, detection in enumerate(detections, 1):
        lon, lat = to_lonlat(*(source.transform @ (detection["col"] + .5, detection["row"] + .5)))
        identifier = f"xview3-{index:06d}"
        properties = dict(metadata, **detection, id=identifier, lon=lon, lat=lat,
            method=f"xview3:{model_name}", confidence=detection["score"],
            score_unit="peak centre regression /255; uncalibrated", pixel_grid_crs=str(source.crs))
        features.append(dict(type="Feature", id=identifier, properties=properties,
            geometry=dict(type="Point", coordinates=[lon, lat])))
    return features


def infer(scene, data, weights=None, config_path=ROOT / "config.yaml", model=None, *, tag=None):
    started = time.perf_counter()
    metadata, settings = scene_metadata(scene), load_settings(config_path)
    run = run_dir(scene, data)
    suffix = shared.tag_suffix(tag)
    outputs = (f"detections_xview3{suffix}.geojson", f"detections_xview3{suffix}.summary.json")
    shared.ensure_new(run, outputs)
    weights = Path(weights) if weights else Path(data) / "models/xview3_trial" / settings["model"]
    with weights.open("rb") as stream:
        weight_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    if model is None and weight_hash != settings["weights_sha256"]:
        raise ValueError("weights checksum disagrees with selected upstream checkpoint")
    with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2), ExitStack() as stack:
        original = stack.enter_context(rasterio.open(run / "sigma0.tif"))
        validate_input(original, metadata)
        if original.descriptions not in ((None, None), ("VV", "VH")):
            raise ValueError("sigma0.tif bands must be VV,VH")
        mask = shared.open_sea_mask(stack, run, original, metadata)
        source, sea = model_grid(stack, original, mask, settings)
        if model is None:
            model = GPUModel(weights, settings)
        detections, counts = infer_windows(source, sea, model, settings)
        features = detection_features(detections, source, metadata, settings["model"])
        # Check the original preprocess mask too, including warp boundary cases.
        kept = [f for f in features if shared.on_sea(mask, *f["geometry"]["coordinates"])]
        summary = dict(metadata, step="xview3_trial", tag=tag, count=len(kept), **counts,
            original_mask_excluded=len(features)-len(kept), thresholds=settings,
            input_files=[str(run / "sigma0.tif"), str(run / "mask.tif"), str(weights)],
            output_files=list(outputs), config_file=str(Path(config_path).resolve()),
            weights_sha256=weight_hash, gpu_name=model.gpu_name,
            upstream_commit="558c15a979f889851b86a797518268944866e820",
            gpu_peak_reserved_mb=getattr(model, "gpu_peak_mb", None),
            peak_rss_mb=shared.peak_rss_mb(settings), runtime_seconds=time.perf_counter()-started,
            model_grid=dict(crs=str(source.crs), transform=list(source.transform),
                            width=source.width, height=source.height, spacing_m=settings["model_pixel_spacing_m"]),
            input_conversion=f"linear sigma0 -> bilinear 10m local UTM tiles -> 10log10 -> "
                             f"(dB+{settings['db_offset']})/{settings['db_scale']}; invalid bands=0",
            memory_mode="windowed lazy warps, batch1 FP16; capped GDAL cache, warp buffers and candidate list",
            postprocessing="per-tile upstream components; score-sorted radius dedup on 10m grid; no ensemble/TTA",
            length_rule="maximum predicted length in metres within dilated centre component; nonpositive=null",
            position_rule="component centroid in model-grid pixel indices, +0.5 to pixel centre",
            test_set_file=None, validation_status="exploratory; no held-out labelled accuracy; memory fields report this run")
        with tempfile.TemporaryDirectory(prefix=".xview3-", dir=run) as temporary:
            stage = Path(temporary)
            shared.write_json(stage / outputs[0], dict(type="FeatureCollection", **metadata, features=kept))
            shared.write_json(stage / outputs[1], summary)
            shared.publish(stage, run, outputs)
    return summary


def compare(scene, data, config_path=ROOT / "config.yaml", *, tag=None):
    return shared.compare(scene, data, config_path, tag=tag, detector="xview3",
                          settings=load_settings(config_path))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    comparing = bool(argv and argv[0] == "compare")
    if comparing:
        argv.pop(0)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    if not comparing:
        parser.add_argument("--weights", type=Path, help="local selected checkpoint; defaults to shared models/xview3_trial")
    parser.add_argument("--tag")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        summary = (compare(args.scene, data_root(), args.config, tag=args.tag) if comparing else
                   infer(args.scene, data_root(), args.weights, args.config, tag=args.tag))
        print(json.dumps(summary, allow_nan=False))
    except (ValueError, OSError, RuntimeError, ImportError, KeyError) as error:
        parser.exit(1, f"xview3_trial: {error}\n")


if __name__ == "__main__":
    main()
