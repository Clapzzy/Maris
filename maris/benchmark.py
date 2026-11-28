"""Ingest held-out xView3 scenes and benchmark the existing ship detectors."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import pickle
import shutil
import sys
import tarfile
import tempfile
import time

import numpy as np
from pyproj import Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.warp import calculate_default_transform
from shapely.geometry import Point, Polygon, mapping
import yaml

from maris import accuracy
from maris.preprocess import ROOT, scene_metadata, sigma0_to_rgb, windows
from maris.scene_id import acquisition_in_interval

METHODS = ("cfar", "xview3", "hybrid")
SHORE_CLASSES = ("near", "coastal", "offshore", "unknown")
CLI_ERRORS = (ValueError, OSError, KeyError, TypeError, RuntimeError, ImportError,
              rasterio.errors.RasterioError)


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def settings_from(path):
    config = yaml.safe_load(Path(path).read_text())
    settings = config["benchmark"]
    for key in ("window_size_px", "gdal_cache_mb"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"benchmark.{key} must be a positive integer")
    edges = settings["shore_edges_km"]
    if (len(edges) != 2 or any(type(x) not in (int, float) or not math.isfinite(x) for x in edges)
            or not 0 < edges[0] < edges[1]):
        raise ValueError("benchmark.shore_edges_km must be two increasing positive distances")
    if settings["shore_distance_unit"] not in (None, "m", "km"):
        raise ValueError("benchmark.shore_distance_unit must be null, m or km")
    spacing = settings["shoreline_pixel_spacing_m"]
    if type(spacing) not in (int, float) or not math.isfinite(spacing) or spacing <= 0:
        raise ValueError("benchmark.shoreline_pixel_spacing_m must be positive")
    return config


def safe_id(value, prefixed=False):
    if prefixed:
        if not value.startswith("xv3_"):
            raise ValueError("benchmark scene must start with xv3_")
        value = value[4:]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value):
        raise ValueError("unsafe xView3 scene ID")
    return value


def number(value, field, nonnegative=False):
    if value is None or str(value).strip().lower() in ("", "nan", "none", "null"):
        return None
    result = float(value)
    if not math.isfinite(result) or (nonnegative and result < 0):
        raise ValueError(f"invalid {field}")
    return result


def boolean(value):
    text = str(value).strip().lower()
    if text in ("true", "1", "1.0"):
        return True
    if text in ("false", "0", "0.0"):
        return False
    raise ValueError("is_vessel must be true or false for HIGH/MEDIUM labels")


def read_labels(csv_path, scene, source, metadata):
    to_wgs = Transformer.from_crs(source.crs, 4326, always_xy=True)
    corners = [(0, 0), (source.width, 0), (source.width, source.height), (0, source.height)]
    # Projected straight edges curve in WGS84. Densify the survey footprint.
    boundary = []
    for start, end in zip(corners, corners[1:] + corners[:1]):
        for fraction in np.linspace(0, 1, 21):
            corner = tuple(a + (b - a) * fraction for a, b in zip(start, end))
            boundary.append(to_wgs.transform(*(source.transform @ corner)))
    footprint = Polygon(boundary)
    features = []
    with csv_path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if "scene_id" not in (reader.fieldnames or []):
            raise ValueError("validation.csv needs scene_id")
        for row_number, row in enumerate(reader, 2):
            if row["scene_id"] != scene:
                continue
            confidence = row.get("confidence", "").strip().upper()
            if confidence not in ("HIGH", "MEDIUM", "LOW"):
                raise ValueError(f"row {row_number}: invalid confidence")
            category = ("unsure" if confidence == "LOW" else
                        "ship" if boolean(row.get("is_vessel")) else "platform")
            r = number(row.get("detect_scene_row"), "detect_scene_row")
            c = number(row.get("detect_scene_column"), "detect_scene_column")
            if r is not None and c is not None:
                if not (0 <= r < source.height and 0 <= c < source.width):
                    raise ValueError(f"row {row_number}: label pixel outside scene")
                lon, lat = to_wgs.transform(*(source.transform @ (c + .5, r + .5)))
            else:
                lon = number(row.get("detect_lon", row.get("lon", row.get("longitude"))), "longitude")
                lat = number(row.get("detect_lat", row.get("lat", row.get("latitude"))), "latitude")
                if lon is None or lat is None:
                    raise ValueError(f"row {row_number}: label needs row/column or lon/lat")
            geometry = dict(type="Point", coordinates=[lon, lat])
            accuracy.centre(dict(geometry=geometry))
            if not footprint.covers(Point(lon, lat)):
                raise ValueError(f"row {row_number}: label outside scene")
            length = number(row.get("vessel_length_m"), "vessel_length_m", True)
            distance = number(row.get("distance_from_shore_km"), "distance_from_shore_km", True)
            props = dict(metadata, length_m=length if length else None, split="test",
                         confidence=confidence, is_fishing=row.get("is_fishing"),
                         distance_from_shore_km=distance, source_csv_row=row_number,
                         **{"class": category})
            features.append(dict(type="Feature", id=f"xv3-label-{row_number}", geometry=geometry,
                                 properties=props))
    return dict(type="FeatureCollection", **metadata, split="test", features=features,
                labelled_areas=[mapping(footprint)], source_labels_file=str(csv_path.resolve()),
                source_split="xView3 validation", benchmark_scene_id=f"xv3_{scene}")


def ingest(xview3, scene, data, config_path=ROOT / "config.yaml", product_name=None):
    started = time.perf_counter()
    scene = safe_id(scene)
    config = settings_from(config_path)
    settings = config["benchmark"]
    data, xview3 = Path(data).resolve(), Path(xview3).resolve()
    source_dir = xview3 / scene
    run = data / "runs" / f"xv3_{scene}"
    label_path = data / "labels" / f"xv3_{scene}.geojson"
    for path in (run, label_path):
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"refusing to overwrite {path}")
    inputs = [source_dir / "VV_dB.tif", source_dir / "VH_dB.tif", xview3 / "validation.csv"]
    sidecar = source_dir / "metadata.json"
    with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2), ExitStack() as stack:
        vv, vh = [stack.enter_context(rasterio.open(p)) for p in inputs[:2]]
        if (not vv.crs or vv.count != 1 or vh.count != 1 or vv.crs != vh.crs
                or vv.shape != vh.shape or vv.transform != vh.transform):
            raise ValueError("VV_dB.tif and VH_dB.tif must be aligned single-band georeferenced rasters")
        products = [p for p in (product_name, vv.tags().get("product_name"),
                               vh.tags().get("product_name")) if p]
        if sidecar.exists():
            products.append(json.loads(sidecar.read_text())["product_name"])
            inputs.append(sidecar)
        if not products:
            raise ValueError("source product name required: --product-name, metadata.json or raster product_name tag")
        metadata = scene_metadata(products[0])
        if any(scene_metadata(p) != metadata for p in products[1:]):
            raise ValueError("source product names disagree")
        for source in (vv, vh):
            for key in ("acquisition_time", "acquisition_time_utc"):
                if key in source.tags() and not acquisition_in_interval(source.tags()[key], metadata["scene_id"]):
                    raise ValueError("source acquisition time disagrees with product name")
        labels = read_labels(inputs[2], scene, vv, metadata)
        if vv.crs == rasterio.crs.CRS.from_epsg(4326):
            affine, width, height = vv.transform, vv.width, vv.height
        else:
            affine, width, height = calculate_default_transform(vv.crs, 4326, vv.width, vv.height, *vv.bounds)
        warp = dict(crs="EPSG:4326", transform=affine, width=width, height=height,
                    dtype="float32", nodata=float("nan"), resampling=Resampling.nearest)
        bands = [stack.enter_context(WarpedVRT(src, **warp)) for src in (vv, vh)]
        bathy_path = source_dir / "bathymetry.tif"
        polygons = None
        if bathy_path.exists():
            bathy = stack.enter_context(rasterio.open(bathy_path))
            if not bathy.crs or bathy.count != 1:
                raise ValueError("bathymetry.tif must be a single georeferenced band (metres, negative sea)")
            bathy = stack.enter_context(WarpedVRT(bathy, **warp))
            inputs.append(bathy_path)
            mask_rule = "valid bathymetry < 0 m AND finite positive VV/VH power"
        else:
            from maris.landmask import buffered_land
            west, south, east, north = rasterio.transform.array_bounds(height, width, affine)
            aw, ass, ae, an = config["aoi"]["bbox"]
            if not (aw <= west < east <= ae and ass <= south < north <= an):
                raise ValueError("scene outside AOI requires bathymetry.tif; land.gpkg cannot be used")
            land = data / "context" / "land.gpkg"
            if not land.is_file():
                raise FileNotFoundError("scene requires bathymetry.tif or an existing AOI context/land.gpkg")
            polygons, _ = buffered_land(land, (west, south, east, north), config["preprocess"]["coast_buffer_m"])
            inputs.append(land)
            mask_rule = "AOI land.gpkg with configured coast buffer AND finite positive VV/VH power"
        distance_path = source_dir / "distance_from_shore.tif"
        distance, distance_unit = None, None
        if distance_path.exists():
            distance_source = stack.enter_context(rasterio.open(distance_path))
            if distance_source.count != 1 or not distance_source.crs:
                raise ValueError("distance_from_shore.tif must be a single georeferenced band")
            distance_unit = settings["shore_distance_unit"] or distance_source.units[0]
            if distance_unit in ("m", "km"):
                distance = stack.enter_context(WarpedVRT(distance_source, **warp))
            else:
                distance_unit = None
            inputs.append(distance_path)
        run.parent.mkdir(parents=True, exist_ok=True)
        label_path.parent.mkdir(parents=True, exist_ok=True)
        # Staging stays on the destination filesystem; never replace existing outputs.
        with tempfile.TemporaryDirectory(prefix=".benchmark-ingest-", dir=run.parent) as temporary:
            stage = Path(temporary)
            output = stage / "run"
            output.mkdir()
            profile = dict(driver="GTiff", width=width, height=height, transform=affine,
                           crs="EPSG:4326", compress="deflate", tiled=True, BIGTIFF="IF_SAFER")
            writers = {}
            for name, count, dtype, nodata in (("sigma0.tif", 2, "float32", float("nan")),
                    ("prep.tif", 3, "uint8", None), ("mask.tif", 1, "uint8", 0),
                    ("shore_distance_km.tif", 1, "float32", float("nan"))):
                writer = stack.enter_context(rasterio.open(output / name, "w", **profile,
                                                          count=count, dtype=dtype, nodata=nodata))
                writer.update_tags(**metadata, product_name=metadata["scene_id"],
                                   benchmark_scene_id=f"xv3_{scene}")
                writers[name] = writer
            writers["sigma0.tif"].descriptions = ("VV", "VH")
            writers["shore_distance_km.tif"].set_band_unit(1, "km")
            valid_count = sea_count = 0
            for window in windows(width, height, settings["window_size_px"]):
                db = np.stack([src.read(1, window=window) for src in bands])
                with np.errstate(over="ignore", invalid="ignore", under="ignore"):
                    power = np.power(10., db.astype("float64") / 10).astype("float32")
                valid = np.all(np.isfinite(power) & (power > 0), axis=0)
                power[:, ~valid] = np.nan
                rgb, _ = sigma0_to_rgb(power, config["preprocess"])
                if polygons is None:
                    depth = bathy.read(1, window=window)
                    sea = valid & np.isfinite(depth) & (depth < 0)
                else:
                    from maris.landmask import sea_mask
                    sea = sea_mask(polygons, valid.shape, rasterio.windows.transform(window, affine), valid)
                shore = (distance.read(1, window=window) / (1000 if distance_unit == "m" else 1)
                         if distance is not None else np.full(valid.shape, np.nan, dtype="float32"))
                shore[(shore < 0) | ~np.isfinite(shore) | ~valid] = np.nan
                writers["sigma0.tif"].write(power, window=window)
                writers["prep.tif"].write(rgb, window=window)
                writers["mask.tif"].write(sea.astype("uint8"), 1, window=window)
                writers["shore_distance_km.tif"].write(shore.astype("float32"), 1, window=window)
                valid_count += int(valid.sum())
                sea_count += int(sea.sum())
            # Close raster files before publication.
            for writer in writers.values():
                writer.close()
            summary = dict(metadata, step="benchmark_ingest", benchmark_scene_id=f"xv3_{scene}",
                           source_scene_id=scene, source_split="xView3 validation", input_files=list(map(str, inputs)),
                           labels_file=str(label_path), test_set_file=str(inputs[2]),
                           output_files=[*writers, "benchmark_ingest.summary.json", str(label_path)],
                           label_count=len(labels["features"]), ship_count=sum(
                               f["properties"]["class"] == "ship" for f in labels["features"]),
                           valid_pixels=valid_count, sea_pixels=sea_count, width=width, height=height,
                           mask_rule=mask_rule, thresholds=settings, shore_distance_unit=distance_unit,
                           shore_rule="CSV distance for TP/FN; georeferenced distance raster for FP; missing/undeclared units -> unknown",
                           conversion="10 ** (dB / 10); nearest-neighbour lazy warp to WGS84; windowed reads only",
                           runtime_seconds=time.perf_counter() - started)
            write_json(output / "benchmark_ingest.summary.json", summary)
            write_json(stage / "labels.geojson", labels)
            # mkdir reserves the run; rollback only files published by this writer.
            run.mkdir()
            published = []
            try:
                for name in writers:
                    source = output / name
                    destination = run / source.name
                    os.link(source, destination)
                    published.append(destination)
                os.link(stage / "labels.geojson", label_path)
                published.append(label_path)
                os.link(output / "benchmark_ingest.summary.json", run / "benchmark_ingest.summary.json")
                published.append(run / "benchmark_ingest.summary.json")
            except OSError:
                for destination in reversed(published):
                    destination.unlink()
                run.rmdir()
                raise
    return summary


def shore_class(distance, edges):
    if distance is None:
        return "unknown"
    return "near" if distance < edges[0] else "coastal" if distance <= edges[1] else "offshore"


class ShorelineUnpickler(pickle.Unpickler):
    """xView3 stores ragged numeric contours in an object-array .npy file."""

    def find_class(self, module, name):
        if (module, name) not in {
            ("numpy.core.multiarray", "_reconstruct"),
            ("numpy._core.multiarray", "_reconstruct"),
            ("numpy", "ndarray"), ("numpy", "dtype"),
        }:
            raise ValueError("unsupported shoreline pickle global")
        return super().find_class(module, name)


def shoreline_points(stream):
    version = np.lib.format.read_magic(stream)
    if version != (1, 0):
        raise ValueError("unsupported shoreline npy version")
    _, _, dtype = np.lib.format.read_array_header_1_0(stream)
    if dtype.hasobject:
        contours = ShorelineUnpickler(stream).load()
        points = np.concatenate(list(contours))
    else:
        stream.seek(0)
        points = np.load(stream, allow_pickle=False)
    points = np.asarray(points, dtype="float64")
    if points.ndim != 2 or points.shape[1] != 2 or not len(points) or not np.isfinite(points).all():
        raise ValueError("shoreline must contain finite native row/column pairs")
    return points


class ShoreSampler:
    """Prefer the distance raster; use the same native shoreline points as xView3 CSV."""

    def __init__(self, stack, run, ingest_summary, config):
        self.shore = stack.enter_context(rasterio.open(run / "shore_distance_km.tif"))
        self.to_shore = Transformer.from_crs(4326, self.shore.crs, always_xy=True)
        self.input_files = [str(run / "shore_distance_km.tif")]
        self.stack, self.summary, self.config = stack, ingest_summary, config
        self.tree = self.native = None
        self.fallback_reason = None

    def load_fallback(self):
        from scipy.spatial import cKDTree
        root = Path(self.summary["test_set_file"]).parent
        scene = self.summary["source_scene_id"]
        member = f"validation/{scene}_shoreline.npy"
        path = root / member
        archive = root / "shoreline-validation.tar.gz"
        if path.is_file():
            with path.open("rb") as stream:
                points = shoreline_points(stream)
            self.input_files.append(str(path))
        elif archive.is_file():
            with tarfile.open(archive) as source:
                try:
                    stream = source.extractfile(member)
                except KeyError:
                    self.fallback_reason = "scene missing from local shoreline archive"
                    return
                points = shoreline_points(io.BytesIO(stream.read()))
            self.input_files.append(f"{archive}::{member}")
        else:
            self.fallback_reason = "no local xView3 shoreline file or archive"
            return
        native_path = root / scene / "VV_dB.tif"
        if not native_path.is_file():
            self.fallback_reason = "native VV georeference unavailable for shoreline coordinates"
            return
        self.native = self.stack.enter_context(rasterio.open(native_path))
        self.to_native = Transformer.from_crs(4326, self.native.crs, always_xy=True)
        self.input_files.append(str(native_path))
        self.tree = cKDTree(points)

    def __call__(self, position):
        row, col = self.shore.index(*self.to_shore.transform(*position))
        reason = "position outside distance raster"
        if 0 <= row < self.shore.height and 0 <= col < self.shore.width:
            # A list of bands avoids rasterio's deprecated ndarray.shape assignment
            # when squeezing a scalar band on NumPy 2.5.
            distance = self.shore.read([1], window=rasterio.windows.Window(col, row, 1, 1)).item()
            if math.isfinite(distance) and distance >= 0 and distance != self.shore.nodata:
                return distance, None
            reason = "distance raster nodata or invalid value"
        if self.tree is None and self.fallback_reason is None:
            self.load_fallback()
        if self.tree is None:
            return None, f"{reason}; {self.fallback_reason}"
        col, row = ~self.native.transform @ self.to_native.transform(*position)
        if not (0 <= row < self.native.height and 0 <= col < self.native.width):
            return None, f"{reason}; position outside native shoreline grid"
        # Contours and CSV detections use zero-based pixel centres, row then column.
        distance = self.tree.query((row - .5, col - .5))[0]
        return float(distance * self.config["benchmark"]["shoreline_pixel_spacing_m"] / 1000), None


def score_collections(detections, labels, settings, edges, sample_shore):
    """One global assignment, then group outcomes; never match within strata."""
    _, indices, _ = accuracy.select_labels(labels, "test")
    report = accuracy.score_features(detections["features"], labels["features"], settings,
                                    label_indices=indices, labelled_areas=labels["labelled_areas"])
    counts = {name: dict(tp=0, fp=0, fn=0) for name in SHORE_CLASSES}
    for record in report["assignments"]:
        i, j = record["detection_index"], record["label_index"]
        feature = labels["features"][j] if j is not None else detections["features"][i]
        distance = (number(feature["properties"].get("distance_from_shore_km"),
                           "distance_from_shore_km", True) if j is not None else None)
        reason = None
        if distance is None:
            sampled = sample_shore(accuracy.centre(feature))
            distance, reason = sampled if isinstance(sampled, tuple) else (sampled, None)
        category = shore_class(distance, edges)
        counts[category][record["outcome"]] += 1
        record.update(shore_class=category, distance_from_shore_km=distance,
                      shore_unknown_reason=(reason or "shore sampler returned no distance") if distance is None else None,
                      detection_id=detections["features"][i].get("id", f"detection-{i}") if i is not None else None,
                      label_id=labels["features"][j].get("id", f"label-{j}") if j is not None else None)
    report["by_shore"] = {name: accuracy.metrics(**count) for name, count in counts.items()}
    report["shore_unknowns"] = [record for record in report["assignments"] if record["shore_class"] == "unknown"]
    return report


def benchmark_inputs(scene, data):
    safe_id(scene, prefixed=True)
    run = Path(data).resolve() / "runs" / scene
    summary = json.loads((run / "benchmark_ingest.summary.json").read_text())
    metadata = scene_metadata(summary["scene_id"])
    accuracy.validate_provenance(summary, metadata, "ingest summary")
    if summary["benchmark_scene_id"] != scene:
        raise ValueError("ingest summary benchmark_scene_id disagrees")
    return run, summary, metadata


def method_workspace(scene, data, method):
    """Give an unchanged official-product CLI its own input/output directory."""
    if method not in METHODS:
        raise ValueError("invalid benchmark method")
    run, summary, metadata = benchmark_inputs(scene, data)
    root = run / "methods" / method
    target = root / "runs" / metadata["scene_id"]
    root.mkdir(parents=True, exist_ok=True)
    target.mkdir(parents=True, exist_ok=True)
    for name in ("sigma0.tif", "prep.tif", "mask.tif"):
        source = run / name
        if not source.is_file():
            raise FileNotFoundError(source)
        destination = target / name
        if destination.exists() or destination.is_symlink():
            if not destination.is_symlink() or destination.resolve() != source.resolve():
                raise FileExistsError(f"unrelated benchmark input: {destination}")
        else:
            destination.symlink_to(source)
    models = root / "models"
    source_models = Path(data).resolve() / "models"
    if models.exists() or models.is_symlink():
        if not models.is_symlink() or models.resolve() != source_models:
            raise FileExistsError(f"unrelated benchmark models: {models}")
    else:
        models.symlink_to(source_models, target_is_directory=True)
    return root, target, metadata


def detector_command(product, workspace, method, config_path, ensemble="r34", a5000=False):
    import sys
    if a5000 and method != "cfar":
        return ["env", f"PYTHON={sys.executable}", str(ROOT / "scripts" / "a5000.sh"), product,
                "--data", str(workspace), "--method", method, "--ensemble", ensemble,
                "--config", str(Path(config_path).resolve())]
    return ["env", f"MARIS_DATA={workspace}", sys.executable, "-m", "maris.detect",
            "--scene", product, "--method", method, "--ensemble", ensemble,
            "--config", str(Path(config_path).resolve())]


def score_method(scene, data, method, config_path=ROOT / "config.yaml"):
    started = time.perf_counter()
    config = settings_from(config_path)
    run, ingest_summary, metadata = benchmark_inputs(scene, data)
    target = run / "methods" / method / "runs" / metadata["scene_id"]
    detection_path = target / "detect.geojson"
    summary_path = target / "detect.summary.json"
    detection_summary = json.loads(summary_path.read_text())
    accuracy.validate_provenance(detection_summary, metadata, "detect summary")
    declared = detection_summary.get("method", "")
    if not (declared == method if method == "cfar" else declared.startswith(method + ":")):
        raise ValueError("detect summary method disagrees with benchmark method")
    labels_path = Path(ingest_summary["labels_file"])
    detections, labels = accuracy.read_collection(detection_path), accuracy.read_collection(labels_path)
    for name, collection in (("detections", detections), ("labels", labels)):
        accuracy.validate_provenance(collection, metadata, name)
        for feature in collection["features"]:
            accuracy.validate_provenance(feature["properties"], metadata, name, required=False)
            if name == "detections":
                if feature["geometry"].get("type") != "Point":
                    raise ValueError("detector positions must be Points")
                if feature["properties"].get("method", declared) != declared:
                    raise ValueError("detection feature method disagrees with summary")
    if detections.get("method", declared) != declared:
        raise ValueError("detections collection method disagrees with summary")
    if detection_summary["count"] != len(detections["features"]):
        raise ValueError("detect summary count disagrees with detections")
    accuracy_settings = accuracy.load_settings(config_path)
    shore_path = run / "shore_distance_km.tif"
    with ExitStack() as stack:
        sample = ShoreSampler(stack, run, ingest_summary, config)
        report = score_collections(detections, labels, accuracy_settings,
                                   config["benchmark"]["shore_edges_km"], sample)
    report.update(metadata, step="benchmark_accuracy", benchmark_scene_id=scene, method=method,
                  detector_method=declared, ensemble=detection_summary.get("ensemble"), split="test",
                  source_split="xView3 validation", labels_file=str(labels_path),
                  test_set_file=ingest_summary["test_set_file"],
                  input_files=[str(detection_path), str(summary_path), str(labels_path), *sample.input_files],
                  thresholds=dict(accuracy=accuracy_settings, benchmark=config["benchmark"]),
                  detector_thresholds=detection_summary["thresholds"],
                  weights=detection_summary.get("weights", []),
                  checkpoint_provenance=checkpoint_provenance(detection_summary, data, config, config_path),
                  detections_file_count=len(detections["features"]), labels_file_count=len(labels["features"]),
                  pairing_rule=f"maris.accuracy: global one-to-one maximum matching within {accuracy_settings['max_distance_m']:g} m, then minimum distance; platform/unsure matches excluded",
                  length_rule="Label length preferred; fallback to detection length; unmatched detections use detection length; missing length -> unknown",
                  shore_rule="CSV distance for TP/FN; distance raster for FP/fallback, then local xView3 native shoreline nearest-point distance; every unknown has a reason",
                  runtime_seconds=time.perf_counter() - started)
    return report


def checkpoint_provenance(summary, data, config, config_path):
    """Cite local origin evidence; checkpoint names do not prove training splits."""
    assets = {item["name"]: item for item in config["xview3_trial"]["ensemble_weights"]}
    result = []
    for weight in summary.get("weights", []):
        asset = assets.get(weight["name"], {})
        source = asset.get("url") if asset.get("sha256") == weight["sha256"] else None
        result.append(dict(name=weight["name"], sha256=weight["sha256"],
                           local_file=str(Path(data).resolve() / "models/xview3_trial" / weight["name"]),
                           source_url=source, source_status="pinned release asset" if source else "not verified",
                           evidence_files=[str(Path(config_path).resolve()), str(ROOT / "docs/data-sources.md"),
                                           str(ROOT / "tasks/031-xview3-trial.md"),
                                           str(ROOT / "third_party/xview3_selim/README.md")],
                           training_used_xview3_validation="not verified",
                           training_split_reason="Local manifest and documentation identify origin, hashes and architecture, but do not establish training split; val_only in a filename is not verification."))
    return result


def run_detectors(scene, data, methods=METHODS, config_path=ROOT / "config.yaml", *,
                  ensemble="r34", a5000=False, commands_only=False, force=False):
    import shlex
    import subprocess
    if (not methods or len(set(methods)) != len(methods) or any(m not in METHODS for m in methods)
            or ensemble not in ("r34", "full")):
        raise ValueError("methods must be unique cfar,xview3,hybrid; ensemble must be r34 or full")
    config = settings_from(config_path)
    reports, commands = [], []
    for method in methods:
        workspace, target, metadata = method_workspace(scene, data, method)
        command = detector_command(metadata["scene_id"], workspace, method, config_path, ensemble, a5000)
        commands.append(shlex.join(command))
        if commands_only:
            continue
        detection, summary = target / "detect.geojson", target / "detect.summary.json"
        manifest = target / "benchmark.detector-cache.json"
        if not force and not detection.exists() and not summary.exists() and any(
                (target / name).exists() for name in ("detect.png", "chips", manifest.name)):
            raise FileExistsError(f"partial detector outputs in {target}; inspect before retrying")
        signature = detector_signature(target, data, method, config, ensemble, a5000)
        reused = detection.is_file() and summary.is_file() and not force
        if reused:
            saved = json.loads(summary.read_text())
            if method != "cfar" and saved.get("ensemble") != ensemble:
                raise ValueError("existing detector ensemble disagrees with requested ensemble; use --force")
            if manifest.is_file():
                if json.loads(manifest.read_text()) != dict(inputs=signature, outputs=output_signature(target)):
                    raise ValueError("cached detector inputs/config/outputs changed; use --force")
            else:
                validate_legacy_cache(target, saved, signature, method)
        elif force or (not detection.exists() and not summary.exists()):
            # Keep previous inference artifacts reviewable, including on failure.
            names = ("detect.geojson", "detect.summary.json", "detect.png", "chips", manifest.name,
                     f"accuracy_{method}.json", "accuracy.summary.json")
            previous = [name for name in names if (target / name).exists()]
            archive = None
            if previous:
                archive = target.parent / f"{target.name}.previous-{time.time_ns()}"
                archive.mkdir()
                for name in previous:
                    (target / name).rename(archive / name)
            try:
                result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
                if result.returncode:
                    raise RuntimeError(f"{method} detector failed (exit {result.returncode}): {result.stderr[-4000:]}")
            except (OSError, RuntimeError):
                if archive is not None:
                    for name in names:
                        path = target / name
                        if path.is_dir():
                            shutil.rmtree(path)
                        elif path.exists():
                            path.unlink()
                    for name in previous:
                        (archive / name).rename(target / name)
                    archive.rmdir()
                    if manifest.is_file():
                        restored = json.loads(manifest.read_text())
                        restored["outputs"] = output_signature(target)
                        write_json(manifest, restored)
                raise
        elif not detection.is_file() or not summary.is_file():
            raise FileExistsError(f"partial detector outputs in {target}; inspect before retrying")
        report = score_method(scene, data, method, config_path)
        if not reused:
            write_json(manifest, dict(inputs=signature, outputs=output_signature(target)))
        report["inference_reused"] = reused
        report["cache_validation"] = "manifest" if manifest.is_file() else "legacy thresholds, provenance, input timestamps and checkpoint hashes"
        reports.append(report)
    return dict(scene=scene, reports=reports, commands=commands)


def file_signature(path):
    path = Path(path).resolve()
    stat = path.stat()
    return dict(path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns, ctime_ns=stat.st_ctime_ns)


def output_signature(target):
    return {name: file_signature(target / name) for name in ("detect.geojson", "detect.summary.json")}


def detector_signature(target, data, method, config, ensemble, a5000):
    settings = dict(config["detect"] if method == "cfar" else config["xview3_trial"])
    if a5000 and method != "cfar":
        settings.update(tile_size_px=settings["a5000_tile_size_px"],
                        tile_overlap_px=settings["a5000_tile_overlap_px"],
                        gpu_memory_limit_mb=settings["a5000_gpu_memory_limit_mb"])
    weights = []
    if method != "cfar":
        from maris.xview3_trial import ensemble_settings
        for asset in ensemble_settings(settings, ensemble):
            path = Path(data) / "models/xview3_trial" / asset["name"]
            weights.append(dict(name=asset["name"], sha256=asset["sha256"], file=file_signature(path)))
    return dict(method=method, ensemble=ensemble if method != "cfar" else None,
                inputs={name: file_signature(target / name) for name in ("sigma0.tif", "prep.tif", "mask.tif")},
                thresholds=settings, render_thresholds=dict(detect=config["detect"], preprocess=config["preprocess"]),
                weights=weights)


def validate_legacy_cache(target, saved, signature, method):
    """Adopt pre-manifest results only when their recorded evidence agrees."""
    if saved["thresholds"] != signature["thresholds"]:
        raise ValueError("cached detector config changed; use --force")
    if method != "cfar" and saved.get("render_thresholds") != signature["render_thresholds"]:
        raise ValueError("cached detector render config changed; use --force")
    if method == "hybrid" and saved.get("cfar_thresholds") != signature["render_thresholds"]["detect"]:
        raise ValueError("cached hybrid CFAR config changed; use --force")
    finished = (target / "detect.summary.json").stat().st_mtime_ns
    if any(item["mtime_ns"] > finished for item in signature["inputs"].values()):
        raise ValueError("cached detector inputs changed after inference; use --force")
    receipts = {item["name"]: item["sha256"] for item in saved.get("weights", [])}
    for weight in signature["weights"]:
        with Path(weight["file"]["path"]).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if receipts.get(weight["name"]) != weight["sha256"] or digest != weight["sha256"]:
            raise ValueError("cached detector checkpoint disagrees with current weights/config; use --force")


def aggregate_reports(reports):
    if not reports:
        raise ValueError("no benchmark results")
    if any(report["thresholds"] != reports[0]["thresholds"] for report in reports):
        raise ValueError("cannot combine different benchmark/accuracy thresholds")
    combined = {}
    for method in METHODS:
        selected = [report for report in reports if report["method"] == method]
        if not selected:
            continue
        def summed(items):
            return accuracy.metrics(**{key: sum(item[key] for item in items) for key in ("tp", "fp", "fn")})
        combined[method] = dict(
            overall=summed([r["overall"] for r in selected]),
            by_size={name: summed([r["by_size"][name] for r in selected]) for name in accuracy.SIZE_CLASSES},
            by_shore={name: summed([r["by_shore"][name] for r in selected]) for name in SHORE_CLASSES},
            detection_count=sum(r["detection_count"] for r in selected),
            label_count=sum(r["label_count"] for r in selected),
            excluded_detection_count=sum(r["excluded_detection_count"] for r in selected),
            scene_count=len(selected))
    return combined


def markdown_report(reports, combined):
    settings = reports[0]["thresholds"]
    small, large = (settings["accuracy"][key] for key in ("small_length_m", "large_length_m"))
    near, far = settings["benchmark"]["shore_edges_km"]
    names = dict(small=f"<{small:g} m", medium=f"{small:g}–{large:g} m", large=f">{large:g} m",
                 unknown="Unknown length")
    shores = dict(near=f"<{near:g} km", coastal=f"{near:g}–{far:g} km", offshore=f">{far:g} km",
                  unknown="Unknown distance")
    scenes = {r["benchmark_scene_id"]: r for r in reports}
    lines = ["# xView3 validation benchmark", "",
             f"Scenes used: {len(scenes)}. Counts are summed across these scenes before computing metrics.",
             "Source split: xView3 validation; converted labels carry split=test. No training-history independence is asserted.",
             "", "| Scene | Source Sentinel-1 product | Acquisition time | Test set CSV | Converted labels |",
             "|---|---|---|---|---|"]
    for scene, report in sorted(scenes.items()):
        lines.append(f"| {scene} | {report['scene_id']} | {report['acquisition_time']} | "
                     f"{report['test_set_file']} | {report['labels_file']} |")
    lines += ["", "| Method | Group | TP | FP | FN | Precision | Recall | F1 | Model training |",
              "|---|---|---:|---:|---:|---:|---:|---:|---|"]
    count_lines = []
    for method, result in combined.items():
        rows = [("Overall", result["overall"])]
        rows += [("Length " + names[name], result["by_size"][name]) for name in accuracy.SIZE_CLASSES]
        rows += [("Shore " + shores[name], result["by_shore"][name]) for name in SHORE_CLASSES]
        for group, counts in rows:
            values = [str(counts[key]) for key in ("tp", "fp", "fn")]
            values += ["—" if counts[key] is None else f"{counts[key]:.3f}" for key in ("precision", "recall", "f1")]
            training = "xView3 data*" if method != "cfar" else "No learned model"
            lines.append("| " + " | ".join([method, group, *values, training]) + " |")
        count_lines += [f"{method}: {result['detection_count']} scored detections; {result['label_count']} ship labels; "
                        f"{result['excluded_detection_count']} excluded detections; {result['scene_count']} scenes.", ""]
    lines += ["", *count_lines,
              "*xView3 models were trained on xView3 data. This evaluation is not independent of the model family. "
              "Whether these checkpoints trained on the xView3 validation split: **not verified**. "
              "Local sources identify origin, hashes and architecture but do not establish training split; "
              "`val_only` in a filename is not verification.", ""]
    checkpoints = {(item["name"], item["sha256"]): item
                   for report in reports for item in report.get("checkpoint_provenance", [])}
    for item in checkpoints.values():
        origin = f"[pinned release asset]({item['source_url']})" if item["source_url"] else "origin not verified"
        evidence = ", ".join(f"[{Path(path).name}]({path})" for path in item["evidence_files"])
        lines += [f"Checkpoint `{item['name']}`, SHA-256 `{item['sha256']}`, cached at `{item['local_file']}`: "
                  f"{origin}. Local evidence: {evidence}. Validation-split training: **not verified**.", ""]
    lines += [
              reports[0]["pairing_rule"] + ".", "", reports[0]["length_rule"] + ".", "",
              reports[0]["shore_rule"] + ". Unknown-distance false positives are excluded from the known-distance "
              "rows, so shore-bin precision is incomplete when false positives have unknown distance.", "",
              "All CSV ship labels inside the scene footprint are evaluated, including ships excluded by the sea mask.",
              "Undefined metrics have no denominator and are shown as — (JSON null).", ""]
    return "\n".join(lines)


def publish_text(artifacts):
    """Exclusive publication; rollback only files created by this invocation."""
    for path in artifacts:
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"refusing to overwrite {path}")
    published = []
    try:
        for path, content in artifacts.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".benchmark-publish-", dir=path.parent) as temporary:
                stage = Path(temporary) / "artifact"
                stage.write_text(content)
                os.link(stage, path)
                published.append(path)
    except OSError:
        for path in reversed(published):
            path.unlink()
        raise


def run_benchmark(scenes, data, methods=METHODS, config_path=ROOT / "config.yaml", *,
                  ensemble="r34", a5000=False, commands_only=False, force=False,
                  out=ROOT / "dist/benchmark/xview3.md"):
    started = time.perf_counter()
    if not scenes or len(set(scenes)) != len(scenes):
        raise ValueError("need distinct ingested scenes")
    out = Path(out).resolve()
    results_root = out.parent / (out.stem + ".scenes")
    report_paths = [out, out.with_suffix(".summary.json")]
    for scene in scenes:
        run, _, metadata = benchmark_inputs(scene, data)
        report_paths.append(results_root / scene / "benchmark.summary.json")
        for method in methods:
            target = results_root / scene / method
            report_paths.extend([target / f"accuracy_{method}.json", target / "accuracy.summary.json"])
    if not commands_only:
        for path in report_paths:
            if path.exists() or path.is_symlink():
                raise FileExistsError(f"refusing to overwrite {path}")
    reports, commands = [], []
    for scene in scenes:
        result = run_detectors(scene, data, methods, config_path, ensemble=ensemble,
                               a5000=a5000, commands_only=commands_only, force=force)
        reports.extend(result["reports"])
        commands.extend(result["commands"])
    if commands_only:
        return dict(scenes=scenes, commands=commands)
    combined = aggregate_reports(reports)
    summary = dict(step="benchmark", scenes=scenes, scene_count=len(scenes), methods=combined,
                   thresholds=reports[0]["thresholds"],
                   input_files=sorted({path for report in reports for path in report["input_files"]}),
                   test_set_files=sorted({report["test_set_file"] for report in reports}),
                   labels_files=sorted({report["labels_file"] for report in reports}),
                   inference_reused_count=sum(report["inference_reused"] for report in reports),
                   shore_unknowns=[dict(benchmark_scene_id=r["benchmark_scene_id"], method=r["method"], **item)
                                   for r in reports for item in r["shore_unknowns"]],
                   checkpoint_provenance=list({(item["name"], item["sha256"]): item
                                               for r in reports for item in r["checkpoint_provenance"]}.values()),
                   provenance=[{key: report[key] for key in ("benchmark_scene_id", "scene_id", "acquisition_time",
                               "method", "detector_method", "ensemble", "weights", "inference_reused", "cache_validation")} for report in reports],
                   output_files=list(map(str, report_paths)), runtime_seconds=time.perf_counter() - started)
    def encoded(value):
        return json.dumps(value, indent=2, allow_nan=False) + "\n"
    artifacts = {}
    for report in reports:
        run, _, metadata = benchmark_inputs(report["benchmark_scene_id"], data)
        target = results_root / report["benchmark_scene_id"] / report["method"]
        artifacts[target / f"accuracy_{report['method']}.json"] = encoded(report)
        artifacts[target / "accuracy.summary.json"] = encoded({k: v for k, v in report.items() if k != "assignments"})
        legacy = run / "methods" / report["method"] / "runs" / metadata["scene_id"]
        for name in (f"accuracy_{report['method']}.json", "accuracy.summary.json"):
            if not (legacy / name).exists():
                artifacts[legacy / name] = artifacts[target / name]
    for scene in scenes:
        run, _, metadata = benchmark_inputs(scene, data)
        selected = [r for r in reports if r["benchmark_scene_id"] == scene]
        scene_summary = encoded(dict(metadata, step="benchmark", benchmark_scene_id=scene,
            methods=aggregate_reports(selected), thresholds=selected[0]["thresholds"],
            input_files=sorted({p for r in selected for p in r["input_files"]}),
            test_set_file=selected[0]["test_set_file"], labels_file=selected[0]["labels_file"],
            shore_unknowns=[dict(method=r["method"], **item) for r in selected for item in r["shore_unknowns"]],
            output_files=[str(out), str(out.with_suffix(".summary.json"))],
            runtime_seconds=time.perf_counter() - started))
        artifacts[results_root / scene / "benchmark.summary.json"] = scene_summary
        if not (run / "benchmark.summary.json").exists():
            artifacts[run / "benchmark.summary.json"] = scene_summary
    artifacts[out] = markdown_report(reports, combined)
    summary["output_files"] = list(map(str, [*artifacts, out.with_suffix(".summary.json")]))
    artifacts[out.with_suffix(".summary.json")] = encoded(summary)
    publish_text(artifacts)
    return summary


def exception_message(error):
    """Keep GDAL's nested causes visible without dumping Python stack frames."""
    lines, seen = [], set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        lines.append(f"{type(error).__name__}: {error}")
        cause = error.__cause__
        context = None if error.__suppress_context__ else error.__context__
        error = cause if cause is not None else context
    return "\n  underlying: ".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    ingest_parser = subparsers.add_parser("ingest", help="convert downloaded validation scenes")
    ingest_parser.add_argument("--xview3", type=Path, required=True)
    ingest_selection = ingest_parser.add_mutually_exclusive_group(required=True)
    ingest_selection.add_argument("--scene")
    ingest_selection.add_argument("--all", action="store_true")
    ingest_parser.add_argument("--product-name", help="original official Sentinel-1 product, if absent from metadata")
    run_parser = subparsers.add_parser("run", help="run detectors and publish validation scores")
    run_selection = run_parser.add_mutually_exclusive_group(required=True)
    run_selection.add_argument("--scene", action="append", help="repeat to combine scenes")
    run_selection.add_argument("--all", action="store_true", help="all completed xv3 ingests")
    run_parser.add_argument("--methods", default=",".join(METHODS))
    run_parser.add_argument("--ensemble", choices=("r34", "full"), default="r34")
    run_parser.add_argument("--a5000", action="store_true", help="use existing A5000 runner for xview3/hybrid")
    run_parser.add_argument("--commands-only", action="store_true", help="prepare input links and print commands without inference")
    run_parser.add_argument("--force", action="store_true", help="archive saved detector outputs and rerun inference")
    run_parser.add_argument("--out", type=Path, default=ROOT / "dist/benchmark/xview3.md")
    for child in (ingest_parser, run_parser):
        child.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        data = Path(os.environ["MARIS_DATA"]).resolve()
        if args.command == "ingest":
            if args.all and args.product_name:
                raise ValueError("--product-name is only valid for a single --scene")
            scenes = ([p.name for p in sorted(args.xview3.iterdir()) if p.is_dir() and (p / "VV_dB.tif").is_file()]
                      if args.all else [args.scene])
            if not scenes:
                raise ValueError("no downloaded xView3 scenes found")
            if args.all:
                result = []
                for scene in scenes:
                    scene_id = f"xv3_{scene}"
                    print(f"benchmark: {scene_id}: starting", file=sys.stderr, flush=True)
                    try:
                        summary = ingest(args.xview3, scene, data, args.config)
                    except CLI_ERRORS as error:
                        message = exception_message(error)
                        result.append(dict(benchmark_scene_id=scene_id, status="failed", error=message))
                        print(f"benchmark: {scene_id}: failed: {message}", file=sys.stderr, flush=True)
                    else:
                        result.append(dict(summary, status="ok"))
                        print(f"benchmark: {scene_id}: ok", file=sys.stderr, flush=True)
            else:
                result = ingest(args.xview3, args.scene, data, args.config, args.product_name)
        else:
            scenes = ([p.parent.name for p in sorted((data / "runs").glob("xv3_*/benchmark_ingest.summary.json"))]
                      if args.all else args.scene)
            result = run_benchmark(scenes, data, [m.strip() for m in args.methods.split(",")], args.config,
                                   ensemble=args.ensemble, a5000=args.a5000, commands_only=args.commands_only,
                                   out=args.out, force=args.force)
        print(json.dumps(result, allow_nan=False), flush=True)
        if args.command == "ingest" and args.all and any(row["status"] == "failed" for row in result):
            parser.exit(1)
    except CLI_ERRORS as error:
        parser.exit(1, f"benchmark: {exception_message(error)}\n")


if __name__ == "__main__":
    main()
