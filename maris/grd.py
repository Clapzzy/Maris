"""Download Sentinel-1 GRD components and calibrate DN to linear sigma0."""

from __future__ import annotations

import json
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path, PurePosixPath
import re
import resource
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform, reproject
from rasterio.windows import Window
import yaml


from maris.scene_id import canonical, data_root, run_dir as scene_run_dir


ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://eodata.dataspace.copernicus.eu"
BUCKET = "eodata"
NONPOSITIVE_REASON = "NaN: DN^2 <= annotated noise power"
PRODUCT = re.compile(r"S1[ABCD]_IW_GRDH_1SDV_\d{8}T\d{6}_\d{8}T\d{6}_\d{6}_[0-9A-F]{6}_[0-9A-F]{4}\.SAFE")


def load_scene(catalogue, name):
    name = canonical(name)
    if not PRODUCT.fullmatch(name + ".SAFE"):
        raise ValueError("--scene must be an official dual-polarisation IW GRDH product name")
    scenes = json.loads(Path(catalogue).read_text())
    matches = [scene for scene in scenes if canonical(scene["product_name"]) == name]
    if len(matches) != 1:
        raise ValueError("scene must occur exactly once in scenes.json")
    scene = dict(matches[0], product_name=name)
    prefix = scene.get("s3_path") or ""
    prefix = prefix.removeprefix("s3://eodata/").removeprefix("/eodata/").rstrip("/")
    date = name.split("_")[4][:8]
    expected = f"Sentinel-1/SAR/IW_GRDH_1S/{date[:4]}/{date[4:6]}/{date[6:]}/{name}.SAFE"
    if prefix != expected:
        raise ValueError("catalogue S3Path does not match the product name/date")
    if not scene.get("start_time"):
        raise ValueError("scene acquisition time is missing")
    acquired = datetime.fromisoformat(scene["start_time"])
    if acquired.tzinfo is None or acquired.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S") != name.split("_")[4]:
        raise ValueError("scene acquisition time does not match the product name")
    return scene, prefix + "/"


def s3_client(settings):
    import boto3
    from botocore.config import Config

    # Only the S3 library receives credentials; never load .env or probe metadata services.
    return boto3.client(
        "s3", endpoint_url=ENDPOINT,
        aws_access_key_id=os.environ["CDSE_S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["CDSE_S3_SECRET_KEY"],
        config=Config(connect_timeout=settings["connect_timeout_seconds"],
                      read_timeout=settings["read_timeout_seconds"],
                      retries={"max_attempts": settings["retry_attempts"]},
                      s3={"addressing_style": "path"}),
    )


def product_objects(client, prefix):
    objects = {}
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        for item in page.get("Contents", []):
            key = item["Key"]
            if not key.startswith(prefix):
                raise ValueError("S3 listing left the product prefix")
            relative = key[len(prefix):]
            path = PurePosixPath(relative)
            if path.is_absolute() or ".." in path.parts or "\\" in relative:
                raise ValueError("unsafe S3 object path")
            parts = path.parts
            selected = (
                len(parts) == 2 and parts[0] == "measurement" and path.suffix == ".tiff"
                or len(parts) == 2 and parts[0] == "annotation" and path.suffix == ".xml"
                or len(parts) == 3 and parts[:2] == ("annotation", "calibration") and path.suffix == ".xml"
            )
            if selected:
                if item["Size"] <= 0 or relative in objects:
                    raise ValueError("empty or duplicate S3 component")
                objects[relative] = {"key": key, "size": item["Size"]}
    if not objects:
        raise ValueError("no GRD components found at catalogue S3Path")
    return objects


def download_product(client, prefix, product_dir, chunk_bytes):
    """Cache immutable product paths; never replace an existing incompatible file."""
    product_dir = Path(product_dir)
    objects = product_objects(client, prefix)
    downloaded = 0
    files = {}
    for relative, item in sorted(objects.items()):
        target = product_dir / relative
        if target.resolve() != product_dir.resolve() / relative or target.is_symlink():
            raise ValueError("raw component path contains a symlink")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.stat().st_size != item["size"]:
                raise FileExistsError(f"refusing to overwrite incompatible cached component: {target}")
        else:
            fd, temporary = tempfile.mkstemp(prefix=".download-", dir=target.parent)
            temporary = Path(temporary)
            try:
                with os.fdopen(fd, "wb") as output:
                    response = client.get_object(Bucket=BUCKET, Key=item["key"])
                    body = response["Body"]
                    try:
                        while block := body.read(chunk_bytes):
                            output.write(block)
                            downloaded += len(block)
                    finally:
                        body.close()
                if temporary.stat().st_size != item["size"]:
                    raise ValueError("incomplete S3 component download")
                # Hard link provides atomic publication without overwriting concurrent work.
                os.link(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        files[relative] = target
    return files, downloaded


class Calibration:
    """Sparse LUT: interpolate A across pixels, then between adjacent lines."""

    def __init__(self, path, *, vector_list="calibrationVectorList", value_tag="sigmaNought", allow_zero=False):
        root = ET.parse(path).getroot()
        self.polarisation = root.findtext("adsHeader/polarisation")
        vectors = root.find(vector_list)
        if vectors is None or len(vectors) < 2 or int(vectors.get("count", -1)) != len(vectors):
            raise ValueError("calibration needs at least two vectors and a matching count")
        self.lines, self.pixels, self.values = [], [], []
        for vector in vectors:
            self.lines.append(float(vector.findtext("line")))
            arrays = []
            for tag in ("pixel", value_tag):
                node = vector.find(tag)
                if node is None:
                    raise ValueError(f"calibration vector lacks {tag}")
                values = np.array((node.text or "").split(), dtype=np.float64)
                if len(values) < 2 or int(node.get("count", -1)) != len(values) or not np.isfinite(values).all():
                    raise ValueError("invalid calibration vector samples/count")
                arrays.append(values)
            pixels, values = arrays
            if len(pixels) != len(values) or np.any(np.diff(pixels) <= 0) or np.any(values < 0 if allow_zero else values <= 0):
                raise ValueError("calibration pixels must increase and sigmaNought must be positive")
            self.pixels.append(pixels)
            self.values.append(values)
        self.lines = np.array(self.lines)
        if not np.isfinite(self.lines).all() or np.any(np.diff(self.lines) <= 0):
            raise ValueError("calibration lines must increase")

    def validate_extent(self, height, width):
        if self.lines[0] > 0 or self.lines[-1] < height - 1 or any(
                p[0] > 0 or p[-1] < width - 1 for p in self.pixels):
            raise ValueError("calibration LUT does not cover the measurement")

    def interpolate(self, rows, columns, *, pixel_bounds=None):
        rows, columns = np.asarray(rows), np.asarray(columns)
        if (rows.min() < self.lines[0] or rows.max() > self.lines[-1]
                or any(columns.min() < p[0] or columns.max() > p[-1] for p in self.pixels)):
            raise ValueError("LUT interpolation outside its coverage")
        low = np.searchsorted(self.lines, rows, side="right") - 1
        low = np.clip(low, 0, len(self.lines) - 2)
        result = np.empty((len(rows), len(columns)), dtype=np.float64)
        for index in np.unique(low):
            selected = low == index
            top = self._range_interpolate(index, columns, pixel_bounds)
            bottom = self._range_interpolate(index + 1, columns, pixel_bounds)
            fraction = (rows[selected] - self.lines[index]) / (self.lines[index + 1] - self.lines[index])
            result[selected] = top + fraction[:, None] * (bottom - top)
        return result


    def _range_interpolate(self, index, columns, bounds):
        pixels, values = self.pixels[index], self.values[index]
        if bounds is None:
            return np.interp(columns, pixels, values)
        selected = (pixels >= bounds[0]) & (pixels <= bounds[1])
        pixels, values = pixels[selected], values[selected]
        if len(pixels) < 2:
            raise ValueError("noise range vector needs two samples within each swath")
        result = np.interp(columns, pixels, values)
        # ESA MPC-0392 §6.3.2.2: extrapolate from this swath only at joins.
        for left, right, outside in ((0, 1, columns < pixels[0]),
                                     (-2, -1, columns > pixels[-1])):
            slope = (values[right] - values[left]) / (pixels[right] - pixels[left])
            result[outside] = values[left] + (columns[outside] - pixels[left]) * slope
        return result


class Noise(Calibration):
    """DN power noise: range LUT multiplied by the azimuth LUT in each swath.

    Older IPF products have only noiseVectorList/noiseLut (azimuth factor one).
    Bounds in modern azimuth vectors are inclusive; gaps/overlaps fail closed.
    """

    def __init__(self, path):
        root = ET.parse(path).getroot()
        modern = root.find("noiseRangeVectorList") is not None
        super().__init__(path, vector_list="noiseRangeVectorList" if modern else "noiseVectorList",
                         value_tag="noiseRangeLut" if modern else "noiseLut", allow_zero=True)
        self.azimuth = []
        self.swaths = []
        vectors = root.find("noiseAzimuthVectorList")
        if vectors is not None:
            if int(vectors.get("count", -1)) != len(vectors):
                raise ValueError("noise azimuth vector count mismatch")
            for vector in vectors:
                bounds = [int(vector.findtext(tag)) for tag in (
                    "firstAzimuthLine", "lastAzimuthLine", "firstRangeSample", "lastRangeSample")]
                first_row, last_row, first_col, last_col = bounds
                if min(bounds) < 0 or first_row > last_row or first_col > last_col:
                    raise ValueError("invalid noise azimuth bounds")
                arrays = []
                for tag in ("line", "noiseAzimuthLut"):
                    node = vector.find(tag)
                    if node is None:
                        raise ValueError(f"noise azimuth vector lacks {tag}")
                    values = np.array((node.text or "").split(), dtype=np.float64)
                    if (len(values) < 1 or int(node.get("count", -1)) != len(values)
                            or not np.isfinite(values).all() or np.any(values < 0)):
                        raise ValueError("noise azimuth samples must be finite, nonnegative and match count")
                    arrays.append(values)
                lines, values = arrays
                if len(lines) != len(values) or np.any(np.diff(lines) <= 0):
                    raise ValueError("noise azimuth lines must increase and match LUT length")
                self.azimuth.append((bounds, lines, values))
                self.swaths.append(vector.findtext("swath", "unknown"))

    def assess(self, calibration, max_nesz_db):
        """Check each noise region on the union of sparse LUT/azimuth knots.

        The limit is a plausibility guard, not a replacement noise estimate.
        ESA MPC-0392 §6.6 documents inflated annotations after RFI contamination.
        """
        regions = self.azimuth or [(
            [int(self.lines[0]), int(self.lines[-1]),
             int(max(p[0] for p in self.pixels)), int(min(p[-1] for p in self.pixels))],
            self.lines, np.ones(len(self.lines)))]
        self.assessment = []
        for index, (bounds, lines, _) in enumerate(regions):
            r0, r1, c0, c1 = bounds
            rows = np.unique(np.r_[self.lines, calibration.lines, lines, r0, r1])
            columns = np.unique(np.r_[*self.pixels, *calibration.pixels, c0, c1])
            rows = rows[(rows >= r0) & (rows <= r1)]
            columns = columns[(columns >= c0) & (columns <= c1)]
            nesz = self.interpolate(rows, columns) / calibration.interpolate(rows, columns) ** 2
            maximum = float(nesz.max())
            maximum_db = float(10 * np.log10(maximum)) if maximum > 0 else None
            skip = maximum_db is not None and maximum_db > max_nesz_db
            self.assessment.append({
                "swath": self.swaths[index] if self.azimuth else "legacy range-only",
                "bounds": bounds, "max_noise_sigma0_db": maximum_db,
                "status": "skipped" if skip else "applied",
                "reason": "annotated noise exceeds configured NESZ plausibility limit; retained DN^2/A^2"
                          if skip else None,
            })
        return self.assessment

    def interpolate(self, rows, columns):
        if not self.azimuth:
            return super().interpolate(rows, columns)
        rows, columns = np.asarray(rows), np.asarray(columns)
        result = np.full((len(rows), len(columns)), np.nan)
        for (r0, r1, c0, c1), lines, values in self.azimuth:
            rr = (rows >= r0) & (rows <= r1)
            cc = (columns >= c0) & (columns <= c1)
            if not rr.any() or not cc.any():
                continue
            selected = np.ix_(rr, cc)
            if np.isfinite(result[selected]).any():
                raise ValueError("noise azimuth vectors overlap")
            ranges = super().interpolate(rows[rr], columns[cc], pixel_bounds=(c0, c1))
            # Endpoint extension also supports single-sample azimuth vectors.
            result[selected] = ranges * np.interp(rows[rr], lines, values)[:, None]
        if not np.isfinite(result).all():
            raise ValueError("noise azimuth vectors do not cover the measurement block")
        return result


def components(files):
    """Match each measurement to its own annotation, calibration and noise XML."""
    result = {}
    for relative, measurement in files.items():
        if not relative.startswith("measurement/"):
            continue
        stem = measurement.stem
        annotation = files.get(f"annotation/{stem}.xml")
        calibration = files.get(f"annotation/calibration/calibration-{stem}.xml")
        noise_path = files.get(f"annotation/calibration/noise-{stem}.xml")
        if annotation is None or calibration is None or noise_path is None:
            raise ValueError("measurement lacks matching annotation/calibration/noise")
        if ET.parse(annotation).findtext(".//thermalNoiseCorrectionPerformed", "false").lower() != "false":
            raise ValueError("measurement already has thermal noise correction; refusing double subtraction")
        polarisation = ET.parse(annotation).findtext("adsHeader/polarisation")
        lut = Calibration(calibration)
        noise = Noise(noise_path)
        if noise.polarisation != polarisation:
            raise ValueError("noise polarisation differs from measurement")
        if polarisation not in ("VV", "VH") or polarisation != lut.polarisation or polarisation in result:
            raise ValueError("ambiguous or inconsistent VV/VH components")
        result[polarisation] = (measurement, lut, annotation, noise)
    if set(result) != {"VV", "VH"}:
        raise ValueError("product must contain both VV and VH measurements")
    return result


def calibrate_measurement(measurement, lut, output, settings, scene, noise=None, quality_counts=None):
    """Write bounded blocks; return actual zero-based [row start, row stop) ranges."""
    processed_rows = []
    counts = {"source_nodata_pixels": 0, "nonpositive_noise_residual_pixels": 0}
    block_size = settings["block_size"]
    with rasterio.open(measurement) as source:
        gcps, crs = source.gcps
        if len(gcps) < 4 or crs is None:
            raise ValueError("measurement must supply at least four GCPs and their CRS")
        if crs.to_epsg() != 4326:
            raise ValueError("Sentinel-1 GCPs must use EPSG:4326")
        lut.validate_extent(source.height, source.width)
        if noise is not None:
            noise.validate_extent(source.height, source.width)
        assessment = noise.assess(lut, settings["noise_max_nesz_db"]) if noise is not None else []
        noise_status = "applied" if noise is not None else "not applied"
        skipped = [region for region in assessment if region["status"] == "skipped"]
        if skipped:
            noise_status = "partial" if len(skipped) < len(assessment) else "not applied"
        profile = dict(driver="GTiff", width=source.width, height=source.height, count=1,
                       dtype="float32", nodata=float("nan"), gcps=gcps, crs=crs,
                       tiled=True, blockxsize=block_size, blockysize=block_size,
                       compress="deflate", BIGTIFF="IF_SAFER")
        with rasterio.open(output, "w", **profile) as destination:
            destination.update_tags(product_name=canonical(scene["product_name"]),
                                    scene_id=canonical(scene["product_name"]), acquisition_time=scene["start_time"],
                                    units="linear sigma0", polarisation=lut.polarisation,
                                    thermal_noise_removal=noise_status,
                                    noise_assessment=json.dumps(assessment, allow_nan=False),
                                    nonpositive_noise_residual=NONPOSITIVE_REASON)
            for row in range(0, source.height, block_size):
                for column in range(0, source.width, block_size):
                    height = min(block_size, source.height - row)
                    width = min(block_size, source.width - column)
                    window = Window(column, row, width, height)
                    dn = source.read(1, window=window, masked=True)
                    a = lut.interpolate(np.arange(row, row + height), np.arange(column, column + width))
                    invalid = np.ma.getmaskarray(dn) | (dn.data == 0)
                    counts["source_nodata_pixels"] += int(invalid.sum())
                    power = np.square(dn.data.astype(np.float64))
                    if noise is not None:
                        rows, columns = np.arange(row, row + height), np.arange(column, column + width)
                        noise_power = noise.interpolate(rows, columns)
                        for region in skipped:
                            r0, r1, c0, c1 = region["bounds"]
                            noise_power[np.ix_((rows >= r0) & (rows <= r1),
                                               (columns >= c0) & (columns <= c1))] = 0
                        power -= noise_power
                        nonpositive = (power <= 0) & ~invalid
                        counts["nonpositive_noise_residual_pixels"] += int(nonpositive.sum())
                        power[nonpositive] = np.nan
                    sigma0 = power / np.square(a)
                    sigma0[invalid] = np.nan
                    destination.write(sigma0.astype(np.float32), 1, window=window)
                    processed_rows.append([row, row + height])
            destination.update_tags(**counts)
    if quality_counts is not None:
        quality_counts.update(counts)
    return processed_rows


def warp_measurements(calibrated, output, settings, scene):
    """GDAL streams disk-backed bands; neither source nor output is loaded whole."""
    band_tags = {}
    for polarisation, path in calibrated.items():
        with rasterio.open(path) as band:
            band_tags[polarisation] = band.tags()
    statuses = {tags["thermal_noise_removal"] for tags in band_tags.values()}
    noise_removal = statuses.pop() if len(statuses) == 1 else "partial"
    with rasterio.open(calibrated["VV"]) as source:
        gcps, crs = source.gcps
        latitude = (min(g.y for g in gcps) + max(g.y for g in gcps)) / 2
        degrees_y = settings["resolution_m"] / 111320.0
        degrees_x = degrees_y / np.cos(np.deg2rad(latitude))
        transform, width, height = calculate_default_transform(
            crs, "EPSG:4326", source.width, source.height, gcps=gcps,
            resolution=(degrees_x, degrees_y), SRC_METHOD="GCP_TPS")
    block_size = settings["block_size"]
    with rasterio.open(output, "w", driver="GTiff", width=width, height=height, count=2,
                       dtype="float32", crs="EPSG:4326", transform=transform, nodata=float("nan"),
                       tiled=True, blockxsize=block_size, blockysize=block_size, compress="deflate",
                       BIGTIFF="IF_SAFER") as destination:
        destination.update_tags(product_name=canonical(scene["product_name"]),
                                scene_id=canonical(scene["product_name"]), acquisition_time=scene["start_time"],
                                units="linear sigma0",
                                calibration="(DN^2 - accepted_noise) / interpolated_sigmaNought^2; "
                                            "DN^2/A^2 where correction skipped; nonpositive residual is NaN",
                                georeferencing="measurement GCP thin plate spline; no terrain correction",
                                thermal_noise_removal=noise_removal,
                                nonpositive_noise_residual=NONPOSITIVE_REASON)
        for index, polarisation in enumerate(("VV", "VH"), 1):
            destination.set_band_description(index, polarisation)
            destination.update_tags(index, **{key: band_tags[polarisation][key] for key in (
                "thermal_noise_removal", "noise_assessment", "source_nodata_pixels",
                "nonpositive_noise_residual", "nonpositive_noise_residual_pixels")})
            with rasterio.open(calibrated[polarisation]) as source:
                gcps, crs = source.gcps
                reproject(source=rasterio.band(source, 1), destination=rasterio.band(destination, index),
                          gcps=gcps, src_crs=crs, dst_transform=transform, dst_crs="EPSG:4326",
                          src_nodata=float("nan"), dst_nodata=float("nan"),
                          resampling=Resampling.bilinear, warp_mem_limit=settings["warp_memory_mb"],
                          num_threads=1, SRC_METHOD="GCP_TPS")


def load_settings(path):
    settings = yaml.safe_load(Path(path).read_text())["grd"]
    for key in ("block_size", "gdal_cache_mb", "warp_memory_mb", "download_chunk_bytes",
                "connect_timeout_seconds", "read_timeout_seconds", "quicklook_max_pixels"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"grd.{key} must be a positive integer")
    if settings["block_size"] % 16:
        raise ValueError("grd.block_size must be a multiple of 16 for tiled TIFFs")
    if type(settings["retry_attempts"]) is not int or settings["retry_attempts"] < 0:
        raise ValueError("grd.retry_attempts must be a nonnegative integer")
    for key in ("resolution_m", "quicklook_vmin_db", "quicklook_vmax_db", "noise_max_nesz_db"):
        if not np.isfinite(settings[key]):
            raise ValueError(f"grd.{key} must be finite")
    if settings["resolution_m"] <= 0 or settings["quicklook_vmin_db"] >= settings["quicklook_vmax_db"]:
        raise ValueError("invalid GRD resolution or quicklook range")
    return settings


def quicklook(raster, output, settings, scene):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    counts = {}
    with rasterio.open(raster) as source:
        scale = min(1, settings["quicklook_max_pixels"] / max(source.width, source.height))
        height, width = max(1, round(source.height * scale)), max(1, round(source.width * scale))
        values = source.read(out_shape=(2, height, width), resampling=Resampling.nearest)
        bounds = source.bounds
        noise_removal = source.tags()["thermal_noise_removal"]
        assessments = {pol: json.loads(source.tags(index).get("noise_assessment", "[]"))
                       for index, pol in enumerate(("VV", "VH"), 1)}
    fig, axes = plt.subplots(1, 2, figsize=(12, 4), constrained_layout=True)
    try:
        for axis, polarisation, band in zip(axes, ("VV", "VH"), values):
            valid = np.isfinite(band) & (band > 0)
            counts[polarisation] = int(valid.sum())
            db = np.full(band.shape, np.nan, dtype=np.float32)
            db[valid] = 10 * np.log10(band[valid])
            artist = axis.imshow(db, extent=(bounds.left, bounds.right, bounds.bottom, bounds.top),
                                 vmin=settings["quicklook_vmin_db"], vmax=settings["quicklook_vmax_db"],
                                 cmap="gray", origin="upper")
            skipped = sorted({region["swath"] for region in assessments[polarisation]
                              if region["status"] == "skipped"})
            axis.set_title(polarisation + (" (noise skipped: " + ", ".join(skipped) + ")" if skipped else ""))
            axis.set_xlabel("Longitude")
            axis.set_ylabel("Latitude")
            fig.colorbar(artist, ax=axis, label="sigma0 (dB; display only)")
        title = f"{scene['product_name']}\n{scene['start_time']} | GCP warp; no terrain correction; thermal-noise removal {noise_removal}"
        fig.suptitle(title, fontsize=7)
        fig.savefig(output, metadata={"Title": scene["product_name"],
                                      "Description": scene["start_time"] + "; VV, VH sigma0 quicklook"})
    finally:
        plt.close(fig)
    return counts


def run(scene_name, catalogue, data_dir, workdir, config_path, delete_raw=False, client=None):
    started = time.monotonic()
    settings = load_settings(config_path)
    scene_name = canonical(scene_name)
    scene, prefix = load_scene(catalogue, scene_name)
    data_dir, workdir = Path(data_dir), Path(workdir)
    run_dir = scene_run_dir(scene_name, data_dir)
    names = ("sigma0.tif", "grd.png", "grd.summary.json")
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in names:
        target = run_dir / name
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"refusing to overwrite {target}; preserve it or choose another MARIS_DATA")
    lock = run_dir / ".grd.lock"
    with lock.open("x"):
        pass
    published = []
    try:
        product_dir = workdir / (scene_name + ".SAFE")
        files, downloaded = download_product(client if client is not None else s3_client(settings),
                                             prefix, product_dir, settings["download_chunk_bytes"])
        bands = components(files)
        for measurement, lut, annotation, noise in bands.values():
            for metadata in (annotation, files[f"annotation/calibration/calibration-{measurement.stem}.xml"],
                             files[f"annotation/calibration/noise-{measurement.stem}.xml"]):
                timestamp = ET.parse(metadata).findtext("adsHeader/startTime")
                if timestamp is None:
                    raise ValueError("component annotation lacks acquisition time")
                acquired = datetime.fromisoformat(timestamp)
                if acquired.tzinfo is None:
                    acquired = acquired.replace(tzinfo=timezone.utc)
                if acquired != datetime.fromisoformat(scene["start_time"]):
                    raise ValueError("component acquisition time differs from catalogue scene")
        with tempfile.TemporaryDirectory(prefix=".grd-output-", dir=run_dir) as stage_name, \
                tempfile.TemporaryDirectory(prefix=".grd-calibrated-", dir=product_dir) as calibrated_name, \
                rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024 ** 2, GDAL_NUM_THREADS="1"):
            stage = Path(stage_name)
            calibrated = {}
            block_rows = {}
            calibration_quality = {}
            noise_assessment = {}
            for polarisation in ("VV", "VH"):
                measurement, lut, _, noise = bands[polarisation]
                target = Path(calibrated_name) / f"{polarisation}.tif"
                calibration_quality[polarisation] = {}
                block_rows[polarisation] = calibrate_measurement(
                    measurement, lut, target, settings, scene, noise=noise,
                    quality_counts=calibration_quality[polarisation])
                noise_assessment[polarisation] = noise.assessment
                calibrated[polarisation] = target
            warp_measurements(calibrated, stage / "sigma0.tif", settings, scene)
            samples = quicklook(stage / "sigma0.tif", stage / "grd.png", settings, scene)
            with rasterio.open(stage / "sigma0.tif") as output:
                noise_removal = output.tags()["thermal_noise_removal"]
                grid = {"crs": str(output.crs), "bounds": list(output.bounds),
                        "width": output.width, "height": output.height,
                        "resolution_degrees": list(output.res), "nodata": "NaN"}
            elapsed = round(time.monotonic() - started, 3)
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            peak_mib = peak / (1024 ** 2 if sys.platform == "darwin" else 1024)
            summary = {
                "product_name": scene_name, "acquisition_time": scene["start_time"],
                "source": f"s3://{BUCKET}/{prefix}", "endpoint": ENDPOINT,
                "inputs": {"catalogue": str(catalogue), "config": str(config_path),
                           "components": [str(files[key]) for key in sorted(files)]},
                "bytes_downloaded": downloaded, "raw_bytes": sum(p.stat().st_size for p in files.values()),
                "seconds": elapsed, "runtime_seconds": elapsed,
                "output_size_bytes": (stage / "sigma0.tif").stat().st_size,
                "outputs": list(names), "counts": {"measurements": 2, "bands": 2, "components": len(files)},
                "bands": ["VV", "VH"], "units": "linear sigma0", "grid": grid,
                "calibration": "(DN^2 - accepted_noise) / A^2; DN^2/A^2 where correction skipped; "
                               "A bilinearly interpolated from sigmaNought LUT",
                "nonpositive_noise_residual": NONPOSITIVE_REASON,
                "calibration_quality": calibration_quality,
                "georeferencing": "measurement TIFF GCPs, thin plate spline; no terrain correction",
                "block_row_ranges": block_rows,
                "block_row_ranges_convention": "zero-based [start, stop), one entry per written block in row-major order",
                "thermal_noise_removal": noise_removal,
                "noise_assessment": noise_assessment,
                "noise_assessment_method": "maximum noise/A^2 sampled at union of range, calibration and azimuth LUT knots per inclusive region",
                "noise_method": "range LUT times per-swath azimuth LUT (one when absent), before calibration; "
                                "skip regions exceeding configured noise_max_nesz_db and retain DN^2/A^2",
                "settings": settings,
                "quicklook_valid_samples": samples, "delete_raw_requested": delete_raw,
                "peak_memory_mib": round(peak_mib, 3),
                "peak_memory_method": "getrusage(RUSAGE_SELF).ru_maxrss; process lifetime high-water RSS, including imports",
            }
            (stage / "grd.summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
            # Publish summary last; remove only our own links if publication fails.
            try:
                for name in names:
                    target = run_dir / name
                    os.link(stage / name, target)
                    published.append(target)
            except BaseException:
                for target in published:
                    target.unlink()
                raise
        if delete_raw:
            for path in files.values():
                path.unlink()
        return summary
    finally:
        lock.unlink()


def main(argv=None, *, client=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--catalogue", type=Path, help="default: $MARIS_DATA/scenes.json")
    parser.add_argument("--workdir", type=Path, help="default: $MARIS_DATA/raw/grd")
    parser.add_argument("--delete-raw", action="store_true")
    args = parser.parse_args(argv)
    data_dir = data_root()
    try:
        summary = run(args.scene, args.catalogue or data_dir / "scenes.json", data_dir,
                      args.workdir or data_dir / "raw" / "grd", args.config, args.delete_raw, client=client)
    except (ValueError, OSError, KeyError, ET.ParseError) as error:
        parser.exit(1, f"GRD failed: {error}\n")
    print(json.dumps({"product_name": summary["product_name"], "bytes_downloaded": summary["bytes_downloaded"],
                      "output": str(scene_run_dir(args.scene, data_dir) / "sigma0.tif")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
