"""Explainable per-ship risk from matched ships and local context; no network IO."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import argparse
import json
import math
import os
from pathlib import Path
import tempfile
import time

from pyproj import CRS, Geod, Transformer
from shapely import segmentize
from shapely.geometry import Point, shape
from shapely.ops import transform
import yaml

from maris.context import geometry as validate_geometry, load_layer
from maris.preprocess import scene_metadata
from maris.shiptype import with_type_text

ROOT = Path(__file__).resolve().parents[1]
GEOD = Geod(ellps="WGS84")
POINT_KEYS = ("no_ais_coverage", "dark", "zone_dark", "suspected_spoofing", "infrastructure_near",
              "infrastructure_outer", "slow_near_cable", "ais_gap",
              "offshore_neighbour", "long_ship", "loiter_near_infrastructure")
THRESHOLD_KEYS = ("infrastructure_near_m", "infrastructure_outer_m", "slow_speed_knots",
                  "slow_cable_distance_m", "gap_lookback_days", "neighbour_distance_m",
                  "offshore_distance_m", "long_ship_m")
OUTPUTS = ("risk.geojson", "risk.png", "risk.summary.json")


def load_config(path=ROOT / "config.yaml"):
    config = yaml.safe_load(Path(path).read_text())
    west, south, east, north = config["aoi"]["bbox"]
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("invalid AOI bbox")
    settings = config["risk"]
    for group, keys in (("points", POINT_KEYS), ("thresholds", THRESHOLD_KEYS)):
        for key in keys:
            value = settings[group][key]
            if (type(value) not in (int, float) or not math.isfinite(value) or value < 0
                    or (group == "points" and type(value) is not int)):
                raise ValueError(f"invalid risk.{group}.{key}")
    thresholds = settings["thresholds"]
    if thresholds["infrastructure_near_m"] >= thresholds["infrastructure_outer_m"]:
        raise ValueError("infrastructure distance bands must increase")
    levels = settings["levels"]
    if not all(type(levels[k]) is int for k in ("medium_min", "high_min")) or not (
            0 < levels["medium_min"] < levels["high_min"]):
        raise ValueError("risk level thresholds must be increasing positive integers")
    value = settings["line_segment_degrees"]
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError("invalid risk.line_segment_degrees")
    for key in ("quicklook_width_px", "quicklook_height_px"):
        if type(settings[key]) is not int or settings[key] < 200:
            raise ValueError(f"invalid risk.{key}")
    return config


def utc_time(value):
    instant = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("timestamps must include UTC offset")
    return instant.astimezone(timezone.utc)


def number(value, name):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"invalid {name}")
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"invalid {name}")
    return value


def at_most_metres(distance, threshold):
    # A micrometre only absorbs projection/geodesic floating-point roundoff.
    return distance <= threshold or math.isclose(distance, threshold, rel_tol=0, abs_tol=1e-6)


def ais_properties(properties):
    """Matched radar retains AIS under `ais`; AIS-only rows keep it at top level."""
    if properties.get("category") == "matched" and "ais" in properties:
        return properties["ais"]
    return properties


def ship_projection(point):
    """One ship-centred WGS84 azimuthal equidistant transform for all distances."""
    crs = CRS.from_proj4(f"+proj=aeqd +lat_0={point.y} +lon_0={point.x} "
                        "+datum=WGS84 +units=m +no_defs")
    return Transformer.from_crs(4326, crs, always_xy=True).transform


def metric_distance(project, geometry):
    """Metres from the ship origin to already densified WGS84 geometry."""
    return Point(0, 0).distance(transform(project, geometry))


def gap_mmsis(features, acquisition, lookback_days, kind="gap"):
    """A known MMSI and a gap interval overlapping the previous seven days.

    Future starts never count. A null end means an ongoing event;
    a closed event may end after acquisition.
    Duplicate events/files award the points only once. Vessel IDs are not MMSIs.
    """
    cutoff = acquisition - timedelta(days=lookback_days)
    result = set()
    for feature in features:
        props = feature["properties"]
        if (props.get("kind") == "loiter") != (kind == "loiter"):
            continue
        start = utc_time(props["start"])
        end = utc_time(props["end"]) if props["end"] is not None else None
        if end is not None and end < start:
            raise ValueError("gap end precedes start")
        # A completed own-log event is known only once its closing report was
        # received. Global exports may contain later data than this replay.
        if props.get("source") == "own AIS log" and (end is None or end > acquisition):
            continue
        if (props.get("mmsi") is not None and start <= acquisition
                and (end is None or end >= cutoff)):
            result.add(str(props["mmsi"]))
    return result


def score_ships(features, layers, settings, acquisition, gaps=(), land=None):
    """Return copied ships, excluding ignored detections and unobservable AIS.

    `land` is the available WGS84 Polygon/MultiPolygon geometry, or None.
    Slow motion is sourced only from AIS `sog` on a ship with a known MMSI.
    Unknown optional evidence never adds points.
    """
    points, limits = settings["points"], settings["thresholds"]
    segment = settings["line_segment_degrees"]
    gap_ids = gap_mmsis(gaps, acquisition, limits["gap_lookback_days"])
    loiter_ids = gap_mmsis(gaps, acquisition, limits["gap_lookback_days"], kind="loiter")
    cable_loiter_ids = gap_mmsis(
        [f for f in gaps if f["properties"].get("infrastructure_kind") == "cable"],
        acquisition, limits["gap_lookback_days"], kind="loiter")
    features = [feature for feature in features
                if feature["properties"].get("category") not in {"ignored", "not_observable"}]
    ships = []
    for feature in features:
        position = shape(feature["geometry"])
        if position.geom_type != "Point" or position.is_empty or not (
                -180 <= position.x <= 180 and -90 <= position.y <= 90):
            raise ValueError("match ships must be finite WGS84 points")
        if feature["properties"].get("category") not in {
                "matched", "dark", "ais_only_small", "suspected_spoofing", "ais_only",
                "port", "unmatched_radar", "no_ais_coverage"}:
            raise ValueError("unknown match category")
        ships.append(position)
    # Densify static linework once, keeping sparse geographic segments from
    # becoming distorted projected chords in each ship-centred projection.
    infrastructure = [("cable" if layer == "cables" else "pipeline", feature,
                       segmentize(shape(feature["geometry"]), segment))
                      for layer in ("cables", "pipelines") for feature in layers[layer]]
    land = segmentize(land, segment) if land is not None else None
    zones = [(feature, shape(feature["geometry"])) for feature in layers["zones"]]
    results = []
    for index, (feature, position) in enumerate(zip(features, ships)):
        project = ship_projection(position)
        result = deepcopy(feature)
        props = result["properties"]
        terms = []

        def add(rule, text):
            terms.append({"rule": rule, "points": points[rule],
                          "text": f"{text} +{points[rule]}"})

        distances = sorted([(metric_distance(project, geom), kind, item)
                            for kind, item, geom in infrastructure], key=lambda value: value[0])
        nearest = distances[0] if distances else None
        distance = nearest[0] if nearest else None
        near = distance is not None and at_most_metres(distance, limits["infrastructure_outer_m"])
        inside = [item["properties"] for item, geom in zones
                  if item["properties"]["kind"] in {"thin_ais", "war_affected"}
                  and geom.covers(position)]
        if props["category"] == "dark":
            if inside and not near:
                add("zone_dark", f"Dark in {inside[0]['kind']} zone {inside[0]['name']}")
            else:
                add("dark", "Dark")
        elif props["category"] == "no_ais_coverage":
            add("no_ais_coverage", "No AIS reception here at this time")
        elif props["category"] == "suspected_spoofing":
            add("suspected_spoofing", "Suspected spoofing")
        if near:
            rule = ("infrastructure_near" if at_most_metres(distance, limits["infrastructure_near_m"])
                    else "infrastructure_outer")
            add(rule, f"{distance / 1000:.1f} km from {nearest[1]} {nearest[2]['properties']['name']}")
        cable_distance = next((d for d, kind, _ in distances if kind == "cable"), None)
        ais = ais_properties(props)
        speed = number(ais.get("sog"), "AIS sog")
        snapshot_slow = (props.get("mmsi") is not None and speed is not None
                and speed < limits["slow_speed_knots"] and cable_distance is not None
                and at_most_metres(cable_distance, limits["slow_cable_distance_m"]))
        identity = str(props.get("mmsi"))
        if snapshot_slow:
            add("slow_near_cable", f"AIS speed {speed:g} kn near cable")
        elif identity in cable_loiter_ids:
            add("slow_near_cable", "Sustained slow AIS reports near cable in own log")
        elif identity in loiter_ids:
            add("loiter_near_infrastructure", "Sustained slow AIS reports near infrastructure in own log")
        if props.get("mmsi") is not None and str(props["mmsi"]) in gap_ids:
            add("ais_gap", f"AIS gap in last {limits['gap_lookback_days']:g} days")
        offshore = metric_distance(project, land) if land is not None else None
        neighbours = [abs(GEOD.inv(position.x, position.y, other.x, other.y)[2])
                      for j, other in enumerate(ships) if j != index]
        neighbour = min(neighbours, default=None)
        if (offshore is not None and not at_most_metres(offshore, limits["offshore_distance_m"])
                and neighbour is not None and at_most_metres(neighbour, limits["neighbour_distance_m"])):
            add("offshore_neighbour", f"Another ship within {limits['neighbour_distance_m']:g} m offshore")
        length = number(props.get("length_m"), "length_m")
        if length is None:
            length = number(ais.get("length"), "AIS length")
        if length is not None and length > limits["long_ship_m"]:
            add("long_ship", f"Length {round(length)} m")
        total = sum(term["points"] for term in terms)
        level = ("high" if total >= settings["levels"]["high_min"] else
                 "medium" if total >= settings["levels"]["medium_min"] else "low")
        props.update(points=total, level=level, risk_terms=terms,
                     reasons=f"{', '.join(term['text'] for term in terms) or 'No risk points'} = {total}, {level.upper()}",
                     nearest_infrastructure_name=nearest[2]["properties"]["name"] if nearest else None,
                     nearest_infrastructure_kind=nearest[1] if nearest else None,
                     nearest_infrastructure_distance_m=distance,
                     nearest_infrastructure_source=nearest[2]["properties"].get("source") if nearest else None,
                     nearest_infrastructure_placeholder=bool(nearest and (
                         nearest[2]["properties"].get("placeholder") or
                         nearest[2]["properties"].get("source") == "placeholder")),
                     offshore_distance_m=offshore, nearest_ship_distance_m=neighbour,
                     risk_zones=[item["name"] for item in inside])
        props["reasons"] = with_type_text(props["reasons"], props)
        results.append(result)
    return results


def read_collection(path):
    document = json.loads(Path(path).read_text())
    if document.get("type") != "FeatureCollection" or not isinstance(document.get("features"), list):
        raise ValueError(f"{path}: expected FeatureCollection")
    crs = document.get("crs", {}).get("properties", {}).get("name")
    if crs not in (None, "EPSG:4326", "urn:ogc:def:crs:OGC:1.3:CRS84", "urn:ogc:def:crs:EPSG::4326"):
        raise ValueError(f"{path}: expected WGS84 coordinates")
    for feature in document["features"]:
        if feature.get("type") != "Feature" or not isinstance(feature.get("properties"), dict):
            raise ValueError(f"{path}: invalid feature")
        geometry = validate_geometry(feature.get("geometry"))
        if not shape(geometry).is_valid:
            raise ValueError(f"{path}: invalid geometry")
    return document


def validate_provenance(document, metadata, path):
    for key in ("scene_id", "acquisition_time"):
        if key not in document:
            raise ValueError(f"{path}: missing {key}")
        actual, expected = document[key], metadata[key]
        if key == "acquisition_time":
            actual, expected = utc_time(actual), utc_time(expected)
        if actual != expected:
            raise ValueError(f"{path}: {key} disagrees with requested scene")
    if document.get("product_name", metadata["scene_id"]) != metadata["scene_id"]:
        raise ValueError(f"{path}: product_name disagrees with requested scene")


def load_land(path):
    """Read the existing AOI coastline, never substitute ports or EEZ edges."""
    import pyogrio.raw
    import shapely

    info, _, geometries, _ = pyogrio.raw.read(str(path), columns=[])
    if not info["crs"] or CRS(info["crs"]) != CRS.from_epsg(4326):
        raise ValueError("land.gpkg must be WGS84")
    polygons = shapely.from_wkb(geometries)
    if any(g is None or g.is_empty or not g.is_valid or g.geom_type not in {"Polygon", "MultiPolygon"}
           for g in polygons):
        raise ValueError("land.gpkg must contain valid nonempty polygons")
    return shapely.union_all(polygons) if len(polygons) else None


def draw_quicklook(path, features, layers, config, metadata, warnings):
    os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "maris-matplotlib"))
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D

    settings = config["risk"]
    figure = Figure(figsize=(settings["quicklook_width_px"] / 100,
                            settings["quicklook_height_px"] / 100), dpi=100)
    FigureCanvasAgg(figure)
    ax = figure.subplots()

    def plot(geom, color, dashed):
        if hasattr(geom, "geoms"):
            for part in geom.geoms:
                plot(part, color, dashed)
        elif geom.geom_type == "Polygon":
            for ring in (geom.exterior, *geom.interiors):
                ax.plot(*ring.xy, color=color, linestyle="--" if dashed else "-", linewidth=.8)
        else:
            ax.plot(*geom.xy, color=color, linestyle="--" if dashed else "-", linewidth=.8)

    placeholders = False
    for layer, color in (("cables", "#157c9a"), ("pipelines", "#805620"), ("zones", "#999999")):
        for feature in layers[layer]:
            props = feature["properties"]
            placeholders |= props["placeholder"]
            geom = shape(feature["geometry"])
            plot(geom, color, props["placeholder"])
            anchor = geom.representative_point()
            label = props["name"] + (" [placeholder]" if props["placeholder"] else
                                     " [approximate]" if props["approximate"] else "")
            ax.annotate(label, (anchor.x, anchor.y), fontsize=6, clip_on=True)
    colors = {"low": "#208040", "medium": "#d67b00", "high": "#c52030"}
    for feature in features:
        lon, lat = feature["geometry"]["coordinates"][:2]
        props = feature["properties"]
        ax.scatter(lon, lat, color=colors[props["level"]], s=24, zorder=3)
        ax.annotate(str(props["points"]), (lon, lat), xytext=(4, 4), textcoords="offset points",
                    fontsize=7, clip_on=True)
    west, south, east, north = config["aoi"]["bbox"]
    ax.set(xlim=(west, east), ylim=(south, north), xlabel="Longitude", ylabel="Latitude")
    ax.set_aspect(1 / math.cos(math.radians((south + north) / 2)))
    ax.legend(handles=[Line2D([], [], marker="o", linestyle="", color=color, label=level.upper())
                       for level, color in colors.items()], loc="best", fontsize=8)
    ax.set_title("Risk points per ship" + (" — placeholder context" if placeholders else ""))
    figure.suptitle(metadata["scene_id"] + "\n" + metadata["acquisition_time"], fontsize=7)
    figure.text(.02, .01, "; ".join(warnings), fontsize=6, wrap=True)
    figure.subplots_adjust(top=.82, bottom=.15)
    figure.savefig(path, metadata={key: str(value) for key, value in metadata.items()})


def publish(stage, run):
    linked = []
    try:
        for name in OUTPUTS:
            target = run / name
            os.link(stage / name, target)
            linked.append(target)
    except OSError:
        for target in reversed(linked):
            target.unlink()
        raise


def risk(scene, data_dir, config_path=ROOT / "config.yaml"):
    started = time.perf_counter()
    metadata = scene_metadata(scene)
    config = load_config(config_path)
    settings = config["risk"]
    data = Path(data_dir)
    run = data / "runs" / scene
    for name in OUTPUTS:
        if (run / name).exists() or (run / name).is_symlink():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    source = run / "match.geojson"
    document = read_collection(source)
    validate_provenance(document, metadata, source)
    for feature in document["features"]:
        validate_provenance(feature["properties"], metadata, source)
    layers = {}
    inputs = [source]
    for layer in ("cables", "pipelines", "zones"):
        path = data / "context" / f"{layer}.geojson"
        # Context task 009 validates the fixed schema and preserves placeholders.
        layers[layer] = load_layer(path, layer)
        if any(not shape(item["geometry"]).is_valid for item in layers[layer]):
            raise ValueError(f"{path}: invalid geometry")
        inputs.append(path)
    gap_files = sorted((data / "gfw").glob("gaps_*.geojson"))
    gaps = [feature for path in gap_files for feature in read_collection(path)["features"]]
    inputs.extend(gap_files)
    history_path = run / "aisgaps.geojson"
    if history_path.is_file():
        history = read_collection(history_path)
        validate_provenance(history, metadata, history_path)
        if utc_time(history["until"]) > utc_time(metadata["acquisition_time"]):
            raise ValueError("aisgaps history cutoff is after scene acquisition")
        # Prefer the scene-bounded extraction to any full-log own-source export.
        gaps = [f for f in gaps if f["properties"].get("source") != "own AIS log"]
        gaps.extend(history["features"])
        inputs.append(history_path)
    land_path = data / "context" / "land.gpkg"
    land = load_land(land_path) if land_path.is_file() else None
    if land_path.is_file():
        inputs.append(land_path)
    warnings = []
    if land is None:
        warnings.append("Offshore rule unavailable: no land polygons")
    if not gap_files and not history_path.is_file():
        warnings.append("AIS gap evidence unavailable: no cached gap files")
    features = score_ships(document["features"], layers, settings,
                           utc_time(metadata["acquisition_time"]), gaps, land)
    for feature in features:
        feature["properties"].update(metadata)
    summary = dict(metadata, step="risk", count=len(features),
        ignored_count=sum(f["properties"]["category"] == "ignored" for f in document["features"]),
        not_observable_count=sum(f["properties"]["category"] == "not_observable"
                                 for f in document["features"]),
        counts_by_level={level: sum(f["properties"]["level"] == level for f in features)
                         for level in ("low", "medium", "high")},
        thresholds=settings, input_files=[str(path) for path in inputs],
        output_files=list(OUTPUTS), config_file=str(Path(config_path).resolve()),
        warnings=warnings, context={layer: {
            "count": len(items), "placeholder_count": sum(f["properties"]["placeholder"] for f in items),
            "approximate_count": sum(f["properties"]["approximate"] for f in items),
            "sources": sorted({f["properties"]["source"] for f in items})}
            for layer, items in layers.items()},
        evidence={"offshore_available": land is not None, "gap_files": len(gap_files),
                  "gap_events": sum(f["properties"].get("kind") != "loiter" for f in gaps),
                  "loiter_events": sum(f["properties"].get("kind") == "loiter" for f in gaps),
                  "gap_events_without_mmsi": sum(
                      f["properties"].get("kind") != "loiter" and f["properties"].get("mmsi") is None
                      for f in gaps),
                  "ships_without_ais_speed": sum(f["properties"].get("mmsi") is None or
                      ais_properties(f["properties"]).get("sog") is None for f in features)},
        distance_method="WGS84 ship-centred AEQD; densified context linework; geodesic ship pairs",
        gap_rule="known MMSI; event overlaps [acquisition - lookback, acquisition]; count once",
        length_rule="length_m (radar), falling back to length (AIS); metres",
        speed_rule="sog from AIS in knots, only with known MMSI",
        zone_rule="polygon boundary included; dark discount removed near cable or pipeline")
    with tempfile.TemporaryDirectory(prefix=".risk-", dir=run) as temporary:
        stage = Path(temporary)
        collection = dict(type="FeatureCollection", **metadata, features=features)
        (stage / "risk.geojson").write_text(json.dumps(collection, ensure_ascii=False, allow_nan=False) + "\n")
        draw_quicklook(stage / "risk.png", features, layers, config, metadata, warnings)
        summary["runtime_seconds"] = time.perf_counter() - started
        (stage / "risk.summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        publish(stage, run)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    try:
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        summary = risk(args.scene, os.environ["MARIS_DATA"], args.config)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"risk: {error}\n")
    print(json.dumps(summary, allow_nan=False))


if __name__ == "__main__":
    main()
