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
    if settings["peak_rss_limit_mb"] >= 4096:
        raise ValueError("RSS limit must stay under 4GB")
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
    clip = settings["db_clip_range"]
    if clip is not None and (not isinstance(clip, list) or len(clip) != 2
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in clip)
            or clip[0] >= clip[1]):
        raise ValueError("invalid xview3_trial.db_clip_range")
    if type(settings["reject_uncorrected_noise"]) is not bool:
        raise ValueError("invalid xview3_trial.reject_uncorrected_noise")
    for key in ("hybrid_keep_threshold", "hybrid_add_threshold"):
        if not math.isfinite(settings[key]) or not 0 <= settings[key] <= 1:
            raise ValueError(f"invalid xview3_trial.{key}")
    if settings["hybrid_add_threshold"] <= settings["hybrid_keep_threshold"]:
        raise ValueError("hybrid add threshold must exceed keep threshold")
    if not math.isfinite(settings["hybrid_radius_m"]) or settings["hybrid_radius_m"] <= 0:
        raise ValueError("invalid xview3_trial.hybrid_radius_m")
    return settings


def normalize(power, settings, *, excluded=None):
    """Linear sigma0 -> dB -> upstream (dB+40)/15; invalid bands become zero.

    Preserve valid land context. Explicit quality exclusions zero both channels
    and exclude centres; per-band nodata retains upstream's per-band zero rule.
    Clipping is an experimental setting, disabled for upstream compatibility.
    """
    power = np.ma.asarray(power, dtype=np.float32).filled(np.nan)
    if power.ndim != 3 or power.shape[0] != 2:
        raise ValueError("expected VV,VH in that order")
    valid = np.isfinite(power) & (power > 0)
    if excluded is not None:
        excluded = np.asarray(excluded)
        if excluded.dtype != np.bool_ or excluded.shape != power.shape[1:]:
            raise ValueError("quality exclusion must be a boolean mask on the input grid")
        valid &= ~excluded[None]
    db = 10 * np.log10(np.where(valid, power, 1))
    if settings["db_clip_range"] is not None:
        db = np.clip(db, *settings["db_clip_range"])
    image = (db + settings["db_offset"]) / settings["db_scale"]
    image[~valid] = 0
    return image.astype(np.float32), valid.all(axis=0)


def noise_quality(source, settings):
    """Reject known uncorrected inputs; native swath bounds are not output pixels.

    Older rasters without quality metadata remain explicitly 'unknown'. An
    override is for isolated experiments, recorded with the input assessment.
    """
    status = source.tags().get("thermal_noise_removal", "unknown")
    bands = {}
    incomplete = status in ("partial", "not applied")
    for index, pol in enumerate(("VV", "VH"), 1):
        tags = source.tags(index)
        assessment = json.loads(tags.get("noise_assessment", "[]"))
        if not isinstance(assessment, list) or any(not isinstance(a, dict) for a in assessment):
            raise ValueError(f"invalid {pol} noise_assessment")
        skipped = [a.get("swath", "unknown") for a in assessment if a.get("status") == "skipped"]
        band_status = tags.get("thermal_noise_removal", "unknown")
        incomplete |= bool(skipped) or band_status in ("partial", "not applied")
        bands[pol] = dict(thermal_noise_removal=band_status, skipped_swaths=skipped)
    if incomplete and settings["reject_uncorrected_noise"]:
        raise ValueError("xView3 rejects partial/uncorrected thermal-noise inputs; use CFAR. "
                         "reject_uncorrected_noise=false is only for isolated diagnostic runs; "
                         "see docs/research/detector-comparison.md (task 039)")
    return dict(thermal_noise_removal=status, bands=bands,
                known_uncorrected=incomplete, rejection_enabled=settings["reject_uncorrected_noise"])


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
        if settings["gpu_memory_limit_mb"] * 1024**2 > torch.cuda.get_device_properties(0).total_memory:
            raise ValueError("configured GPU memory budget exceeds selected GPU capacity")
        torch.cuda.set_per_process_memory_fraction(settings["gpu_memory_limit_mb"] * 1024**2
            / torch.cuda.get_device_properties(0).total_memory)
        torch.cuda.reset_peak_memory_stats()
        self.model = TimmUnet(encoder=settings.get("encoder", "resnet34"), in_chans=2,
                             channels_last=settings.get("channels_last", False), pretrained=False)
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


class EnsembleModel:
    """Equal per-pixel mean, after class sigmoid, before quantisation/components.

    Reference: selimsef/xview3_solution at 558c15a, inference/run_inference.py
    predict_scene_and_return_mm (lines 60-77). No TTA is applied here.
    Model outputs are copied to CPU one at a time to bound live GPU activations.
    """

    def __init__(self, models):
        self.models = models
        self.gpu_name = models[0].gpu_name

    @property
    def gpu_peak_mb(self):
        return max((getattr(model, "gpu_peak_mb", 0) or 0) for model in self.models)

    def predict(self, image, settings):
        average = {}
        for model in self.models:
            output = model.predict(image, settings)
            for key in ("center_mask", "vessel_mask", "fishing_mask", "length_mask"):
                values = np.asarray(output[key], dtype=np.float32)
                if values.shape != image.shape[1:] or not np.isfinite(values).all():
                    raise ValueError(f"model returned invalid {key}")
                if key not in average:
                    average[key] = values.copy() / len(self.models)
                else:
                    average[key] += values / len(self.models)
        return average


def ensemble_settings(settings, ensemble):
    if ensemble not in ("r34", "full"):
        raise ValueError("ensemble must be r34 or full")
    if ensemble == "r34":
        return [dict(name=settings["model"], sha256=settings["weights_sha256"], encoder="resnet34")]
    assets = settings["ensemble_weights"]
    if (len(assets) != 6 or len({a["name"] for a in assets}) != len(assets)
            or sum(a["size_bytes"] for a in assets) >= 3_000_000_000):
        raise ValueError("full ensemble must contain six distinct checkpoints under 3 GB")
    for asset in assets:
        if (Path(asset["name"]).name != asset["name"] or asset["size_bytes"] <= 0
                or len(asset["sha256"]) != 64):
            raise ValueError("invalid ensemble checkpoint manifest")
    return assets


def load_models(data, settings, ensemble="r34", weights=None, model=None):
    assets = ensemble_settings(settings, ensemble)
    if weights is not None and ensemble != "r34":
        raise ValueError("a single weights override requires ensemble r34")
    paths, receipts = [], []
    # Verify every asset before allocating any model/GPU memory.
    for asset in assets:
        path = Path(weights) if weights else Path(data) / "models/xview3_trial" / asset["name"]
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if model is None and (digest != asset["sha256"]
                or ("size_bytes" in asset and path.stat().st_size != asset["size_bytes"])):
            raise ValueError(f"weights checksum/size disagrees with selected upstream checkpoint: {path.name}")
        paths.append(path)
        receipts.append(dict(name=asset["name"], sha256=digest, size_bytes=path.stat().st_size))
    if model is None:
        models = [GPUModel(path, dict(settings, encoder=asset["encoder"],
                    channels_last=asset.get("channels_last", False)))
                  for path, asset in zip(paths, assets)]
        model = models[0] if len(models) == 1 else EnsembleModel(models)
    return model, paths, receipts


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


def probe_vessels(outputs, sea, window, probes, tree, scores, radius):
    """Maximum raw vessel probability in metric disks, including tile overlaps."""
    centre = [window.row_off + (window.height-1)/2,
              window.col_off + (window.width-1)/2]
    reach = math.hypot(window.height/2, window.width/2) + radius
    for index in tree.query_ball_point(centre, reach):
        row, col = probes[index] - [window.row_off, window.col_off]
        top, bottom = max(0, math.ceil(row-radius)), min(int(window.height), math.floor(row+radius)+1)
        left, right = max(0, math.ceil(col-radius)), min(int(window.width), math.floor(col+radius)+1)
        if top >= bottom or left >= right:
            continue
        yy, xx = np.ogrid[top:bottom, left:right]
        selected = ((yy-row)**2 + (xx-col)**2 <= radius**2) & sea[top:bottom, left:right]
        if selected.any():
            scores[index] = max(scores[index], float(outputs["vessel_mask"][top:bottom, left:right][selected].max()))


def infer_windows(source, mask, model, settings, probes=None):
    candidates = []
    total = processed = skipped = 0
    size = settings["tile_size_px"]
    probes = np.asarray([] if probes is None else probes, dtype=float).reshape(-1, 2)
    scores = np.zeros(len(probes))
    tree = cKDTree(probes) if len(probes) else None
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
        for key in ("vessel_mask", "fishing_mask"):
            if np.any((outputs[key] < 0) | (outputs[key] > 1)):
                raise ValueError(f"model returned invalid probability {key}")
        if tree is not None:
            probe_vessels(outputs, sea, window, probes, tree, scores,
                          settings["hybrid_radius_m"] / settings["model_pixel_spacing_m"])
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
        candidates_before_dedup=len(candidates), probe_vessel_scores=scores.tolist())


def hybrid_detections(candidates, proposals, scores, settings):
    """Keep scored CFAR proposals; add strong learned centres outside CFAR disks."""
    kept = []
    for proposal, score in zip(proposals, scores):
        if score > settings["hybrid_keep_threshold"]:
            kept.append(dict(proposal, cfar_confidence_db=proposal["confidence"],
                score=score, vessel_score=score, is_vessel=True, is_fishing=None,
                source="cfar+xview3", score_unit="maximum vessel probability within hybrid radius"))
    confirmed = len(kept)
    tree = cKDTree([(p["row"], p["col"]) for p in proposals]) if proposals else None
    radius = settings["hybrid_radius_m"] / settings["model_pixel_spacing_m"]
    duplicate = below = added = 0
    for candidate in candidates:
        if tree is not None and tree.query_ball_point([candidate["row"], candidate["col"]], radius):
            duplicate += 1
        elif not candidate["is_vessel"] or candidate["score"] <= settings["hybrid_add_threshold"]:
            below += 1
        else:
            kept.append(dict(candidate, source="xview3", score_unit="peak centre regression /255; uncalibrated"))
            added += 1
    return kept, dict(cfar_proposed=len(proposals), cfar_kept=confirmed,
        cfar_removed=len(proposals)-confirmed, xview3_candidates=len(candidates),
        xview3_added=added, xview3_overlaps_cfar=duplicate, xview3_below_add_rule=below,
        cfar_unverified_kept=0, radius_m=settings["hybrid_radius_m"],
        keep_threshold=settings["hybrid_keep_threshold"], add_threshold=settings["hybrid_add_threshold"],
        rule="CFAR: maximum sea/valid-VV+VH vessel probability in radius strictly > keep threshold; "
             "add: is_vessel and centre score strictly > add threshold, outside every CFAR disk; no unverified CFAR fallback")


def detection_features(detections, source, metadata, model_name):
    to_lonlat = Transformer.from_crs(source.crs, 4326, always_xy=True).transform
    features = []
    for index, detection in enumerate(detections, 1):
        lon, lat = to_lonlat(*(source.transform @ (detection["col"] + .5, detection["row"] + .5)))
        identifier = f"xview3-{index:06d}"
        properties = dict(metadata, **detection)
        properties.update(id=identifier, lon=lon, lat=lat,
            method=f"xview3:{model_name}", confidence=detection["score"],
            score_unit=detection.get("score_unit", "peak centre regression /255; uncalibrated"),
            pixel_grid_crs=str(source.crs))
        features.append(dict(type="Feature", id=identifier, properties=properties,
            geometry=dict(type="Point", coordinates=[lon, lat])))
    return features


def infer_scene(scene, data, weights=None, config_path=ROOT / "config.yaml", model=None,
                *, ensemble="r34", hybrid_candidates=None):
    started = time.perf_counter()
    metadata, settings = scene_metadata(scene), load_settings(config_path)
    run = run_dir(scene, data)
    with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2), ExitStack() as stack:
        original = stack.enter_context(rasterio.open(run / "sigma0.tif"))
        validate_input(original, metadata)
        quality = noise_quality(original, settings)
        if original.descriptions not in ((None, None), ("VV", "VH")):
            raise ValueError("sigma0.tif bands must be VV,VH")
        mask = shared.open_sea_mask(stack, run, original, metadata)
        source, sea = model_grid(stack, original, mask, settings)
        model, paths, hashes = load_models(data, settings, ensemble, weights, model)
        proposals = None
        if hybrid_candidates is not None:
            to_grid = Transformer.from_crs(original.crs, source.crs, always_xy=True).transform
            proposals = []
            for candidate in hybrid_candidates:
                position = original.transform @ (candidate["pixel_col"]+.5, candidate["pixel_row"]+.5)
                col, row = ~source.transform @ to_grid(*position)
                proposals.append(dict(candidate, row=row-.5, col=col-.5))
        detections, counts = infer_windows(source, sea, model, settings,
            probes=None if proposals is None else [(p["row"], p["col"]) for p in proposals])
        scores = counts.pop("probe_vessel_scores")
        if proposals is not None:
            detections, counts["hybrid"] = hybrid_detections(detections, proposals, scores, settings)
        model_name = "+".join(item["name"] for item in hashes)
        features = detection_features(detections, source, metadata, model_name)
        # Check the original preprocess mask too, including warp boundary cases.
        kept = [f for f in features if shared.on_sea(mask, *f["geometry"]["coordinates"])]
        if proposals is not None:
            counts["hybrid"]["final_sources"] = {
                name: sum(f["properties"]["source"] == name for f in kept)
                for name in ("cfar+xview3", "xview3", "cfar")}
            counts["hybrid"]["counts_stage"] = "rules before original-mask recheck; final_sources after recheck"
        summary = dict(metadata, step="xview3_trial", count=len(kept), **counts,
            original_mask_excluded=len(features)-len(kept), thresholds=settings,
            input_files=[str(run / "sigma0.tif"), str(run / "mask.tif"), *map(str, paths)],
            config_file=str(Path(config_path).resolve()), ensemble=ensemble, models=model_name,
            weights=hashes, weights_sha256=hashes[0]["sha256"], gpu_name=model.gpu_name,
            upstream_commit="558c15a979f889851b86a797518268944866e820",
            gpu_peak_reserved_mb=getattr(model, "gpu_peak_mb", None),
            peak_rss_mb=shared.peak_rss_mb(settings), runtime_seconds=time.perf_counter()-started,
            model_grid=dict(crs=str(source.crs), transform=list(source.transform),
                            width=source.width, height=source.height, spacing_m=settings["model_pixel_spacing_m"]),
            input_conversion=f"linear sigma0 -> bilinear 10m local UTM tiles -> 10log10 -> "
                             f"optional dB clip={settings['db_clip_range']} -> "
                             f"(dB+{settings['db_offset']})/{settings['db_scale']}; invalid bands=0",
            input_noise_quality=quality,
            memory_mode="windowed lazy warps, batch1 FP16; capped GDAL cache, warp buffers and candidate list",
            postprocessing="equal per-pixel model mean after class sigmoid, before quantisation; per-tile components; score-sorted radius dedup on 10m grid; no TTA",
            ensemble_reference="https://github.com/selimsef/xview3_solution/blob/558c15a979f889851b86a797518268944866e820/inference/run_inference.py#L60-L77",
            length_rule="maximum predicted length in metres within dilated centre component; nonpositive=null",
            position_rule="component centroid in model-grid pixel indices, +0.5 to pixel centre",
            test_set_file=None, validation_status="exploratory; no held-out labelled accuracy; memory fields report this run")
    return kept, summary


def infer(scene, data, weights=None, config_path=ROOT / "config.yaml", model=None, *, tag=None):
    run = run_dir(scene, data)
    suffix = shared.tag_suffix(tag)
    outputs = (f"detections_xview3{suffix}.geojson", f"detections_xview3{suffix}.summary.json")
    shared.ensure_new(run, outputs)
    features, summary = infer_scene(scene, data, weights, config_path, model)
    summary.update(tag=tag, output_files=list(outputs))
    with tempfile.TemporaryDirectory(prefix=".xview3-", dir=run) as temporary:
        stage = Path(temporary)
        shared.write_json(stage / outputs[0], dict(type="FeatureCollection", **scene_metadata(scene), features=features))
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
