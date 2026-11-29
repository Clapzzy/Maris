"""Draft analyst alerts from precomputed risk; never send messages."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import tempfile
import time
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image, ImageDraw
from pyproj import Geod
import rasterio
from rasterio.enums import Resampling
from rasterio.windows import from_bounds
import yaml

from maris.preprocess import ROOT, scene_metadata, validate_input, png_metadata
from maris.risk import ais_properties, number, read_collection, utc_time, validate_provenance

GEOD = Geod(ellps="WGS84")
LEVELS = ("low", "medium", "high")
CATEGORIES = {"no_ais_coverage": "Unverified (no AIS coverage)", "dark": "Dark vessel", "suspected_spoofing": "Suspected spoofing",
              "matched": "Matched vessel", "ais_only_small": "AIS-only small vessel",
              "ais_only": "AIS-only vessel", "port": "Vessel near port",
              "unmatched_radar": "Unmatched radar vessel"}


def load_config(path=ROOT / "config.yaml"):
    config = yaml.safe_load(Path(path).read_text())
    settings = config["alerts"]
    for key in ("chip_size_m", "scale_bar_m", "marker_box_m", "chip_size_px", "gdal_cache_mb"):
        value = settings[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"invalid alerts.{key}")
    for key in ("chip_size_px", "gdal_cache_mb"):
        if type(settings[key]) is not int:
            raise ValueError(f"alerts.{key} must be an integer")
    if not 128 <= settings["chip_size_px"] <= 2048:
        raise ValueError("alerts.chip_size_px must be between 128 and 2048")
    if any(settings[key] >= settings["chip_size_m"] for key in ("scale_bar_m", "marker_box_m")):
        raise ValueError("bar and marker must fit in the chip")
    low, high = settings["vv_db_range"]
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in (low, high)) or low >= high:
        raise ValueError("invalid alerts.vv_db_range")
    radius = config["match"]["max_distance_m"]
    if type(radius) not in (int, float) or not math.isfinite(radius) or radius <= 0:
        raise ValueError("invalid match.max_distance_m")
    return config


def degrees_minutes(value, latitude=False):
    """Degrees and decimal minutes, carrying rounded minutes into degrees."""
    limit = 90 if latitude else 180
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > limit:
        raise ValueError("invalid coordinate")
    hundredths = round(abs(value) * 60 * 100)
    degrees, minutes = divmod(hundredths, 6000)
    hemisphere = ("S" if value < 0 else "N") if latitude else ("W" if value < 0 else "E")
    return f"{degrees:0{2 if latitude else 3}d}°{minutes / 100:05.2f}′{hemisphere}"


def single_line(value, name):
    if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n"):
        raise ValueError(f"{name} must be nonempty single-line text")
    return value


def draft_text(record, match_radius_m):
    instant = utc_time(record["acquisition_time"])
    sofia = instant.astimezone(ZoneInfo("Europe/Sofia"))
    length = f" ~{round(record['length_m'])} m" if record["length_m"] is not None else " (length unknown)"
    distance = record["nearest_infrastructure_distance_m"]
    if distance is None:
        proximity = ", infrastructure distance unavailable"
    else:
        proximity = (f", {distance / 1000:.1f} km from {record['nearest_infrastructure_name']} "
                     f"{record['nearest_infrastructure_kind'] or 'infrastructure'}")
    category = record["category"]
    if category == "dark":
        next_check = (f"No AIS within {match_radius_m / 1000:g} km at scene time; "
                      "check patrol/VTS and AIS coverage.")
    elif category == "no_ais_coverage":
        next_check = "No AIS reception here at this time; verify with patrol/VTS or another pass."
    elif category == "suspected_spoofing":
        next_check = "AIS/radar position disagreement; compare timestamps and nearby radar returns with VTS."
    elif category in {"ais_only", "ais_only_small"}:
        next_check = "AIS position only; check radar visibility, timestamps and VTS."
    else:
        next_check = "Compare radar/AIS timestamps, track and infrastructure position with patrol/VTS."
    position_source = "AIS; radar unconfirmed" if record["position_source"] == "ais" else "radar"
    lines = [f"{CATEGORIES[category]}{length}{proximity} — candidate for review",
             f"Time: {instant:%Y-%m-%d %H:%M:%S} UTC; {sofia:%Y-%m-%d %H:%M:%S %Z} (Sofia)",
             f"Position ({position_source}): {degrees_minutes(record['lat'], True)}, {degrees_minutes(record['lon'])}",
             record["reasons"],
             f"Next: {next_check}",
             f"Provenance: Sentinel-1 {record['scene_id']}; {record['detector']}; AIS source: {record['ais_source']}."]
    if record["nearest_infrastructure_placeholder"]:
        lines.append("Infrastructure is placeholder context; verify its location before review.")
    return "\n".join(lines) + "\n"


def build_records(document, scene, min_level="MEDIUM", match_radius_m=None):
    """Copy risk evidence verbatim; descending points, ascending distance, then ID."""
    metadata = scene_metadata(scene)
    if match_radius_m is None:
        match_radius_m = load_config()["match"]["max_distance_m"]
    validate_provenance(document, metadata, "risk.geojson")
    minimum = str(min_level).lower()
    if minimum not in LEVELS:
        raise ValueError("min-level must be LOW, MEDIUM or HIGH")
    if not math.isfinite(match_radius_m) or match_radius_m <= 0:
        raise ValueError("invalid AIS match radius")
    records, seen = [], set()
    for feature in document["features"]:
        props = feature["properties"]
        validate_provenance(props, metadata, "risk ship")
        ident = feature.get("id", props.get("id", props.get("detection_id")))
        if not isinstance(ident, str) or not ident or ident in seen:
            raise ValueError("risk ships need unique nonempty string IDs")
        seen.add(ident)
        level, points = props["level"], props["points"]
        if level not in LEVELS or type(points) is not int or points < 0:
            raise ValueError("invalid risk level or points")
        if LEVELS.index(level) < LEVELS.index(minimum):
            continue
        geometry = feature["geometry"]
        if geometry["type"] != "Point" or len(geometry["coordinates"]) != 2:
            raise ValueError("risk ships must use WGS84 Point geometry")
        lon, lat = geometry["coordinates"]
        degrees_minutes(lon)
        degrees_minutes(lat, True)
        category = props["category"]
        if category not in CATEGORIES:
            raise ValueError("unknown risk category")
        ais = ais_properties(props)
        length = number(props.get("length_m"), "radar length")
        if length is None:
            length = number(ais.get("length"), "AIS length")
        distance = number(props.get("nearest_infrastructure_distance_m"), "infrastructure distance")
        name = props.get("nearest_infrastructure_name")
        kind = props.get("nearest_infrastructure_kind")
        if distance is not None:
            single_line(name, "infrastructure name")
        if kind not in (None, "cable", "pipeline"):
            raise ValueError("invalid infrastructure kind")
        position_source = "ais" if props.get("source") == "ais" else "radar"
        method = props.get("method")
        detector = (str(method).upper() if method else "detector not recorded")
        if position_source == "ais":
            detector = "no radar match at AIS position"
        ais_source = props.get("ais_source") or ais.get("ais_source") or (
            "aisstream.io (Maris logger)" if props.get("mmsi") else "not recorded")
        single_line(ais_source, "AIS source")
        single_line(detector, "detector")
        records.append(dict(id=ident, level=level, points=points,
            reasons=single_line(props["reasons"], "risk reasons"), lon=lon, lat=lat,
            nearest_infrastructure_name=name, nearest_infrastructure_kind=kind,
            nearest_infrastructure_distance_m=distance,
            nearest_infrastructure_source=props.get("nearest_infrastructure_source"),
            nearest_infrastructure_placeholder=bool(props.get("nearest_infrastructure_placeholder")),
            category=category, mmsi=props.get("mmsi"), length_m=length,
            position_source=position_source, detector=detector, ais_source=ais_source, **metadata))
    records.sort(key=lambda r: (-r["points"], r["nearest_infrastructure_distance_m"]
                               if r["nearest_infrastructure_distance_m"] is not None else math.inf, r["id"]))
    for rank, record in enumerate(records, 1):
        record.update(rank=rank, chip=f"alerts/chip_{rank}.png", alert=f"alerts/alert_{rank}.md")
        record["text"] = draft_text(record, match_radius_m)
    return records


def chip_bounds(lon, lat, size_m):
    """WGS84 bounds spanning size_m on geodesics through the ship centre."""
    west = GEOD.fwd(lon, lat, 270, size_m / 2)[0]
    east = GEOD.fwd(lon, lat, 90, size_m / 2)[0]
    north = GEOD.fwd(lon, lat, 0, size_m / 2)[1]
    south = GEOD.fwd(lon, lat, 180, size_m / 2)[1]
    if not west < lon < east or not south < lat < north:
        raise ValueError("chip crosses antimeridian or pole")
    return west, south, east, north


def write_chip(path, source, record, settings):
    """Read only a 1 km VV window; never materialise the multi-GB source."""
    metadata = scene_metadata(record["scene_id"])
    validate_input(source, metadata)
    tags = source.tags()
    if not any(tags.get(key) for key in ("scene_id", "product_name")) or not any(
            tags.get(key) for key in ("acquisition_time", "acquisition_time_utc")):
        raise ValueError("sigma0.tif needs product identity and acquisition time tags")
    if tags.get("units") not in (None, "linear", "linear sigma0"):
        raise ValueError("sigma0.tif must contain linear power")
    if source.transform.b or source.transform.d or source.transform.a <= 0 or source.transform.e >= 0:
        raise ValueError("sigma0 grid must be north-up")
    lon, lat = record["lon"], record["lat"]
    bounds = chip_bounds(lon, lat, settings["chip_size_m"])
    west, south, east, north = bounds
    window = from_bounds(*bounds, transform=source.transform)
    pixels = settings["chip_size_px"]
    power = source.read(1, window=window, boundless=True, fill_value=float("nan"),
                        out_shape=(pixels, pixels), resampling=Resampling.nearest)
    valid = np.isfinite(power) & (power > 0)
    low, high = settings["vv_db_range"]
    db = 10 * np.log10(np.where(valid, power, 1).astype("float64"))
    gray = np.where(valid, np.rint(np.clip((db - low) / (high - low), 0, 1) * 255), 0).astype("uint8")
    image = Image.fromarray(gray).convert("RGB")
    draw = ImageDraw.Draw(image)

    def pixel(x, y):
        return (x - west) / (east - west) * pixels, (north - y) / (north - south) * pixels

    marker = chip_bounds(lon, lat, settings["marker_box_m"])
    left, top = pixel(marker[0], marker[3])
    right, bottom = pixel(marker[2], marker[1])
    draw.rectangle((left, top, right, bottom), outline="#ffcc00", width=2)
    # Put the scale on the image's latitude, so it stays 200 m at scene edges.
    bar_x, bar_y = pixels * .1, pixels * .9
    bar_lat = north - bar_y / pixels * (north - south)
    bar_lon = west + bar_x / pixels * (east - west)
    end_lon = GEOD.fwd(bar_lon, bar_lat, 90, settings["scale_bar_m"])[0]
    bar_end_x = (end_lon - west) / (east - west) * pixels
    if bar_end_x >= pixels:
        raise ValueError("scale bar does not fit in chip")
    draw.line((bar_x, bar_y, bar_end_x, bar_y), fill="white", width=3)
    for x in (bar_x, bar_end_x):
        draw.line((x, bar_y - 4, x, bar_y + 4), fill="white", width=2)
    draw.text((bar_x, bar_y - 18), f"{settings['scale_bar_m']:g} m", fill="white", stroke_width=1, stroke_fill="black")
    label = "VV sigma0 (dB)" if np.any(valid) else "No radar data at this position"
    draw.text((6, 6), label, fill="white", stroke_width=1, stroke_fill="black")
    details = dict(bounds_wgs84=list(bounds), source_window={
        "col_off": window.col_off, "row_off": window.row_off,
        "width": window.width, "height": window.height},
        centre_wgs84=[lon, lat], chip_size_m=settings["chip_size_m"],
        scale_bar_m=settings["scale_bar_m"], scale_bar_pixels=[bar_x, bar_y, bar_end_x, bar_y],
        marker_box_pixels=[left, top, right, bottom],
        valid_fraction=float(np.count_nonzero(valid) / valid.size),
        vv_db_range=[low, high], source="sigma0.tif band 1 (linear VV); 10*log10(power)",
        padding="black for unavailable/nonpositive radar data", resampling="nearest")
    info = dict(metadata, product_name=metadata["scene_id"], ship_id=record["id"],
                position_source=record["position_source"], chip=json.dumps(details, allow_nan=False))
    image.save(path, pnginfo=png_metadata(info))
    return details


def publish(stage, run):
    """Exclusive directory creation and no-clobber links; roll back our outputs."""
    destination = run / "alerts"
    destination.mkdir()  # Fails even for an existing empty directory or symlink.
    linked = []
    try:
        for path in sorted(stage.iterdir()):
            target = destination / path.name
            os.link(path, target)
            linked.append(target)
        target = run / "alerts.summary.json"
        os.link(stage / "alerts.summary.json", target)
        linked.append(target)
    except OSError:
        for path in reversed(linked):
            path.unlink()
        # A concurrent writer's own file must remain untouched.
        try:
            destination.rmdir()
        except OSError:
            pass
        raise


def alerts(scene, data_dir, min_level="MEDIUM", config_path=ROOT / "config.yaml"):
    started = time.perf_counter()
    metadata = scene_metadata(scene)
    run = Path(data_dir) / "runs" / metadata["scene_id"]
    for path in (run / "alerts", run / "alerts.summary.json"):
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"refusing to overwrite {path}")
    config = load_config(config_path)
    settings = config["alerts"]
    source_path = run / "risk.geojson"
    document = read_collection(source_path)
    records = build_records(document, metadata["scene_id"], min_level, config["match"]["max_distance_m"])
    inputs = [str(source_path)]
    output_files = ["alerts/alerts.json", "alerts/alerts.summary.json", "alerts.summary.json"]
    for record in records:
        output_files.extend([record["alert"], record["chip"]])
    warnings = []
    with tempfile.TemporaryDirectory(prefix=".alerts-", dir=run) as temporary, ExitStack() as stack:
        stage = Path(temporary)
        if records:
            raster_path = run / "sigma0.tif"
            inputs.append(str(raster_path))
            stack.enter_context(rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2))
            source = stack.enter_context(rasterio.open(raster_path))
            for record in records:
                details = write_chip(stage / Path(record["chip"]).name, source, record, settings)
                record["chip_details"] = details
                if details["valid_fraction"] < 1:
                    warnings.append(f"{record['id']}: chip contains unavailable radar pixels "
                                    f"({details['valid_fraction']:.1%} valid)")
                (stage / Path(record["alert"]).name).write_text(record["text"], encoding="utf-8")
        message = (f"Drafted {len(records)} candidates for review." if records else
                   f"No ships at or above {str(min_level).upper()}; wrote empty alerts.json.")
        summary = dict(metadata, product_name=metadata["scene_id"], step="alerts", count=len(records),
            input_count=len(document["features"]),
            counts_by_level={level: sum(r["level"] == level for r in records) for level in LEVELS},
            input_counts_by_level={level: sum(f["properties"]["level"] == level
                                            for f in document["features"]) for level in LEVELS},
            thresholds=dict(min_level=str(min_level).upper(), ais_match_radius_m=config["match"]["max_distance_m"],
                            **settings),
            config_file=str(Path(config_path).resolve()), input_files=inputs, output_files=output_files,
            ranking="points descending; infrastructure distance ascending (unknown last); ID ascending",
            chip_rule="WGS84 geodesics through centre; bounded VV window, nearest resampling; black missing data",
            length_rule="radar length_m, then nested matched AIS length or AIS-only length; null if unknown",
            warnings=warnings, message=message, runtime_seconds=time.perf_counter() - started)
        (stage / "alerts.json").write_text(json.dumps(records, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                                           encoding="utf-8")
        (stage / "alerts.summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                                                   encoding="utf-8")
        publish(stage, run)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--min-level", type=str.upper, choices=[level.upper() for level in LEVELS], default="MEDIUM")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        summary = alerts(args.scene, os.environ["MARIS_DATA"], args.min_level, args.config)
    except (OSError, ValueError, KeyError, TypeError, rasterio.errors.RasterioError) as error:
        parser.exit(1, f"alerts: {error}\n")
    print(json.dumps(summary, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
