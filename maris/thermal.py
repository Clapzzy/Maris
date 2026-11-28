"""Find vessel heat cues in a constellr LSTprecision scene (30 m thermal infrared).

A cue is a small cluster of sea pixels warmer than the local sea background by more
than both a robust-sigma multiple and an absolute floor, away from the coast and
clouds. Cues are unverified: the sample scenes have no coincident AIS or radar.

    python -m maris.thermal --input PRODUCT_DIR [--input ...]
    python -m maris.thermal --all ROOT          # every product folder under ROOT

Outputs go to $MARIS_DATA/<thermal.output_dir>/<product>/: thermal.geojson,
thermal.summary.json, thermal.png (quicklook), thermal_overlay.png (EPSG:4326,
for the app) and thermal_anomaly.tif (float32 K, read by maris.fuse).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import time
import warnings

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
import rasterio
import rasterio.transform
from rasterio.warp import calculate_default_transform, reproject, Resampling, transform_bounds
from rasterio.warp import transform as warp_transform
from scipy import ndimage
import yaml

from maris.scene_id import ROOT, data_root

LST_NODATA = 65535
MASK_NODATA = 255
TIME = re.compile(r"(\d{8}T\d{6})Z?$")
OUTPUTS = ("thermal.geojson", "thermal.summary.json", "thermal.png",
           "thermal_overlay.png", "thermal_anomaly.tif")


def load_config(path=ROOT / "config.yaml"):
    with Path(path).open() as source:
        settings = yaml.safe_load(source)["thermal"]
    for key in ("block_px", "min_neighbour_blocks", "min_cluster_px", "max_cluster_px", "quicklook_max_px"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"invalid thermal.{key}")
    if type(settings["min_sea_c"]) not in (int, float) or not math.isfinite(settings["min_sea_c"]):
        raise ValueError("invalid thermal.min_sea_c")
    for key in ("min_block_fraction", "anomaly_sigma", "min_anomaly_k", "coast_buffer_m",
                "wake_radius_m", "wake_min_k"):
        if type(settings[key]) not in (int, float) or not math.isfinite(settings[key]) or settings[key] < 0:
            raise ValueError(f"invalid thermal.{key}")
    if settings["min_cluster_px"] > settings["max_cluster_px"]:
        raise ValueError("thermal.min_cluster_px exceeds max_cluster_px")
    if settings["min_neighbour_blocks"] > 9:
        raise ValueError("thermal.min_neighbour_blocks must be at most 9")
    return settings


# ---------------------------------------------------------------- product files

def product_files(directory):
    """Locate LST, mask and optional metadata in both constellr folder layouts."""
    directory = Path(directory)
    def one(*patterns):
        for pattern in patterns:
            found = sorted(directory.glob(pattern))
            if found:
                return found[0]
        return None
    lst = one("lst.tiff", "lst.tif", "*_LST.tiff", "*_LST.tif")
    mask = one("scl_mask_30m.tiff", "scl_mask_30m.tif", "*_SCL_MASK_30M.tiff", "*_SCL_MASK_30M.tif")
    if lst is None or mask is None:
        raise ValueError(f"{directory}: needs an LST and an SCL_MASK_30M GeoTIFF")
    return dict(lst=lst, mask=mask, metadata=one("*_METADATA.json", "metadata.json"),
                simulation=one("sim.summary.json"))


def acquisition_time(directory, metadata):
    if metadata and metadata.get("acquisition_datetime"):
        value = datetime.fromisoformat(metadata["acquisition_datetime"].replace("Z", "+00:00"))
        return value.astimezone(timezone.utc), "metadata acquisition_datetime"
    match = TIME.search(Path(directory).name)
    if match is None:
        raise ValueError(f"{directory}: no acquisition time in metadata or folder name")
    value = datetime.strptime(match[1], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
    return value, "folder name"


def solar_elevation(when, lat, lon):
    """NOAA approximation, good to about a degree; enough to say day or night."""
    day = when.timetuple().tm_yday
    hour = when.hour + when.minute / 60 + when.second / 3600
    gamma = 2 * math.pi / 365 * (day - 1 + (hour - 12) / 24)
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                       - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    solar_minutes = hour * 60 + eqtime + 4 * lon
    angle = math.radians(solar_minutes / 4 - 180)
    lat = math.radians(lat)
    cos_zenith = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(angle)
    return 90 - math.degrees(math.acos(max(-1.0, min(1.0, cos_zenith))))


# ---------------------------------------------------------------- core numerics

def valid_sea(lst, mask, min_sea_c=None):
    """Static water, cloud-clear, no cast shadow (nodata at night counts as clear).

    With min_sea_c, colder "water" is frozen (sea ice) and excluded: open seawater
    cannot be below about -1.8 C, and ice leads would otherwise all look hot.
    """
    cloud, shadow, _dynamic, static = mask[:4]
    valid = ((static == 1) & (cloud == 0) & ((shadow == 0) | (shadow == MASK_NODATA))
             & (lst != LST_NODATA) & (lst > 0))
    if min_sea_c is not None:
        valid &= lst >= (min_sea_c + 273.15) * 100
    return valid


def background(kelvin, valid, settings):
    """Median of 3 x 3 block medians around each pixel; NaN where unsupported."""
    height, width = kelvin.shape
    block = settings["block_px"]
    rows, cols = -(-height // block), -(-width // block)
    padded = np.full((rows * block, cols * block), np.nan)
    padded[:height, :width] = np.where(valid, kelvin, np.nan)
    blocks = padded.reshape(rows, block, cols, block).transpose(0, 2, 1, 3).reshape(rows, cols, -1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        medians = np.nanmedian(blocks, axis=-1)
        medians[np.isfinite(blocks).sum(-1) < settings["min_block_fraction"] * block * block] = np.nan
        windows = sliding_window_view(np.pad(medians, 1, constant_values=np.nan), (3, 3)).reshape(rows, cols, 9)
        local = np.nanmedian(windows, axis=-1)
    local[np.isfinite(windows).sum(-1) < settings["min_neighbour_blocks"]] = np.nan
    return np.repeat(np.repeat(local, block, 0), block, 1)[:height, :width]


def robust_sigma(values):
    values = values[np.isfinite(values)]
    if values.size == 0:
        return 0.0, 0.0
    centre = float(np.median(values))
    return centre, float(1.4826 * np.median(np.abs(values - centre)))


def cluster_count(mask):
    return int(ndimage.label(mask, structure=np.ones((3, 3)))[1])


def find_cues(kelvin, valid, land, transform, settings):
    """Return the anomaly raster, statistics and cue records in pixel space."""
    pixel_m = abs(transform.a)
    base = background(kelvin, valid, settings)
    anomaly = np.where(valid & np.isfinite(base), kelvin - base, np.nan)
    centre, sigma = robust_sigma(anomaly)
    threshold = max(settings["anomaly_sigma"] * sigma, settings["min_anomaly_k"])
    # Distance to the nearest land pixel; nodata outside the footprint is not land.
    coast_m = ndimage.distance_transform_edt(~land) * pixel_m if land.any() else np.full(kelvin.shape, np.inf)
    offshore = coast_m >= settings["coast_buffer_m"]
    excess = np.nan_to_num(anomaly - centre, nan=0.0)
    hot = (excess > threshold) & offshore
    labels, count = ndimage.label(hot, structure=np.ones((3, 3)))
    wake_px = max(1, int(round(settings["wake_radius_m"] / pixel_m)))
    cues, rejected = [], {"too_small": 0, "too_large": 0}
    for index, region in enumerate(ndimage.find_objects(labels), start=1):
        member = labels[region] == index
        pixels = int(member.sum())
        if pixels < settings["min_cluster_px"]:
            rejected["too_small"] += 1
            continue
        if pixels > settings["max_cluster_px"]:
            rejected["too_large"] += 1
            continue
        values = np.where(member, excess[region], 0.0)
        rows, cols = np.nonzero(member)
        weights = values[rows, cols]
        row = region[0].start + float(np.average(rows, weights=weights))
        col = region[1].start + float(np.average(cols, weights=weights))
        peak_index = int(np.argmax(weights))
        peak_row, peak_col = region[0].start + rows[peak_index], region[1].start + cols[peak_index]
        window = anomaly[max(0, peak_row - wake_px):peak_row + wake_px + 1,
                         max(0, peak_col - wake_px):peak_col + wake_px + 1] - centre
        coldest = float(np.nanmin(window)) if np.isfinite(window).any() else None
        extent = max(region[0].stop - region[0].start, region[1].stop - region[1].start) * pixel_m
        cues.append(dict(row=row, col=col, pixels=pixels, extent_m=extent,
                         peak_anomaly_k=float(weights[peak_index]),
                         peak_sigma=float(weights[peak_index] / sigma) if sigma > 0 else None,
                         lst_c=float(kelvin[peak_row, peak_col] - 273.15),
                         coast_distance_m=float(coast_m[peak_row, peak_col]),
                         coldest_nearby_k=coldest,
                         wake_hint=bool(coldest is not None and coldest <= -settings["wake_min_k"])))
    texture = {f"{k}_sigma_clusters": cluster_count((excess > k * sigma) & offshore & valid)
               for k in (3, 4, 5)} if sigma > 0 else {}
    stats = dict(anomaly_median_k=centre, robust_sigma_k=sigma, threshold_k=threshold,
                 hot_clusters_before_size_filter=int(count), rejected=rejected,
                 sea_texture_without_floor=texture)
    return anomaly, stats, sorted(cues, key=lambda cue: -cue["peak_anomaly_k"])


# ---------------------------------------------------------------- outputs

def colour_anomaly(anomaly, land, display_range):
    """RGBA: diverging blue-white-red for sea anomaly, grey land, transparent nodata."""
    low, high = display_range
    scaled = np.clip((np.nan_to_num(anomaly, nan=0.0) - low) / (high - low), 0, 1)
    red = np.where(scaled > .5, 1.0, scaled * 2)
    blue = np.where(scaled < .5, 1.0, (1 - scaled) * 2)
    green = 1 - np.abs(scaled - .5) * 2
    rgba = np.stack([red, green * 0.95 + 0.05 * red, blue, np.ones_like(red)], -1)
    rgba[land] = (0.62, 0.62, 0.60, 1.0)
    rgba[~np.isfinite(anomaly) & ~land] = (0, 0, 0, 0)
    return (rgba * 255).astype(np.uint8)


def write_quicklook(path, anomaly, land, cues, settings, title):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    rgba = colour_anomaly(anomaly, land, settings["display_range_k"])
    height, width = anomaly.shape
    scale = min(1.0, settings["quicklook_max_px"] / max(height, width))
    figure, axis = plt.subplots(figsize=(width * scale / 100 + 0.4, height * scale / 100 + 0.8), dpi=100)
    axis.set_facecolor("#111111")
    axis.imshow(rgba, interpolation="nearest")
    for number, cue in enumerate(cues, start=1):
        axis.add_patch(plt.Circle((cue["col"], cue["row"]), 12, fill=False, color="#ffcc00", lw=1.5))
        axis.annotate(str(number), (cue["col"] + 14, cue["row"]), color="#ffcc00", fontsize=8)
    low, high = settings["display_range_k"]
    axis.set_title(f"{title}\nanomaly vs local sea, blue {low:+.1f} K … red {high:+.1f} K; grey land; circles = cues",
                   fontsize=8)
    axis.set_xticks([]), axis.set_yticks([])
    figure.tight_layout()
    figure.savefig(path)
    plt.close(figure)


def write_overlay(directory, anomaly, land, source, settings):
    """Reproject the coloured anomaly to EPSG:4326 so a Leaflet overlay lines up."""
    from PIL import Image
    rgba = colour_anomaly(anomaly, land, settings["display_range_k"])
    height, width = anomaly.shape
    dst_crs = "EPSG:4326"
    transform, dst_w, dst_h = calculate_default_transform(source.crs, dst_crs, width, height, *source.bounds)
    out = np.zeros((4, dst_h, dst_w), np.uint8)
    for band in range(4):
        reproject(rgba[..., band], out[band], src_transform=source.transform, src_crs=source.crs,
                  dst_transform=transform, dst_crs=dst_crs, resampling=Resampling.nearest)
    Image.fromarray(np.moveaxis(out, 0, -1), "RGBA").save(directory / "thermal_overlay.png", optimize=True)
    west, north = transform * (0, 0)
    east, south = transform * (dst_w, dst_h)
    return [[south, west], [north, east]]


def write_anomaly(path, anomaly, profile):
    profile = dict(profile, driver="GTiff", dtype="float32", count=1, nodata=np.nan,
                   compress="deflate", predictor=3, tiled=False)
    profile.pop("blockxsize", None), profile.pop("blockysize", None)
    with rasterio.open(path, "w", **profile) as target:
        target.write(anomaly.astype(np.float32), 1)


def analyse(directory, data_dir=None, config=ROOT / "config.yaml", name=None):
    started = time.monotonic()
    settings = load_config(config)
    directory = Path(directory)
    files = product_files(directory)
    metadata = json.loads(files["metadata"].read_text()) if files["metadata"] else None
    simulation = json.loads(files["simulation"].read_text()) if files["simulation"] else None
    simulated = bool(simulation and simulation.get("simulated"))
    product = name or directory.name
    if simulated and not product.startswith("SIMULATED_"):
        raise ValueError("simulated products must keep the SIMULATED_ prefix")
    acquired, time_source = acquisition_time(directory, metadata)
    with rasterio.open(files["lst"]) as source, rasterio.open(files["mask"]) as masks:
        if (source.width, source.height) != (masks.width, masks.height) or source.transform != masks.transform:
            raise ValueError("LST and mask grids differ")
        if source.crs is None or not source.crs.is_projected:
            raise ValueError("LST must be in a projected (metre) CRS")
        raw = source.read(1)
        mask = masks.read()
        valid = valid_sea(raw, mask, settings["min_sea_c"])
        frozen = valid_sea(raw, mask) & ~valid
        land = (mask[3] == 0)
        kelvin = raw.astype(np.float64) / 100.0
        anomaly, stats, cues = find_cues(kelvin, valid, land, source.transform, settings)
        xs, ys = rasterio.transform.xy(source.transform, [c["row"] for c in cues], [c["col"] for c in cues],
                                       offset="center") if cues else ([], [])
        lons, lats = warp_transform(source.crs, "EPSG:4326", list(xs), list(ys)) if cues else ([], [])
        west, south, east, north = transform_bounds(source.crs, "EPSG:4326", *source.bounds)
        centre_lat, centre_lon = (south + north) / 2, (west + east) / 2
        if metadata and "geometric" in metadata:
            sun = metadata["geometric"].get("solar_angles", {}).get("view:sun_elevation")
            sun_source = "metadata view:sun_elevation"
        else:
            sun, sun_source = None, None
        if sun is None:
            sun, sun_source = solar_elevation(acquired, centre_lat, centre_lon), "computed (NOAA approximation)"
        directory_out = (data_root() if data_dir is None else Path(data_dir)) / settings["output_dir"] / product
        directory_out.mkdir(parents=True, exist_ok=True)
        write_anomaly(directory_out / "thermal_anomaly.tif", anomaly, source.profile)
        bounds = write_overlay(directory_out, anomaly, land, source, settings)
        status = "SIMULATED cue (demo, not evidence)" if simulated else "thermal cue, unverified"
        features = []
        for number, (cue, lon, lat) in enumerate(zip(cues, lons, lats), start=1):
            props = {key: (round(value, 3) if isinstance(value, float) else value)
                     for key, value in cue.items() if key not in ("row", "col")}
            props.update(id=f"thermal-{number:06d}", product=product, acquisition_time=acquired.isoformat(),
                         source="constellr LSTprecision 30 m", status=status, simulated=simulated,
                         lon=round(lon, 6), lat=round(lat, 6), pixel=[round(cue["col"], 2), round(cue["row"], 2)])
            features.append(dict(type="Feature", id=props["id"], properties=props,
                                 geometry=dict(type="Point", coordinates=[round(lon, 6), round(lat, 6)])))
        collection = dict(type="FeatureCollection", product=product, acquisition_time=acquired.isoformat(),
                          simulated=simulated, features=features)
        (directory_out / "thermal.geojson").write_text(json.dumps(collection, indent=1, allow_nan=False))
        title = ("SIMULATED · " if simulated else "") + f"{product} · {acquired:%Y-%m-%d %H:%M} UTC · {len(cues)} cues"
        write_quicklook(directory_out / "thermal.png", anomaly, land, cues, settings, title)
        n = raw.size
        summary = dict(
            product=product, simulated=simulated, simulation=simulation,
            acquisition_time=acquired.isoformat(), acquisition_time_source=time_source,
            sun_elevation_deg=round(float(sun), 2), sun_elevation_source=sun_source,
            day_or_night="day" if sun > 0 else "night",
            crs=str(source.crs), pixel_size_m=abs(source.transform.a), width=source.width, height=source.height,
            bounds_wgs84=[west, south, east, north], overlay_bounds=bounds,
            fractions=dict(nodata=float((raw == LST_NODATA).mean()), static_water=float((mask[3] == 1).mean()),
                           cloud=float(np.isin(mask[0], (1, 2, 3)).mean()), frozen_sea=float(frozen.sum() / n),
                           valid_sea=float(valid.sum() / n)),
            water_lst_c=dict(zip(("p1", "p50", "p99"), (np.percentile(kelvin[valid], (1, 50, 99)) - 273.15).round(2).tolist()))
            if valid.any() else None,
            cues=len(cues), wake_hints=sum(c["wake_hint"] for c in cues), **stats,
            thresholds={key: settings[key] for key in ("anomaly_sigma", "min_anomaly_k", "coast_buffer_m",
                                                       "min_cluster_px", "max_cluster_px", "block_px",
                                                       "wake_radius_m", "wake_min_k")},
            rule=("cue = 8-connected cluster of valid sea pixels >= coast_buffer_m from land whose anomaly over the "
                  "median of 3x3 block medians exceeds max(anomaly_sigma x MAD sigma, min_anomaly_k); "
                  "size within [min_cluster_px, max_cluster_px]"),
            caveat=("Simulated coincident pass: ship heat injected into real sea texture; not evidence."
                    if simulated else
                    "Mostly frozen sea (sea ice): only open-water pixels are searched; cues are not confirmed vessels."
                    if frozen.sum() > valid.sum() else
                    "Single constellr sample pass; no coincident AIS or radar, so cues are not confirmed vessels."),
            inputs=dict(lst=files["lst"].name, mask=files["mask"].name,
                        metadata=files["metadata"].name if files["metadata"] else None),
            outputs=list(OUTPUTS), runtime_seconds=round(time.monotonic() - started, 2))
    (directory_out / "thermal.summary.json").write_text(json.dumps(summary, indent=1, allow_nan=False))
    return summary


def product_dirs(root):
    found = set()
    for pattern in ("**/lst.tif*", "**/*_LST.tif*"):
        found.update(path.parent for path in Path(root).glob(pattern))
    return sorted(found)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", action="append", type=Path, default=[], help="constellr product folder")
    parser.add_argument("--all", type=Path, help="process every product folder under this root")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    inputs = list(args.input) + (product_dirs(args.all) if args.all else [])
    if not inputs:
        parser.error("give --input PRODUCT_DIR or --all ROOT")
    try:
        for directory in inputs:
            summary = analyse(directory, config=args.config)
            print(json.dumps({key: summary[key] for key in ("product", "simulated", "day_or_night", "cues",
                                                            "robust_sigma_k", "threshold_k")}))
    except (ValueError, OSError, KeyError, rasterio.errors.RasterioError) as error:
        parser.exit(1, f"thermal: {error}\n")


if __name__ == "__main__":
    main()
