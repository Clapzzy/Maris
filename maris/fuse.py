"""Pair Sentinel-1 ships with constellr thermal cues, only when the passes coincide.

    python -m maris.fuse --thermal PRODUCT --scene S1_PRODUCT      # real run ships
    python -m maris.fuse --thermal PRODUCT --ships ships.geojson [--ships-time ISO]

Each radar ship gets a thermal reading: warm (heat agrees with the hull), cold (seen,
no heat), or unobserved (cloud, coast, outside the footprint). Cues without a radar
ship become thermal_only. If the two passes are further apart than
fuse.max_time_gap_minutes nothing is paired: ships move kilometres in that time.

Writes fuse.geojson and fuse.summary.json next to the thermal product's outputs.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time

import numpy as np
import rasterio
from rasterio.warp import transform as warp_transform
import yaml

from maris.scene_id import ROOT, canonical, data_root, interval, run_dir

KNOT_M_S = 1852 / 3600
NOTES = {
    "sar+thermal": "Radar hull and thermal heat agree: machinery running, likely under way or powered.",
    "sar_cold": "Seen by radar, no heat above {hot:g} K: engine off, drifting or anchored, or too small for 30 m pixels.",
    "sar_unobserved": "No thermal view here: cloud, nodata or outside the thermal footprint.",
    "thermal_only": "Heat without a radar ship: candidate for review (non-metal hull, radar miss, or false alarm).",
    "not_coincident": "Thermal pass {gap} from the radar pass; at {speed:g} kn a ship moves up to {km:.0f} km, so nothing is paired.",
}


def load_config(path=ROOT / "config.yaml"):
    with Path(path).open() as source:
        settings = yaml.safe_load(source)
    fuse, thermal = settings["fuse"], settings["thermal"]
    for key in ("max_time_gap_minutes", "match_distance_m", "max_speed_knots", "hot_min_k"):
        if type(fuse[key]) not in (int, float) or not math.isfinite(fuse[key]) or fuse[key] < 0:
            raise ValueError(f"invalid fuse.{key}")
    return fuse, thermal


def parse_time(value):
    value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("ship time must include a timezone")
    return value.astimezone(timezone.utc)


def human_gap(seconds):
    hours, rest = divmod(int(round(abs(seconds))), 3600)
    return f"{hours} h {rest // 60:02d} min" if hours else f"{rest // 60} min"


def load_ships(scene=None, ships=None, ships_time=None, data_dir=None):
    """Radar ships and their acquisition time, from a run or a GeoJSON file."""
    if scene:
        scene = canonical(scene)
        run = run_dir(scene, data_dir)
        for name in ("risk.geojson", "match.geojson", "detect.geojson"):
            if (run / name).is_file():
                path = run / name
                break
        else:
            raise ValueError(f"{run}: no risk, match or detect GeoJSON")
        when = interval(scene)[0]
        source = f"{scene}/{path.name}"
    else:
        path = Path(ships)
        source = path.name
        when = None
    collection = json.loads(path.read_text())
    if when is None:
        value = ships_time or collection.get("acquisition_time")
        if value is None:
            times = {(f.get("properties") or {}).get("acquisition_time") for f in collection["features"]} - {None}
            if len(times) != 1:
                raise ValueError("ships file needs one acquisition_time (or pass --ships-time)")
            value = times.pop()
        when = parse_time(value)
    features = [f for f in collection["features"]
                if f.get("geometry", {}).get("type") == "Point"
                and (f.get("properties") or {}).get("sar_detected", True) is not False
                and (f.get("properties") or {}).get("source") != "ais"]  # AIS-only rows are not radar ships.
    return features, when, source, bool(collection.get("simulated"))


def fuse(thermal_product, ships, ships_time, ships_source, data_dir=None, config=ROOT / "config.yaml",
         ships_simulated=False):
    started = time.monotonic()
    settings, thermal_settings = load_config(config)
    root = data_root() if data_dir is None else Path(data_dir)
    directory = root / thermal_settings["output_dir"] / thermal_product
    cues_doc = json.loads((directory / "thermal.geojson").read_text())
    thermal_summary = json.loads((directory / "thermal.summary.json").read_text())
    thermal_time = parse_time(cues_doc["acquisition_time"])
    gap = (thermal_time - ships_time).total_seconds()
    coincident = abs(gap) <= settings["max_time_gap_minutes"] * 60
    radius = settings["match_distance_m"] + settings["max_speed_knots"] * KNOT_M_S * abs(gap)
    cues = cues_doc["features"]
    out = []
    counts = dict.fromkeys(("sar+thermal", "sar_cold", "sar_unobserved", "thermal_only", "not_coincident"), 0)
    with rasterio.open(directory / "thermal_anomaly.tif") as raster:
        anomaly = raster.read(1)
        def project(features):
            if not features:
                return np.empty((0, 2))
            lon = [f["geometry"]["coordinates"][0] for f in features]
            lat = [f["geometry"]["coordinates"][1] for f in features]
            xs, ys = warp_transform("EPSG:4326", raster.crs, lon, lat)
            return np.column_stack([xs, ys])
        ship_xy, cue_xy = project(ships), project(cues)
        pixel = abs(raster.transform.a)
        reach = max(1, int(math.ceil(radius / pixel)))
        def reading(x, y):
            row, col = raster.index(x, y)
            rows = slice(max(0, row - reach), max(0, row + reach + 1))
            cols = slice(max(0, col - reach), max(0, col + reach + 1))
            window = anomaly[rows, cols]
            if not (0 <= row < raster.height and 0 <= col < raster.width) or not np.isfinite(window).any():
                return None
            return float(np.nanmax(window))
        pairs = sorted((float(np.hypot(*(ship_xy[i] - cue_xy[j]))), i, j)
                       for i in range(len(ships)) for j in range(len(cues))) if coincident else []
        ship_cue, used = {}, set()
        for distance, i, j in pairs:
            if distance <= radius and i not in ship_cue and j not in used:
                ship_cue[i] = (j, distance)
                used.add(j)
        for i, feature in enumerate(ships):
            props = dict(feature.get("properties") or {})
            if not coincident:
                category, fusion = "not_coincident", {}
            elif i in ship_cue:
                j, distance = ship_cue[i]
                cue = cues[j]["properties"]
                category = "sar+thermal"
                fusion = dict(cue_id=cue["id"], distance_m=round(distance, 1),
                              thermal_anomaly_k=cue["peak_anomaly_k"], wake_hint=cue.get("wake_hint"))
            else:
                value = reading(*ship_xy[i])
                fusion = dict(thermal_anomaly_k=None if value is None else round(value, 3))
                category = ("sar_unobserved" if value is None else
                            "sar+thermal" if value >= settings["hot_min_k"] else "sar_cold")
            counts[category] += 1
            note = NOTES[category].format(hot=settings["hot_min_k"], gap=human_gap(gap),
                                          speed=settings["max_speed_knots"],
                                          km=settings["max_speed_knots"] * KNOT_M_S * abs(gap) / 1000)
            props["fusion"] = dict(category=category, note=note, **fusion)
            out.append(dict(type="Feature", id=feature.get("id") or props.get("id"),
                            geometry=feature["geometry"], properties=props))
        if coincident:
            for j, cue in enumerate(cues):
                if j in used:
                    continue
                props = dict(cue["properties"])
                props["fusion"] = dict(category="thermal_only", note=NOTES["thermal_only"],
                                       thermal_anomaly_k=props.get("peak_anomaly_k"))
                counts["thermal_only"] += 1
                out.append(dict(type="Feature", id=cue["id"], geometry=cue["geometry"], properties=props))
    simulated = bool(thermal_summary.get("simulated") or ships_simulated)
    collection = dict(type="FeatureCollection", thermal_product=thermal_product, ships_source=ships_source,
                      simulated=simulated, features=out)
    (directory / "fuse.geojson").write_text(json.dumps(collection, indent=1, allow_nan=False))
    summary = dict(
        thermal_product=thermal_product, ships_source=ships_source, simulated=simulated,
        thermal_time=thermal_time.isoformat(), ships_time=ships_time.isoformat(),
        time_gap_minutes=round(gap / 60, 1), coincident=coincident,
        match_radius_m=round(radius, 1) if coincident else None,
        ships=len(ships), cues=len(cues), counts=counts,
        settings=settings,
        rule=("pair = one-to-one nearest radar ship and thermal cue within match_distance_m + max_speed_knots x gap, "
              "only if |gap| <= max_time_gap_minutes; unpaired ships read the max anomaly within that radius"),
        caveat=("Simulated thermal pass for the investor demo; not evidence." if simulated else
                None if coincident else NOTES["not_coincident"].format(
                    gap=human_gap(gap), speed=settings["max_speed_knots"],
                    km=settings["max_speed_knots"] * KNOT_M_S * abs(gap) / 1000)),
        outputs=["fuse.geojson", "fuse.summary.json"], runtime_seconds=round(time.monotonic() - started, 2))
    (directory / "fuse.summary.json").write_text(json.dumps(summary, indent=1, allow_nan=False))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--thermal", required=True, help="product name under $MARIS_DATA/<thermal.output_dir>")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--scene", help="official Sentinel-1 product name with a Maris run")
    group.add_argument("--ships", type=Path, help="GeoJSON of radar ships (Points)")
    parser.add_argument("--ships-time", help="ISO time of the ships file, if it has none")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        ships, when, source, simulated = load_ships(args.scene, args.ships, args.ships_time)
        summary = fuse(args.thermal, ships, when, source, config=args.config, ships_simulated=simulated)
        print(json.dumps({key: summary[key] for key in ("thermal_product", "coincident", "time_gap_minutes",
                                                        "counts")}))
    except (ValueError, OSError, KeyError, rasterio.errors.RasterioError) as error:
        parser.exit(1, f"fuse: {error}\n")


if __name__ == "__main__":
    main()
