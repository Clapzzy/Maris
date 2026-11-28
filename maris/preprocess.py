"""Prepare fixed-range radar channels and native-pixel sea tiles."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
from pathlib import Path
import tempfile
import time

import numpy as np
from PIL import Image, PngImagePlugin
import rasterio
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.windows import Window, transform as window_transform
from shapely.geometry import box, mapping
import yaml


from maris.scene_id import ROOT, canonical, interval, acquisition_in_interval, data_root, run_dir


def scene_metadata(scene):
    scene = canonical(scene)
    start, stop = interval(scene)
    return {"scene_id": scene, "acquisition_time": start.isoformat(),
            "acquisition_end": stop.isoformat()}


def load_config(path=ROOT / "config.yaml"):
    with Path(path).open() as source:
        config = yaml.safe_load(source)
    west, south, east, north = config["aoi"]["bbox"]
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("invalid AOI bbox")
    settings = config["preprocess"]
    for key in ("vv_db_range", "vh_db_range", "difference_db_range"):
        low, high = settings[key]
        if not (math.isfinite(low) and math.isfinite(high) and low < high):
            raise ValueError(f"invalid preprocess.{key}")
    for key in ("tile_size_px", "tile_overlap_px", "quicklook_max_px"):
        if type(settings[key]) is not int or settings[key] < 0:
            raise ValueError(f"invalid preprocess.{key}")
    if not (settings["tile_size_px"] > settings["tile_overlap_px"] >= 0):
        raise ValueError("tile overlap must be smaller than tile size")
    if settings["quicklook_max_px"] < 2:
        raise ValueError("quicklook size must be at least two pixels")
    if not (math.isfinite(settings["coast_buffer_m"]) and settings["coast_buffer_m"] >= 0):
        raise ValueError("invalid coast buffer")
    if not 0 <= settings["min_sea_fraction"] <= 1:
        raise ValueError("invalid sea fraction")
    if not (math.isfinite(settings["download_timeout_seconds"])
            and settings["download_timeout_seconds"] > 0):
        raise ValueError("invalid download timeout")
    return config


def validate_input(source, metadata):
    if (source.count != 2 or source.dtypes != ("float32", "float32")
            or source.crs != CRS.from_epsg(4326)
            or source.nodata is None or not math.isnan(source.nodata)):
        raise ValueError("sigma0.tif must have two float32 VV/VH bands, EPSG:4326, NaN nodata")
    validate_tags(source.tags(), metadata, "sigma0.tif")


def validate_tags(tags, metadata, name, required=False):
    for key in ("scene_id", "product_name"):
        value = tags.get(key)
        if value is not None and canonical(value) != metadata["scene_id"]:
            raise ValueError(f"{name} {key} disagrees with requested scene")
    for key in ("acquisition_time", "acquisition_time_utc"):
        value = tags.get(key)
        if value is not None and not acquisition_in_interval(value, metadata["scene_id"]):
            raise ValueError(f"{name} {key} disagrees with requested scene")
    if required and any(key not in tags for key in ("scene_id", "acquisition_time")):
        raise ValueError(f"{name} scene_id/acquisition_time missing")


def sigma0_to_rgb(sigma0, settings):
    """Return CHW uint8 RGB and valid pixels; zero/nonfinite power is invalid.

    Scaling uses round-to-nearest, ties-to-even, after fixed-range clipping.
    The third channel subtracts the original, unclipped dB bands.
    """
    sigma0 = np.asarray(sigma0)
    if sigma0.ndim != 3 or sigma0.shape[0] != 2:
        raise ValueError("expected two sigma0 bands")
    valid = np.all(np.isfinite(sigma0) & (sigma0 > 0), axis=0)
    # Float64 keeps hand-calculated half steps stable after float32 input rounding.
    db = 10 * np.log10(np.where(valid[None], sigma0, 1).astype("float64"))
    channels = (db[0], db[1], db[0] - db[1])
    ranges = (settings["vv_db_range"], settings["vh_db_range"], settings["difference_db_range"])
    rgb = np.empty((3, *valid.shape), dtype="uint8")
    for index, (channel, (low, high)) in enumerate(zip(channels, ranges)):
        rgb[index] = np.rint((np.clip(channel, low, high) - low) * 255 / (high - low))
    rgb[:, ~valid] = 0
    return rgb, valid


def tile_offsets(length, size, overlap):
    """Regular stride; stop as soon as the preceding tile covers the last pixel."""
    return range(0, max(length - size, 0) + size - overlap, size - overlap)


def windows(width, height, size):
    for y in range(0, height, size):
        for x in range(0, width, size):
            yield Window(x, y, min(size, width - x), min(size, height - y))


def png_metadata(metadata):
    info = PngImagePlugin.PngInfo()
    for key, value in metadata.items():
        info.add_text(key, str(value))
    return info


def write_tiles(stage, source, mask, settings, metadata):
    size, overlap = settings["tile_size_px"], settings["tile_overlap_px"]
    directory = stage / "tiles"
    directory.mkdir()
    corner_fields = [f"{corner}_{axis}" for corner in ("ul", "ur", "lr", "ll")
                     for axis in ("lon", "lat")]
    fields = ["tile_name", "x_offset", "y_offset", "width_px", "height_px", "sea_fraction",
              *corner_fields, *metadata.keys()]
    kept = skipped = 0
    with (stage / "tiles.csv").open("x", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        for y in tile_offsets(source.height, size, overlap):
            for x in tile_offsets(source.width, size, overlap):
                width, height = min(size, source.width - x), min(size, source.height - y)
                window = Window(x, y, width, height)
                # Padding is excluded sea: denominator is always the full PNG area.
                fraction = int(mask.read(1, window=window).sum()) / (size * size)
                if fraction < settings["min_sea_fraction"]:
                    skipped += 1
                    continue
                name = f"tile_y{y:06d}_x{x:06d}.png"
                rgb = np.zeros((size, size, 3), dtype="uint8")
                rgb[:height, :width] = source.read(window=window).transpose(1, 2, 0)
                info = dict(metadata, x_offset=x, y_offset=y, width_px=width, height_px=height,
                            sea_fraction=fraction)
                Image.fromarray(rgb).save(directory / name, pnginfo=png_metadata(info))
                # Corners describe source data, excluding synthetic padding.
                corners = [source.transform @ point for point in
                           [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]]
                writer.writerow(dict(tile_name=name, **info,
                                     **dict(zip(corner_fields, [v for point in corners for v in point]))))
                kept += 1
    return kept, skipped


def write_quicklook(stage, source, mask, settings, metadata):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    scale = min(1, settings["quicklook_max_px"] / max(source.width, source.height))
    width, height = max(1, round(source.width * scale)), max(1, round(source.height * scale))
    rgb = np.zeros((height, width, 3), dtype="uint8")
    sea = np.zeros((height, width), dtype=bool)
    # Select global nearest-neighbour centres, so window edges cannot shift samples.
    rows = ((np.arange(height) + .5) * source.height / height).astype(int)
    cols = ((np.arange(width) + .5) * source.width / width).astype(int)
    for window in windows(source.width, source.height, settings["tile_size_px"]):
        y, x = int(window.row_off), int(window.col_off)
        target_y = np.flatnonzero((rows >= y) & (rows < y + window.height))
        target_x = np.flatnonzero((cols >= x) & (cols < x + window.width))
        if not target_y.size or not target_x.size:
            continue
        shape = (int(window.height), int(window.width))
        # Read native-sized windows, then take only the preview's selected pixels.
        pixels = source.read(window=window, out_shape=(3, *shape), resampling=Resampling.nearest)
        keep = mask.read(1, window=window, out_shape=shape, resampling=Resampling.nearest)
        local = np.ix_(rows[target_y] - y, cols[target_x] - x)
        target = np.ix_(target_y, target_x)
        rgb[target] = pixels.transpose(1, 2, 0)[local]
        sea[target] = keep[local].astype(bool)
    outline = np.zeros(sea.shape, dtype=bool)
    outline[1:] |= sea[1:] != sea[:-1]
    outline[:, 1:] |= sea[:, 1:] != sea[:, :-1]
    rgb[outline] = [255, 255, 0]
    figure = Figure(figsize=(8, 8))
    FigureCanvasAgg(figure)
    axes = figure.add_subplot(111)
    axes.imshow(rgb, interpolation="nearest")
    axes.set_axis_off()
    axes.set_title(f"{metadata['scene_id']}\n{metadata['acquisition_time']}\n"
                   "Fixed-range VV / VH / VV−VH · yellow: sea-mask boundary", fontsize=7)
    figure.savefig(stage / "preprocess.png", dpi=125, metadata=metadata)
    figure.clear()


OUTPUTS = ("prep.tif", "mask.tif", "tiles", "tiles.csv", "preprocess.png", "preprocess.summary.json")


def preprocess(scene, data_dir, config_path=ROOT / "config.yaml"):
    """Process bounded windows; publish only after all staged outputs succeed."""
    from maris.landmask import buffered_land, sea_mask

    started = time.perf_counter()
    metadata = scene_metadata(scene)
    config = load_config(config_path)
    settings = config["preprocess"]
    data_dir = Path(data_dir)
    run = run_dir(scene, data_dir)
    input_path = run / "sigma0.tif"
    land_path = data_dir / "context" / "land.gpkg"
    for name in OUTPUTS:
        if (run / name).exists():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    with rasterio.Env(GDAL_CACHEMAX=config["grd"]["gdal_cache_mb"] * 1024**2), \
            rasterio.open(input_path) as source:
        validate_input(source, metadata)
        bounds = source.bounds
        west, south, east, north = config["aoi"]["bbox"]
        intersection = (max(west, bounds.left), max(south, bounds.bottom),
                        min(east, bounds.right), min(north, bounds.top))
        if intersection[0] >= intersection[2] or intersection[1] >= intersection[3]:
            raise ValueError("sigma0.tif has no intersection with the configured AOI")
        aoi_geometry = mapping(box(west, south, east, north))
        polygons, buffer_crs = buffered_land(land_path, intersection, settings["coast_buffer_m"])
        with tempfile.TemporaryDirectory(prefix=".preprocess-", dir=run) as temporary:
            stage = Path(temporary)
            profile = source.profile.copy()
            profile.update(driver="GTiff", count=3, dtype="uint8", nodata=None,
                           tiled=True, blockxsize=256, blockysize=256, compress="deflate",
                           predictor=2, BIGTIFF="IF_SAFER")
            tags = dict(metadata, input_file=str(input_path), land_file=str(land_path),
                        thresholds=json.dumps(settings), aoi_bbox=json.dumps(config["aoi"]["bbox"]),
                        mask_semantics="1=valid sea inside AOI; 0=excluded")
            counts = {"total_pixels": source.width * source.height, "valid_pixels": 0,
                      "invalid_pixels": 0, "aoi_pixels": 0, "outside_aoi_pixels": 0,
                      "land_or_coast_pixels": 0, "sea_pixels": 0}
            with rasterio.open(stage / "prep.tif", "w", **profile) as prepared, \
                    rasterio.open(stage / "mask.tif", "w", **dict(profile, count=1)) as masked:
                prepared.update_tags(**tags)
                masked.update_tags(**tags)
                for index, name in enumerate(("VV_dB", "VH_dB", "VV_minus_VH_dB"), 1):
                    prepared.set_band_description(index, name)
                masked.set_band_description(1, "sea_to_keep")
                for window in windows(source.width, source.height, settings["tile_size_px"]):
                    rgb, valid = sigma0_to_rgb(source.read(window=window), settings)
                    affine = window_transform(window, source.transform)
                    inside_aoi = geometry_mask([aoi_geometry], valid.shape, affine,
                                               invert=True, all_touched=False)
                    geographic_sea = sea_mask(polygons, valid.shape, affine)
                    sea = geographic_sea & valid & inside_aoi
                    rgb[:, sea == 0] = 0
                    prepared.write(rgb, window=window)
                    masked.write(sea.astype("uint8"), 1, window=window)
                    counts["valid_pixels"] += int(valid.sum())
                    counts["invalid_pixels"] += int((~valid).sum())
                    counts["aoi_pixels"] += int(inside_aoi.sum())
                    counts["outside_aoi_pixels"] += int((~inside_aoi).sum())
                    counts["land_or_coast_pixels"] += int(((geographic_sea == 0) & inside_aoi).sum())
                    counts["sea_pixels"] += int(sea.sum())
            with rasterio.open(stage / "prep.tif") as prepared, rasterio.open(stage / "mask.tif") as masked:
                kept, skipped = write_tiles(stage, prepared, masked, settings, metadata)
                write_quicklook(stage, prepared, masked, settings, metadata)
            summary = dict(metadata, step="preprocess", counts=dict(counts, tiles_kept=kept,
                tiles_skipped=skipped, tiles_total=kept + skipped), thresholds=settings,
                input_files=[str(input_path), str(land_path)], config_file=str(Path(config_path).resolve()),
                output_files=list(OUTPUTS), width=source.width, height=source.height,
                crs="EPSG:4326", transform=list(source.transform)[:6], buffer_crs=buffer_crs,
                aoi_bbox=config["aoi"]["bbox"], intersection_bbox=list(intersection),
                aoi_covered_fraction=counts["aoi_pixels"] / counts["total_pixels"],
                aoi_coverage_rule="pixel centres inside AOI / all scene pixels, including land and nodata",
                mask_rule="pixel centre inside AOI AND outside buffered land AND both powers finite and >0",
                tile_rule="regular stride; zero-pad edges; no resampling; sea fraction includes padding",
                corner_rule="ul/ur/lr/ll are outer source-pixel corners, excluding padding",
                provenance="acquisition times parsed from official product name",
                runtime_seconds=time.perf_counter() - started)
            (stage / "preprocess.summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
            # Summary is published last as the completion marker. Never replace existing files.
            for name in OUTPUTS:
                if name == "tiles":
                    (run / name).mkdir()
                    for tile in (stage / name).iterdir():
                        os.link(tile, run / name / tile.name)
                else:
                    os.link(stage / name, run / name)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        summary = preprocess(args.scene, data_root(), args.config)
        print(json.dumps(summary, allow_nan=False))
    except (ValueError, OSError, rasterio.errors.RasterioError) as error:
        parser.exit(1, f"preprocess: {error}\n")


if __name__ == "__main__":
    main()
