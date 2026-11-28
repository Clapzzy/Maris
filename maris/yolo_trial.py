"""Isolated SAR YOLO trial; torch is imported only by the real GPU adapter.

The selected public checkpoint documents grayscale chips but does not document
its training radiometric stretch. The configured fixed VV/VH dB rendering is an
explicit cross-domain experiment, not a claim to reproduce training inputs.
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import re
import resource
import sys
import tempfile
import time

import numpy as np
from pyproj import Geod, Transformer
import rasterio
from rasterio.windows import Window
from shapely.geometry import Point, Polygon, box, mapping, shape
from shapely.ops import unary_union
from shapely.strtree import STRtree
import yaml

from maris.landmask import buffered_land
from maris.preprocess import png_metadata, scene_metadata, validate_input, validate_tags
from maris.scene_id import data_root, run_dir

ROOT = Path(__file__).resolve().parents[1]
GEOD = Geod(ellps="WGS84")


def load_settings(path=ROOT / "config.yaml", band=None):
    settings = yaml.safe_load(Path(path).read_text())["yolo_trial"]
    if band is not None:
        settings["band"] = band
    if settings["band"] == 2:
        settings["db_range"] = settings["vh_db_range"]
    for key in ("tile_size_px", "max_detections_per_tile", "max_candidates",
                "gdal_cache_mb", "peak_rss_limit_mb", "crop_grid_rows", "crop_grid_cols", "crop_display_px"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"invalid yolo_trial.{key}")
    if not (type(settings["tile_overlap_px"]) is int
            and 0 <= settings["tile_overlap_px"] < settings["tile_size_px"] <= 2048):
        raise ValueError("tile size must be <=2048 and exceed overlap")
    if settings["band"] not in (1, 2):
        raise ValueError("band must be 1 (VV) or 2 (VH)")
    low, high = settings["db_range"]
    if not (math.isfinite(low) and math.isfinite(high) and low < high):
        raise ValueError("invalid dB range")
    for key in ("confidence", "nms_iou"):
        if not 0 < settings[key] <= 1:
            raise ValueError(f"invalid yolo_trial.{key}")
    for key in ("match_distance_m", "offshore_distance_m", "large_ship_length_m", "crop_size_m"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"invalid yolo_trial.{key}")
    edges = settings["confidence_histogram_edges"]
    if (len(edges) < 2 or edges[0] != 0 or edges[-1] != 1
            or any(not a < b for a, b in zip(edges, edges[1:]))):
        raise ValueError("confidence histogram must span [0,1]")
    return settings


def peak_rss_mb(settings):
    measured = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    if measured > settings["peak_rss_limit_mb"]:
        raise RuntimeError(f"peak RSS {measured:.1f}MB exceeds configured limit; outputs not published")
    return measured


def render_tile(power, db_range):
    """Linear sigma0 -> 10 log10 -> fixed clip -> round uint8 -> HWC grayscale.

    No tile percentile scaling, channel mixing or speckle filter. Invalid pixels
    are black; Ultralytics handles letterboxing and division by 255 itself.
    """
    valid = np.isfinite(power) & (power > 0)
    low, high = db_range
    db = 10 * np.log10(np.where(valid, power, 1).astype("float64"))
    gray = np.rint((np.clip(db, low, high) - low) * 255 / (high - low)).astype("uint8")
    gray[~valid] = 0
    return np.repeat(gray[:, :, None], 3, axis=2), valid


def windows(width, height, size, overlap):
    """Every read is bounded; trailing windows are clipped to the source."""
    stride = size - overlap
    if not 0 < stride <= size:
        raise ValueError("tile size must exceed nonnegative overlap")
    for row in range(0, max(height - size, 0) + stride, stride):
        for col in range(0, max(width - size, 0) + stride, stride):
            yield Window(col, row, min(size, width - col), min(size, height - row))


def nms(boxes, scores, threshold):
    """Greedy global IoU NMS, indexed to avoid a dense all-pairs matrix."""
    if not len(boxes):
        return []
    boxes = np.asarray(boxes, dtype=float)
    tree = STRtree([box(*item) for item in boxes])
    suppressed = np.zeros(len(boxes), dtype=bool)
    kept = []
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    for index in np.argsort(-np.asarray(scores), kind="stable"):
        if suppressed[index]:
            continue
        kept.append(int(index))
        nearby = tree.query(box(*boxes[index]))
        others = boxes[nearby]
        sides = np.maximum(0, np.minimum(boxes[index, 2:], others[:, 2:])
                           - np.maximum(boxes[index, :2], others[:, :2]))
        intersection = sides[:, 0] * sides[:, 1]
        iou = intersection / (areas[index] + areas[nearby] - intersection)
        suppressed[nearby[iou > threshold]] = True
    return kept


class GPUModel:
    """The only torch-dependent component. No CPU fallback or weight downloads."""

    def __init__(self, weights):
        if not Path(weights).is_file():
            raise FileNotFoundError(f"local weights missing: {weights}")
        # Set before import: no platform sync, model auto-install or downloads.
        os.environ["YOLO_OFFLINE"] = "true"
        os.environ["YOLO_AUTOINSTALL"] = "false"
        os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(weights).resolve().parent / ".ultralytics"))
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable; check NVIDIA driver before starting the scene job")
        from ultralytics import YOLO
        self.model = YOLO(str(weights), task="detect")
        self.gpu_name = torch.cuda.get_device_name(0)

    def predict(self, image, settings):
        result = self.model.predict(image, device=0, imgsz=settings["tile_size_px"],
            conf=settings["confidence"], iou=settings["nms_iou"],
            max_det=settings["max_detections_per_tile"], batch=1, verbose=False,
            save=False, stream=False)[0]
        if result.boxes is None:
            raise ValueError("checkpoint did not return axis-aligned detection boxes")
        return (result.boxes.xyxy.cpu().numpy(), result.boxes.conf.cpu().numpy())


def open_sea_mask(stack, run, source, metadata):
    """Preprocess owns the AOI, coast buffer and validity exclusions."""
    path = run / "mask.tif"
    if not path.is_file():
        raise FileNotFoundError("need preprocess mask.tif; refusing inference/comparison without AOI sea mask")
    mask = stack.enter_context(rasterio.open(path))
    if (mask.shape != source.shape or mask.crs != source.crs
            or mask.transform != source.transform or mask.count != 1):
        raise ValueError("sea mask grid disagrees with sigma0.tif")
    validate_tags(mask.tags(), metadata, "mask.tif")
    return mask


def read_sea(mask, window):
    sea = mask.read(1, window=window)
    if not np.isin(sea, [0, 1]).all():
        raise ValueError("sea mask must use 1=sea, 0=excluded")
    return sea.astype(bool)


def infer_windows(source, mask, model, settings):
    candidates, scores = [], []
    processed = skipped = total = 0
    for window in windows(source.width, source.height, settings["tile_size_px"],
                          settings["tile_overlap_px"]):
        total += 1
        sea = read_sea(mask, window)
        if not sea.any():
            skipped += 1
            continue
        power = source.read(settings["band"], window=window)
        image, valid = render_tile(power, settings["db_range"])
        sea &= valid
        if not sea.any():
            skipped += 1
            continue
        image[~sea] = 0
        boxes, confidence = model.predict(image, settings)
        peak_rss_mb(settings)
        processed += 1
        boxes = np.asarray(boxes, dtype=float).reshape(-1, 4)
        confidence = np.asarray(confidence, dtype=float).reshape(-1)
        if len(boxes) != len(confidence):
            raise ValueError("model box/confidence lengths disagree")
        for bbox, score in zip(boxes, confidence):
            if (not np.isfinite(bbox).all() or not math.isfinite(score)
                    or not settings["confidence"] <= score <= 1):
                continue
            bbox[[0, 2]] = np.clip(bbox[[0, 2]], 0, window.width)
            bbox[[1, 3]] = np.clip(bbox[[1, 3]], 0, window.height)
            x, y = (bbox[:2] + bbox[2:]) / 2
            if (bbox[2] <= bbox[0] or bbox[3] <= bbox[1]
                    or not 0 <= x < window.width or not 0 <= y < window.height
                    or not sea[int(y), int(x)]):
                continue
            bbox += [window.col_off, window.row_off, window.col_off, window.row_off]
            candidates.append(bbox.tolist())
            scores.append(float(score))
            if len(candidates) > settings["max_candidates"]:
                raise RuntimeError("candidate memory limit exceeded; increase confidence threshold")
    kept = nms(candidates, scores, settings["nms_iou"])
    return [(candidates[i], scores[i]) for i in kept], dict(
        tiles_total=total, tiles_processed=processed, tiles_skipped=skipped,
        candidates_before_nms=len(candidates))


def detection_features(detections, source, metadata, method):
    to_lonlat = Transformer.from_crs(source.crs, 4326, always_xy=True).transform
    features = []
    for index, (bbox, confidence) in enumerate(detections, 1):
        x1, y1, x2, y2 = bbox
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        lon, lat = to_lonlat(*(source.transform @ (cx, cy)))
        corners = [to_lonlat(*(source.transform @ point)) for point in
                   ((x1, y1), (x2, y1), (x2, y2), (x1, y2))]
        length = max(GEOD.inv(*a, *b)[2] for a, b in zip(corners, corners[1:] + corners[:1]))
        identifier = f"yolo-{index:06d}"
        properties = dict(metadata, id=identifier, method=method, confidence=confidence,
            confidence_unit="probability", length_m=length, lon=lon, lat=lat,
            pixel_col=cx - .5, pixel_row=cy - .5, bbox_pixel_xyxy=bbox)
        features.append(dict(type="Feature", id=identifier, properties=properties,
                             geometry=dict(type="Point", coordinates=[lon, lat])))
    return features


def ensure_new(run, names):
    for name in names:
        if (run / name).exists() or (run / name).is_symlink():
            raise FileExistsError(f"refusing to overwrite {run / name}")


def tag_suffix(tag):
    if tag is None:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", tag):
        raise ValueError("tag must use letters, digits, hyphens or underscores and start with a letter/digit")
    return f".{tag}"


def publish(stage, run, names):
    """Refuse replacements, roll back partial publication, summary last."""
    linked = []
    try:
        for name in names:
            os.link(stage / name, run / name)
            linked.append(run / name)
    except OSError:
        for path in linked:
            path.unlink()
        raise


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def infer(scene, data, weights, config_path=ROOT / "config.yaml", model=None, *, band=None, tag=None):
    started = time.perf_counter()
    metadata = scene_metadata(scene)
    settings = load_settings(config_path, band=band)
    run = run_dir(scene, data)
    suffix = tag_suffix(tag)
    outputs = (f"detections_yolo{suffix}.geojson", f"detections_yolo{suffix}.summary.json")
    ensure_new(run, outputs)
    weights = Path(weights)
    # Hash before model loading; input checkpoint is a local immutable artifact.
    with weights.open("rb") as stream:
        weight_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    if model is None:
        model = GPUModel(weights)
    inputs = [str(run / "sigma0.tif"), str(weights)]
    with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2), ExitStack() as stack:
        source = stack.enter_context(rasterio.open(run / "sigma0.tif"))
        validate_input(source, metadata)
        mask = open_sea_mask(stack, run, source, metadata)
        inputs.append(str(run / "mask.tif"))
        detections, counts = infer_windows(source, mask, model, settings)
        features = detection_features(detections, source, metadata, f"yolo:{weights.stem}")
        edges = settings["confidence_histogram_edges"]
        histogram = np.histogram([score for _, score in detections], bins=edges)[0].tolist()
        summary = dict(metadata, step="yolo_trial", tag=tag, count=len(features), **counts,
            confidence_histogram=dict(edges=edges, counts=histogram), thresholds=settings,
            input_files=inputs, config_file=str(Path(config_path).resolve()), output_files=list(outputs),
            weights_sha256=weight_hash, gpu_name=model.gpu_name,
            peak_rss_mb=peak_rss_mb(settings),
            runtime_seconds=time.perf_counter() - started,
            memory_mode="windowed band reads, one tile/batch; capped candidate list and GDAL cache",
            input_conversion=settings["input_provenance"],
            length_rule="maximum geodesic length of four axis-aligned bbox edges; not hull length",
            position_rule="bbox edge-coordinate centre; pixel_col/row index centres start at zero",
            footprint=mapping(box(*source.bounds)),
            test_set_file=None, validation_status="exploratory; no held-out hand labels or verified training stretch")
        with tempfile.TemporaryDirectory(prefix=".yolo-", dir=run) as temporary:
            stage = Path(temporary)
            write_json(stage / outputs[0], dict(type="FeatureCollection", **metadata, features=features))
            write_json(stage / outputs[1], summary)
            publish(stage, run, outputs)
    return summary


def match_points(left, right, distance_m):
    """Maximum-cardinality one-to-one matches, with exact WGS84 distance gates.

    Sparse spherical neighbour query first, then geodesic verification. Never
    allocate a scene-sized NxM distance matrix or count one box twice.
    """
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import maximum_bipartite_matching
    from scipy.spatial import cKDTree

    if not len(left) or not len(right):
        return []

    def sphere(points):
        radians = np.radians(np.asarray(points))
        lon, lat = radians[:, 0], radians[:, 1]
        return np.column_stack((np.cos(lat) * np.cos(lon),
                                np.cos(lat) * np.sin(lon), np.sin(lat)))

    # A slightly conservative ellipsoid radius makes the sphere query a superset.
    neighbours = cKDTree(sphere(right)).query_ball_point(sphere(left), distance_m / GEOD.b * 1.01)
    rows, cols = [], []
    for i, nearby in enumerate(neighbours):
        for j in sorted(nearby):
            if GEOD.inv(*left[i], *right[j])[2] <= distance_m:
                rows.append(i)
                cols.append(j)
    graph = csr_matrix((np.ones(len(rows), dtype="uint8"), (rows, cols)),
                       shape=(len(left), len(right)))
    matched = maximum_bipartite_matching(graph, perm_type="column")
    return [(i, int(j)) for i, j in enumerate(matched) if j >= 0]


def read_features(path, metadata):
    collection = json.loads(path.read_text())
    validate_tags(collection, metadata, path.name)
    if collection["type"] != "FeatureCollection":
        raise ValueError(f"{path.name} must be a FeatureCollection")
    features = collection["features"]
    for feature in features:
        validate_tags(feature.get("properties", {}), metadata, path.name)
        geometry = feature["geometry"]
        coords = geometry["coordinates"]
        if (geometry["type"] != "Point" or len(coords) != 2
                or not all(math.isfinite(value) for value in coords)
                or not (-180 <= coords[0] <= 180 and -90 <= coords[1] <= 90)):
            raise ValueError(f"{path.name} must contain finite lon/lat points")
    return features


def coordinates(features):
    return [feature["geometry"]["coordinates"] for feature in features]


def on_sea(mask, lon, lat):
    row, col = mask.index(lon, lat)
    return (0 <= row < mask.height and 0 <= col < mask.width
            and bool(read_sea(mask, Window(col, row, 1, 1))[0, 0]))


def select_ais(rows, footprint, excluded_land):
    """Land was buffered in metres; boundary points satisfy the inclusive gate."""
    selected = []
    for row in rows:
        point = Point(row["lon"], row["lat"])
        if not footprint.covers(point):
            continue
        if excluded_land.contains(point):
            continue
        selected.append(row)
    return selected


def compare_counts(yolo, cfar, ais_rows, settings, *, detector="yolo"):
    """Pure count logic; None means unavailable, [] means available and empty."""
    distance = settings["match_distance_m"]
    pairs = None if cfar is None else match_points(yolo, cfar, distance)
    result = {f"{detector}_count": len(yolo), "cfar_count": None if cfar is None else len(cfar),
        f"cfar_{detector}_intersection": None if pairs is None else len(pairs),
        f"{detector}_only": None if pairs is None else len(yolo) - len(pairs),
        "cfar_only": None if pairs is None else len(cfar) - len(pairs), "ais_recall": None}
    if ais_rows is not None:
        metrics = {}
        large_key = f"length_ge_{settings['large_ship_length_m']:g}m"
        for name, rows in (("overall", ais_rows), (large_key, [row for row in ais_rows
                if row.get("length") is not None and row["length"] >= settings["large_ship_length_m"]])):
            points = [(row["lon"], row["lat"]) for row in rows]
            counts = {"eligible_ships": len(rows)}
            for detector_name, detections in ((detector, yolo), ("cfar", cfar)):
                matches = None if detections is None else len(match_points(points, detections, distance))
                counts[detector_name + "_matched"] = matches
                counts[detector_name + "_recall"] = (matches / len(rows)
                    if len(rows) and matches is not None else None)
            metrics[name] = counts
        result["ais_recall"] = metrics
    return result, pairs


def example_points(yolo, cfar, pairs, ais, distance_m, *, detector_label="YOLO"):
    """Round-robin categories; no repeated examples to fill an empty grid."""
    from itertools import zip_longest
    categories = []
    if pairs is not None:
        paired_yolo, paired_cfar = {i for i, _ in pairs}, {j for _, j in pairs}
        categories.extend([
            [(f"{detector_label}-only", point) for i, point in enumerate(yolo) if i not in paired_yolo],
            [("CFAR-only", point) for j, point in enumerate(cfar) if j not in paired_cfar],
            [("both", yolo[i]) for i, _ in pairs]])
    else:
        categories.append([(f"{detector_label} (CFAR unavailable)", point) for point in yolo])
    if ais is not None:
        points = [(row["lon"], row["lat"]) for row in ais]
        hit_yolo = {i for i, _ in match_points(points, yolo, distance_m)}
        hit_cfar = {i for i, _ in match_points(points, cfar or [], distance_m)}
        categories.append([("AIS-missed (both)" if cfar is not None else f"AIS-missed ({detector_label})", point)
                           for i, point in enumerate(points) if i not in hit_yolo | hit_cfar])
    return [item for group in zip_longest(*categories) for item in group if item is not None]


def crop_grid(path, source, examples, yolo, cfar, ais, settings, metadata, *, detector_label="YOLO"):
    """Render exactly the configured number of slots using only 1km windows."""
    from PIL import Image, ImageDraw
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds

    size = settings["crop_display_px"]
    rows, cols = settings["crop_grid_rows"], settings["crop_grid_cols"]
    label_height = 42
    image = Image.new("RGB", (cols * size, rows * (size + label_height)), "#202020")
    draw = ImageDraw.Draw(image)
    low, high = settings["db_range"]
    ais_points = [] if ais is None else [(row["lon"], row["lat"]) for row in ais]
    for index in range(rows * cols):
        x0, y0 = (index % cols) * size, (index // cols) * (size + label_height)
        if index >= len(examples):
            draw.text((x0 + 4, y0 + 4), "No additional examples", fill="white")
            continue
        label, (lon, lat) = examples[index]
        half = settings["crop_size_m"] / 2
        west = GEOD.fwd(lon, lat, 270, half)[0]
        east = GEOD.fwd(lon, lat, 90, half)[0]
        south = GEOD.fwd(lon, lat, 180, half)[1]
        north = GEOD.fwd(lon, lat, 0, half)[1]
        window = from_bounds(west, south, east, north, source.transform)
        power = source.read(settings["band"], window=window, boundless=True,
            fill_value=np.nan, out_shape=(size, size), resampling=Resampling.nearest)
        rgb, _ = render_tile(power, settings["db_range"])
        image.paste(Image.fromarray(rgb), (x0, y0 + label_height))
        draw.text((x0 + 4, y0 + 2), label, fill="white")
        draw.text((x0 + 4, y0 + 15), f"{lon:.4f}, {lat:.4f}", fill="white")
        draw.text((x0 + 4, y0 + 28), f"{low}..{high} dB; {2*half:g}m", fill="white")
        for points, color in ((yolo, "red"), (cfar or [], "cyan"), (ais_points, "yellow")):
            for x, y in points:
                if west <= x <= east and south <= y <= north:
                    px = x0 + (x - west) / (east - west) * (size - 1)
                    py = y0 + label_height + (north - y) / (north - south) * (size - 1)
                    draw.ellipse((px - 3, py - 3, px + 3, py + 3), outline=color, width=1)
    image.save(path, pnginfo=png_metadata(dict(metadata,
        legend=f"red={detector_label}, cyan=CFAR, yellow=AIS; intensity in configured dB range",
        crop_size_m=settings["crop_size_m"], examples_shown=min(len(examples), rows * cols))))


def compare(scene, data, config_path=ROOT / "config.yaml", *, band=None, tag=None,
            detector="yolo", settings=None):
    import pyarrow.parquet as pq

    started = time.perf_counter()
    if detector not in ("yolo", "xview3"):
        raise ValueError("unsupported comparison detector")
    detector_label = "YOLO" if detector == "yolo" else "xView3"
    provided_settings = settings is not None
    metadata = scene_metadata(scene)
    settings = dict(settings) if provided_settings else load_settings(config_path, band=band)
    run = run_dir(scene, data)
    suffix = tag_suffix(tag)
    outputs = (f"{detector}_compare{suffix}.png", f"{detector}_compare{suffix}.summary.json")
    ensure_new(run, outputs)
    yolo_path = run / f"detections_{detector}{suffix}.geojson"
    cfar_path = run / "detections.geojson"
    if not cfar_path.exists():
        cfar_path = run / "detect.geojson"  # Existing CFAR module's current filename.
    yolo = coordinates(read_features(yolo_path, metadata))
    cfar = coordinates(read_features(cfar_path, metadata)) if cfar_path.exists() else None
    inputs = [str(run / "sigma0.tif"), str(yolo_path)]
    inference_summary = run / f"detections_{detector}{suffix}.summary.json"
    if inference_summary.exists():
        previous = json.loads(inference_summary.read_text())
        validate_tags(previous, metadata, inference_summary.name)
        inputs.append(str(inference_summary))
        if band is None:
            if provided_settings:
                settings["band"] = previous["thresholds"]["band"]
                if settings["band"] not in (1, 2):
                    raise ValueError("invalid inference-summary band")
            else:
                settings = load_settings(config_path, band=previous["thresholds"]["band"])
            low, high = previous["thresholds"]["db_range"]
            if not (math.isfinite(low) and math.isfinite(high) and low < high):
                raise ValueError("invalid inference-summary dB range")
            settings["db_range"] = [low, high]
    if cfar is not None:
        inputs.append(str(cfar_path))
    ais_path = run / "ais_at_scene.parquet"
    rows = None
    ais_reason = "ais_at_scene.parquet unavailable"
    with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2), ExitStack() as stack:
        source = stack.enter_context(rasterio.open(run / "sigma0.tif"))
        validate_input(source, metadata)
        mask = open_sea_mask(stack, run, source, metadata)
        inputs.append(str(run / "mask.tif"))
        excluded = {detector: 0, "cfar": None if cfar is None else 0, "ais": None}
        for name, points in ((detector, yolo), ("cfar", cfar)):
            if points is not None:
                kept = [point for point in points if on_sea(mask, *point)]
                excluded[name] = len(points) - len(kept)
                points[:] = kept
        footprint = Polygon([source.transform @ point for point in
                             ((0, 0), (source.width, 0), (source.width, source.height), (0, source.height))])
        if ais_path.exists():
            inputs.append(str(ais_path))
            all_rows = pq.read_table(ais_path).to_pylist()
            for row in all_rows:
                tags = dict(row)
                if tags.get("acquisition_time_utc") is not None:
                    tags["acquisition_time_utc"] = tags["acquisition_time_utc"].isoformat()
                validate_tags(tags, metadata, ais_path.name)
            ais_summary = run / "ais_lookup.summary.json"
            if ais_summary.exists():
                lookup_summary = json.loads(ais_summary.read_text())
                validate_tags(lookup_summary, metadata, ais_summary.name)
                footprint = footprint.intersection(shape(lookup_summary["footprint"]))
                inputs.append(str(ais_summary))
            land_path = Path(data) / "context/land.gpkg"
            if land_path.exists():
                inputs.append(str(land_path))
                # Fetch land beyond scene edges, then buffer in a local metre CRS.
                buffered, metric_crs = buffered_land(land_path, source.bounds,
                                                     settings["offshore_distance_m"])
                rows = select_ais(all_rows, footprint, unary_union(buffered))
                sea_rows = [row for row in rows if on_sea(mask, row["lon"], row["lat"])]
                excluded["ais"] = len(rows) - len(sea_rows)
                # Exclude unobserved/nodata pixels from recall denominator.
                eligible = []
                for row in sea_rows:
                    pixel_row, pixel_col = source.index(row["lon"], row["lat"])
                    if 0 <= pixel_row < source.height and 0 <= pixel_col < source.width:
                        value = source.read(settings["band"],
                            window=Window(pixel_col, pixel_row, 1, 1))[0, 0]
                        if math.isfinite(value) and value > 0:
                            eligible.append(row)
                rows = eligible
                ais_reason = None
            else:
                ais_reason = "context/land.gpkg unavailable; cannot establish 1km offshore denominator"
        counts, pairs = compare_counts(yolo, cfar, rows, settings, detector=detector)
        examples = example_points(yolo, cfar, pairs, rows, settings["match_distance_m"], detector_label=detector_label)
        summary = dict(metadata, step=f"{detector}_compare", tag=tag, **counts, thresholds=settings,
            sea_mask_excluded=excluded,
            cfar_available=cfar is not None, ais_available=rows is not None, ais_unavailable_reason=ais_reason,
            reference_file=str(ais_path) if rows is not None else None, test_set_file=None,
            metric_note="AIS-at-scene proxy recall only; not precision or held-out human-label recall",
            match_rule="maximum-cardinality one-to-one within WGS84 geodesic distance (inclusive)",
            ais_selection="inside preprocess sea mask, scene footprint and valid sigma0, outside local-metric 1km land buffer",
            input_files=inputs, output_files=list(outputs),
            examples_shown=min(len(examples), settings["crop_grid_rows"] * settings["crop_grid_cols"]),
            crop_legend=f"red={detector_label}; cyan=CFAR; yellow=AIS; empty slots mean no further examples")
        if rows is not None:
            summary["offshore_metric_crs"] = metric_crs
        with tempfile.TemporaryDirectory(prefix=f".{detector}-compare-", dir=run) as temporary:
            stage = Path(temporary)
            crop_grid(stage / outputs[0], source, examples, yolo, cfar, rows, settings, metadata,
                      detector_label=detector_label)
            summary["runtime_seconds"] = time.perf_counter() - started
            summary["peak_rss_mb"] = peak_rss_mb(settings)
            write_json(stage / outputs[1], summary)
            publish(stage, run, outputs)
    return summary


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    comparing = bool(argv and argv[0] == "compare")
    if comparing:
        argv.pop(0)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--band", type=int, choices=(1, 2),
                        help="1=VV, 2=VH; comparison defaults to the inference summary's rendering")
    parser.add_argument("--tag", help="artifact suffix using letters, digits, hyphens and underscores")
    if not comparing:
        parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        summary = (compare(args.scene, data_root(), args.config, band=args.band, tag=args.tag) if comparing
                   else infer(args.scene, data_root(), args.weights, args.config, band=args.band, tag=args.tag))
        print(json.dumps(summary, allow_nan=False))
    except (ValueError, OSError, RuntimeError, ImportError, KeyError) as error:
        parser.exit(1, f"yolo_trial: {error}\n")


if __name__ == "__main__":
    main()
