"""Simulate a constellr pass coincident with a radar pass. Investor demo, NOT evidence.

We have no constellr image taken at the same time as a Sentinel-1 pass. This tool
shows what one would look like: it keeps the real sea-temperature texture of a
constellr sample scene, clips its own warm spots below the detection floor, and
injects heat for each ship: a warm hull if its engine runs (AIS speed, or a seeded
assumption) plus a cool trail behind it along its course.

    python -m maris.thermal_sim --background PRODUCT_DIR --ships scenario.geojson [--time ISO]
    python -m maris.thermal_sim --background PRODUCT_DIR --scene S1_PRODUCT

Writes $MARIS_DATA/<thermal_sim.output_dir>/SIMULATED_<name>_<time>/ with lst.tiff,
scl_mask_30m.tiff, truth.geojson and sim.summary.json ("simulated": true). Then run
maris.thermal --input on that folder and maris.fuse on the result.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import shutil

import numpy as np
import rasterio
from rasterio.warp import transform as warp_transform
import yaml

from maris import thermal
from maris.fuse import parse_time
from maris.scene_id import ROOT, canonical, data_root, interval, run_dir


def load_config(path=ROOT / "config.yaml"):
    with Path(path).open() as source:
        config = yaml.safe_load(source)
    settings = config["thermal_sim"]
    for key, value in settings.items():
        if key != "output_dir" and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError(f"invalid thermal_sim.{key}")
    if not 0 <= settings["assumed_running_fraction"] <= 1:
        raise ValueError("thermal_sim.assumed_running_fraction must be within [0, 1]")
    return settings, thermal.load_config(path)


def ais_fields(props):
    """Matched radar ships keep AIS under `ais`; scenario files put sog/cog at top level."""
    nested = props.get("ais") if isinstance(props.get("ais"), dict) else {}
    pick = lambda key: props.get(key) if props.get(key) is not None else nested.get(key)
    return pick("sog"), pick("cog")


def engine_state(props, ship_id, settings):
    explicit = props.get("engine")
    if explicit in ("running", "off"):
        return explicit, "scenario"
    sog, _ = ais_fields(props)
    if isinstance(sog, (int, float)) and math.isfinite(sog):
        return ("running" if sog >= settings["running_min_sog_knots"] else "off"), "AIS sog"
    digest = hashlib.sha256(f"{settings['seed']}:{ship_id}".encode()).digest()
    draw = int.from_bytes(digest[:8], "big") / 2 ** 64
    return ("running" if draw < settings["assumed_running_fraction"] else "off"), "assumed (seeded)"


def peak_heat(state, length, settings):
    if state != "running":
        return float(settings["idle_k"])
    return float(min(settings["running_max_k"],
                     settings["running_base_k"] + settings["running_per_100m_k"] * length / 100))


def add_ship(field, transform, x, y, peak, sigma_m, course, settings):
    """Add a Gaussian hull and, with a known course, a cool fading wake behind it."""
    pixel = abs(transform.a)
    height, width = field.shape
    reach_m = max(4 * sigma_m, settings["wake_length_m"] + 4 * settings["wake_sigma_m"] if course is not None else 0)
    col0, row0 = ~transform * (x, y)
    reach = int(math.ceil(reach_m / pixel)) + 1
    r0, r1 = max(0, int(row0) - reach), min(height, int(row0) + reach + 1)
    c0, c1 = max(0, int(col0) - reach), min(width, int(col0) + reach + 1)
    if r0 >= r1 or c0 >= c1:
        return
    rows, cols = np.mgrid[r0:r1, c0:c1]
    px = transform.c + (cols + 0.5) * transform.a
    py = transform.f + (rows + 0.5) * transform.e
    dx, dy = px - x, py - y
    field[r0:r1, c0:c1] += peak * np.exp(-(dx ** 2 + dy ** 2) / (2 * sigma_m ** 2))
    if course is not None:
        east, north = math.sin(math.radians(course)), math.cos(math.radians(course))
        behind = -(dx * east + dy * north)          # metres astern
        across = dx * north - dy * east
        length = settings["wake_length_m"]
        fade = np.clip(1 - behind / length, 0, 1) * (behind > sigma_m)
        field[r0:r1, c0:c1] += settings["wake_k"] * fade * np.exp(-across ** 2 / (2 * settings["wake_sigma_m"] ** 2))


def load_scenario(scene=None, ships=None, when=None, data_dir=None):
    if scene:
        scene = canonical(scene)
        run = run_dir(scene, data_dir)
        path = next((run / name for name in ("risk.geojson", "match.geojson", "detect.geojson")
                     if (run / name).is_file()), None)
        if path is None:
            raise ValueError(f"{run}: no risk, match or detect GeoJSON")
        collection, label, when = json.loads(path.read_text()), scene, when or interval(scene)[0]
        source = f"{scene}/{path.name}"
    else:
        path = Path(ships)
        collection, label, source = json.loads(path.read_text()), path.stem, path.name
        when = when or (parse_time(collection["acquisition_time"]) if collection.get("acquisition_time") else None)
        if when is None:
            raise ValueError("scenario needs acquisition_time (or pass --time)")
    features = [f for f in collection["features"] if f.get("geometry", {}).get("type") == "Point"
                and (f.get("properties") or {}).get("source") != "ais"]
    return features, when, re.sub(r"[^A-Za-z0-9-]+", "-", label)[:40], source


def simulate(background_dir, ships, when, label, ships_source, data_dir=None, config=ROOT / "config.yaml"):
    settings, thermal_settings = load_config(config)
    files = thermal.product_files(background_dir)
    root = data_root() if data_dir is None else Path(data_dir)
    name = f"SIMULATED_{label}_{when:%Y%m%dT%H%M%S}"
    out = root / settings["output_dir"] / name
    out.mkdir(parents=True, exist_ok=True)
    with rasterio.open(files["lst"]) as source, rasterio.open(files["mask"]) as masks:
        raw, mask, profile, transform, crs = source.read(1), masks.read(), source.profile, source.transform, source.crs
    valid = thermal.valid_sea(raw, mask, thermal_settings["min_sea_c"])
    kelvin = raw.astype(np.float64) / 100
    base = thermal.background(kelvin, valid, thermal_settings)
    sea = valid & np.isfinite(base)
    clip = settings["texture_clip_k"]
    field = np.where(sea, base + np.clip(kelvin - base, -clip, clip), kelvin)
    heat = np.zeros_like(field)
    lons = [f["geometry"]["coordinates"][0] for f in ships]
    lats = [f["geometry"]["coordinates"][1] for f in ships]
    xs, ys = warp_transform("EPSG:4326", crs, lons, lats) if ships else ([], [])
    truth, dropped = [], {"outside_footprint": 0, "not_clear_sea": 0}
    for index, (feature, x, y) in enumerate(zip(ships, xs, ys)):
        props = feature.get("properties") or {}
        ship_id = str(feature.get("id") or props.get("id") or f"ship-{index:06d}")
        col, row = ~transform * (x, y)
        if not (0 <= row < raw.shape[0] and 0 <= col < raw.shape[1]):
            dropped["outside_footprint"] += 1
            continue
        if not sea[int(row), int(col)]:
            dropped["not_clear_sea"] += 1
            continue
        length = props.get("length_m") if isinstance(props.get("length_m"), (int, float)) else settings["default_length_m"]
        state, state_source = engine_state(props, ship_id, settings)
        _, cog = ais_fields(props)
        course = float(cog) if state == "running" and isinstance(cog, (int, float)) and math.isfinite(cog) else None
        peak = peak_heat(state, length, settings)
        sigma = max(settings["footprint_sigma_min_m"], settings["footprint_sigma_length_fraction"] * length)
        add_ship(heat, transform, x, y, peak, sigma, course, settings)
        truth.append(dict(type="Feature", id=ship_id, geometry=feature["geometry"], properties=dict(
            id=ship_id, simulated=True, category=props.get("category"), length_m=length,
            sar_detected=props.get("sar_detected", True) is not False, engine=state, engine_source=state_source,
            course_deg=course, injected_peak_k=round(peak, 3), footprint_sigma_m=round(sigma, 1))))
    field = np.where(sea, field + heat, field)
    lst = np.where(raw == thermal.LST_NODATA, thermal.LST_NODATA,
                   np.clip(np.round(field * 100), 1, thermal.LST_NODATA - 1)).astype(np.uint16)
    with rasterio.open(out / "lst.tiff", "w", **dict(profile, dtype="uint16", nodata=thermal.LST_NODATA,
                                                      compress="deflate")) as target:
        target.write(lst, 1)
        target.update_tags(SIMULATED="true", BACKGROUND=Path(background_dir).name)
    shutil.copyfile(files["mask"], out / "scl_mask_30m.tiff")
    (out / "truth.geojson").write_text(json.dumps(dict(type="FeatureCollection", simulated=True,
                                                       acquisition_time=when.isoformat(), features=truth), indent=1))
    summary = dict(
        simulated=True, product=name, acquisition_time=when.isoformat(),
        background_product=Path(background_dir).name, ships_source=ships_source,
        ships_in=len(ships), ships_injected=len(truth), dropped=dropped,
        running=sum(t["properties"]["engine"] == "running" for t in truth),
        settings=settings,
        rule=("sea = background + clip(real anomaly, +-texture_clip_k) + Gaussian hull heat "
              "(running: base + per_100m x length, capped; off: idle_k) + fading cool wake along AIS course"),
        caveat="SIMULATED for demonstration. Real sea texture from a constellr sample; ship heat is a model, not a measurement.")
    (out / "sim.summary.json").write_text(json.dumps(summary, indent=1, allow_nan=False))
    return out, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--background", required=True, type=Path, help="real constellr product folder (sea texture)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--scene", help="official Sentinel-1 product name with a Maris run")
    group.add_argument("--ships", type=Path, help="scenario GeoJSON of ships (Points)")
    parser.add_argument("--time", help="ISO acquisition time of the simulated pass")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        when = parse_time(args.time) if args.time else None
        ships, when, label, source = load_scenario(args.scene, args.ships, when)
        out, summary = simulate(args.background, ships, when, label, source, config=args.config)
        print(json.dumps(dict(product=summary["product"], folder=str(out), injected=summary["ships_injected"],
                              dropped=summary["dropped"], running=summary["running"])))
    except (ValueError, OSError, KeyError, rasterio.errors.RasterioError) as error:
        parser.exit(1, f"thermal_sim: {error}\n")


if __name__ == "__main__":
    main()
