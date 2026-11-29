"""Prepare ships.json offline from scene artifacts; never fetch or rescore ships."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import datetime
import argparse
import json
import math
import os
from pathlib import Path
import tempfile
import time
from zoneinfo import ZoneInfo

from maris import app_data
from maris.scene_id import canonical, interval, acquisition_in_interval
from maris.shiptype import feature_id, read_scene

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ("ships.json", "ships.summary.json")

REASON_LABELS = {
    "dark": "No AIS broadcast matches this echo",
    "no_ais_coverage": "No AIS reception here at this time",
    "zone_dark": "No matching AIS in an area with limited reception or affected by war",
    "suspected_spoofing": "AIS position disagrees with nearby radar evidence",
    "infrastructure_near": "Very close to a cable or pipeline",
    "infrastructure_outer": "Near a cable or pipeline",
    "slow_near_cable": "Slow AIS movement near a cable",
    "ais_gap": "Recent gap in AIS broadcasts",
    "loiter_near_infrastructure": "Sustained slow AIS movement near infrastructure",
    "offshore_neighbour": "Another ship is close by offshore",
    "long_ship": f"Long ship (over {app_data.load_settings()['risk']['thresholds']['long_ship_m']:g} m)",
}
LEVELS = ("low", "medium", "high")


def finite_number(value, name, *, minimum=0):
    if type(value) not in (int, float) or not math.isfinite(value) or value < minimum:
        raise ValueError(f"invalid {name}")
    return value


def risk_reasons(properties):
    """Translate stored terms, including their original points, without scoring."""
    reasons, context = [], []
    for term in properties["risk_terms"]:
        code = term["rule"]
        if code not in REASON_LABELS:
            raise ValueError(f"unknown risk reason: {code}")
        points = finite_number(term["points"], "risk term points")
        item = {"label": REASON_LABELS[code], "points": points}
        (reasons if points else context).append(item)
    total = finite_number(properties["points"], "risk points")
    if sum(item["points"] for item in reasons) != total:
        raise ValueError("risk term points disagree with stored total")
    if properties["level"] not in LEVELS:
        raise ValueError("unknown risk level")
    return reasons, context


def real_ship(feature, type_fields=None):
    props = feature["properties"]
    reasons, context = risk_reasons(props)
    lon, lat = feature["geometry"]["coordinates"]
    # Nearby AIS metadata must never be presented as this radar echo's identity.
    ais = props.get("ais", props) if props["category"] == "matched" else {}
    return {
        "id": feature_id(feature), "lat": lat, "lon": lon,
        "risk_level": props["level"], "total_points": props["points"],
        "reasons": reasons, "context": context, "ais_status": props["category"],
        "ais": {"name": ais.get("name"), "mmsi": ais.get("mmsi", props.get("mmsi"))
                if props["category"] == "matched" else None,
                "speed_knots": ais.get("sog"), "course_degrees": ais.get("cog")},
        "length_m": props.get("length_m", ais.get("length")),
        "type_label": (type_fields or props).get("type_label"),
        "nearest_infrastructure": None, "chip_image_path": None, "example": False,
    }


def rank_ships(ships):
    ships.sort(key=lambda ship: (-ship["total_points"], ship["id"]))
    for number, ship in enumerate(ships, 1):
        ship["display_number"] = number
    return ships


def real_counts(match_features, ships):
    """Radar-only excludes ignored objects; AIS-only excludes position mismatches.

    Detections includes ignored radar objects. Risk levels count scored cards only.
    Category counts overlap with radar-only and are therefore not additive.
    """
    categories = Counter(f["properties"]["category"] for f in match_features)
    radar = [f for f in match_features if f["properties"].get("source") == "radar"
             or f["properties"].get("detection_id") is not None]
    return {
        "detections": len(radar), "matched": categories["matched"],
        "radar_only": sum(f["properties"]["category"] not in {"matched", "ignored"} for f in radar),
        "ais_only": categories["ais_only"] + categories["ais_only_small"],
        "ais_mismatch": categories["suspected_spoofing"],
        "no_ais_coverage": categories["no_ais_coverage"],
        "outside_radar": categories["not_observable"], "ignored": categories["ignored"],
        **{level: sum(s["risk_level"] == level for s in ships) for level in LEVELS},
        "examples": {"total": 0, **dict.fromkeys(LEVELS, 0)},
    }


def build_real_ships(risk, matched, types=None):
    """Join only identical ships; ordinal IDs alone do not establish identity."""
    matching = {feature_id(f): f for f in matched["features"]}
    typed = {feature_id(f): f for f in (types or {}).get("features", [])}
    ships = []
    for feature in risk["features"]:
        ident = feature_id(feature)
        props = feature["properties"]
        for other, name in ((matching.get(ident), "match"), (typed.get(ident), "shiptype")):
            if other is None:
                if name == "match":
                    raise ValueError(f"{ident}: missing match identity")
                continue
            if (other["geometry"] != feature["geometry"] or any(
                    other["properties"].get(key) != props.get(key) for key in ("mmsi", "category"))):
                raise ValueError(f"{ident}: {name} ship identity disagrees")
        ships.append(real_ship(feature, typed.get(ident, {}).get("properties")))
    rank_ships(ships)
    return ships, real_counts(matched["features"], ships)


def provenance(document, scene, path):
    if (document.get("scene_id", document.get("product_name")) != scene
            or document.get("product_name", scene) != scene
            or not document.get("acquisition_time")
            or not acquisition_in_interval(document["acquisition_time"], scene)):
        raise ValueError(f"{path}: scene provenance disagrees or is missing")


def scene_footprint(data, run, scene, inputs):
    """Only a catalogue polygon is a scene footprint; unknown stays null."""
    from shapely.geometry import shape

    paths = [data / "scenes.json", *sorted(data.glob("scenes*.json"))]
    geometry, source = None, None
    for path in dict.fromkeys(paths):
        if not path.is_file() or path.name.endswith(".summary.json"):
            continue
        records = app_data.read_json(path)
        records = records.get("scenes", []) if isinstance(records, dict) else records
        records = [r for r in records if canonical(r.get("product_name", r.get("name", r.get("scene_id")))) == scene]
        if len(records) > 1:
            raise ValueError(f"{path}: duplicate scene records")
        if records:
            geometry, source = records[0]["footprint"], str(path)
            break
    if geometry is None and (run / "ais_lookup.summary.json").is_file():
        path = run / "ais_lookup.summary.json"
        summary = app_data.read_json(path)
        provenance(summary, scene, path)
        if summary.get("scene_source") == "catalogue":
            geometry, source = summary.get("footprint"), str(path)
    if geometry is not None:
        polygon = shape(geometry)
        if (polygon.geom_type not in {"Polygon", "MultiPolygon"} or polygon.is_empty
                or not polygon.is_valid or not all(math.isfinite(v) for v in polygon.bounds)
                or not (-180 <= polygon.bounds[0] <= polygon.bounds[2] <= 180
                        and -90 <= polygon.bounds[1] <= polygon.bounds[3] <= 90)):
            raise ValueError("invalid scene footprint")
        inputs.append(source)
    return geometry, source


def sea_area(run, scene, inputs):
    """Sum WGS84 pixel polygon areas for mask=1, bounded to one block of rows."""
    import numpy as np
    from pyproj import Geod
    import rasterio
    from rasterio.windows import Window

    path = run / "mask.tif"
    if not path.is_file():
        return None
    geod = Geod(ellps="WGS84")
    total = 0.0
    with rasterio.open(path) as mask:
        provenance(mask.tags(), scene, path)
        affine = mask.transform
        if (mask.crs != rasterio.crs.CRS.from_epsg(4326) or mask.count != 1
                or mask.dtypes != ("uint8",) or affine.b or affine.d
                or affine.a <= 0 or affine.e >= 0):
            raise ValueError("mask.tif must be north-up WGS84 uint8 sea mask")
        for top in range(0, mask.height, mask.block_shapes[0][0]):
            height = min(mask.block_shapes[0][0], mask.height - top)
            values = mask.read(1, window=Window(0, top, mask.width, height))
            if np.any((values != 0) & (values != 1)):
                raise ValueError("mask.tif must contain only 0 and 1")
            for offset, count in enumerate(values.sum(axis=1)):
                if count:
                    north = affine.f + (top + offset) * affine.e
                    south = north + affine.e
                    area, _ = geod.polygon_area_perimeter(
                        [affine.c, affine.c + affine.a, affine.c + affine.a, affine.c],
                        [north, north, south, south])
                    total += abs(area) * int(count)
    inputs.append(str(path))
    return total / 1_000_000


def context_lines(data, settings, inputs):
    from shapely.geometry import shape
    from maris.context import geometry as validate_geometry

    lines = []
    # Reuse the app's placeholder convention, including explicit source flags.
    layers = app_data.load_context(data, settings)
    for layer, kind in (("cables", "cable"), ("pipelines", "pipeline")):
        path = data / "context" / f"{layer}.geojson"
        if not path.is_file():
            path = ROOT / settings["context"]["placeholder_dir"] / f"{layer}.geojson"
        if path.is_file():
            inputs.append(str(path))
        for feature in layers[layer]["features"]:
            geometry = validate_geometry(feature["geometry"])
            geom = shape(geometry)
            if geom.geom_type not in {"LineString", "MultiLineString"} or geom.is_empty or not geom.is_valid:
                raise ValueError(f"{path}: infrastructure must contain valid lines")
            props = feature["properties"]
            lines.append({"name": props["name"], "kind": kind, "source": props.get("source"),
                          "placeholder": props["placeholder"], "attribution": props.get("attribution"),
                          "source_url": props.get("source_url"), "licence": props.get("licence"),
                          "approximate": props.get("approximate", False),
                          "geometry": geometry, "input_file": str(path)})
    return lines


def connect_infrastructure(ships, lines, segment_degrees):
    from pyproj import CRS, Transformer
    from pyproj.enums import TransformDirection
    from shapely import segmentize
    from shapely.geometry import Point, shape
    from shapely.ops import nearest_points, transform

    finite_number(segment_degrees, "line segment degrees", minimum=1e-12)
    geometries = [segmentize(shape(line["geometry"]), segment_degrees) for line in lines]
    for ship in ships:
        crs = CRS.from_proj4(f"+proj=aeqd +lat_0={ship['lat']} +lon_0={ship['lon']} "
                            "+datum=WGS84 +units=m +no_defs")
        project = Transformer.from_crs(4326, crs, always_xy=True)
        candidates = []
        for line, geometry in zip(lines, geometries):
            point = nearest_points(Point(0, 0), transform(project.transform, geometry))[1]
            candidates.append((point.distance(Point(0, 0)), line, point))
        if not candidates:
            continue
        distance, line, point = min(candidates, key=lambda item: item[0])
        lon, lat = project.transform(point.x, point.y, direction=TransformDirection.INVERSE)
        ship["nearest_infrastructure"] = {
            **{key: line[key] for key in ("name", "kind", "placeholder")},
            "distance_m": distance, "line": [[ship["lon"], ship["lat"]], [lon, lat]],
        }


def coordinate(lon, lat):
    finite_number(lon, "longitude", minimum=-180)
    finite_number(lat, "latitude", minimum=-90)
    if lon > 180 or lat > 90:
        raise ValueError("example coordinates must be WGS84")


def validate_example(ship, scene, run):
    required = {"id", "lat", "lon", "risk_level", "total_points", "reasons", "context",
                "ais_status", "ais", "length_m", "type_label", "nearest_infrastructure", "chip_image_path"}
    if not isinstance(ship, dict) or required - ship.keys():
        raise ValueError("example ship must use the ships.json schema")
    if not isinstance(ship.get("example_note"), str) or not ship["example_note"].strip():
        raise ValueError("example ship requires a nonempty example_note")
    if not isinstance(ship["id"], str) or not ship["id"].strip():
        raise ValueError("example ship requires a string id")
    for key in ("scene_id", "product_name"):
        if key in ship and ship[key] != scene:
            raise ValueError("example scene provenance disagrees")
    if "acquisition_time" in ship and not acquisition_in_interval(ship["acquisition_time"], scene):
        raise ValueError("example acquisition_time disagrees")
    coordinate(ship["lon"], ship["lat"])
    if ship["risk_level"] not in LEVELS:
        raise ValueError("unknown example risk level")
    finite_number(ship["total_points"], "example total points")
    if not isinstance(ship["reasons"], list) or not isinstance(ship["context"], list):
        raise ValueError("example reasons and context must be lists")
    for group in ("reasons", "context"):
        for term in ship[group]:
            if not isinstance(term, dict) or not isinstance(term.get("label"), str) or not term["label"].strip():
                raise ValueError("example reason needs a label")
            points = finite_number(term.get("points"), "example reason points")
            if (group == "reasons" and points == 0) or (group == "context" and points != 0):
                raise ValueError("zero-point example reasons belong in context")
    if sum(term["points"] for term in ship["reasons"]) != ship["total_points"]:
        raise ValueError("example reasons disagree with total points")
    ais = ship["ais"]
    ais_keys = {"name", "mmsi", "speed_knots", "course_degrees"}
    if not isinstance(ais, dict) or ais_keys - ais.keys():
        raise ValueError("example AIS must use the ships.json schema")
    if not isinstance(ship["ais_status"], str) or not ship["ais_status"].strip():
        raise ValueError("example requires AIS status")
    if ship["ais_status"] != "matched" and any(ais[key] is not None for key in ais_keys):
        raise ValueError("unmatched example cannot carry matched AIS metadata")
    for key in ("speed_knots", "course_degrees"):
        if ais[key] is not None:
            finite_number(ais[key], f"example AIS {key}")
    if ship["length_m"] is not None:
        finite_number(ship["length_m"], "example length")
    if ship["type_label"] is not None and not isinstance(ship["type_label"], str):
        raise ValueError("example type label must be text or null")
    nearest = ship["nearest_infrastructure"]
    if nearest is not None:
        if (not isinstance(nearest, dict) or nearest.get("kind") not in {"cable", "pipeline"}
                or type(nearest.get("placeholder")) is not bool or not isinstance(nearest.get("name"), str)):
            raise ValueError("invalid example nearest infrastructure")
        finite_number(nearest.get("distance_m"), "example infrastructure distance")
        line = nearest.get("line")
        if not isinstance(line, list) or len(line) != 2 or any(not isinstance(p, list) or len(p) != 2 for p in line):
            raise ValueError("example connector must contain two coordinates")
        for point in line:
            coordinate(*point)
        if line[0] != [ship["lon"], ship["lat"]]:
            raise ValueError("example connector must start at ship")
    chip = ship["chip_image_path"]
    if chip is not None and app_data.safe_asset(run, chip) is None:
        raise ValueError("example chip must be an existing asset inside the scene")


def merge_examples(ships, counts, examples_file, scene, run):
    """Force the example flag after reading every user field, then rank all cards."""
    document = app_data.read_json(examples_file)
    if isinstance(document, dict):
        if any(document.get(key, scene) != scene for key in ("scene_id", "product_name")):
            raise ValueError("example file scene provenance disagrees")
        examples = document.get("ships")
    else:
        examples = document
    if not isinstance(examples, list):
        raise ValueError("examples must be a list or an object containing ships")
    examples = deepcopy(examples)
    used = {ship["id"] for ship in ships}
    for ship in examples:
        validate_example(ship, scene, run)
        if ship["id"] in used:
            raise ValueError(f"example ID collides with another ship: {ship['id']}")
        used.add(ship["id"])
        ship.update(example=True, scene_id=scene, product_name=scene,
                    acquisition_time=interval(scene)[0].isoformat())
    counts = deepcopy(counts)
    counts["examples"] = {"total": len(examples),
                          **{level: sum(s["risk_level"] == level for s in examples) for level in LEVELS}}
    return rank_ships(deepcopy(ships) + examples), counts


def publish(run, document, summary, started):
    """Publish both complete JSON documents without replacing any existing file."""
    with tempfile.TemporaryDirectory(prefix=".ships-", dir=run) as temporary:
        stage = Path(temporary)
        (stage / OUTPUTS[0]).write_text(json.dumps(document, ensure_ascii=False, allow_nan=False) + "\n")
        summary["runtime_seconds"] = time.perf_counter() - started
        (stage / OUTPUTS[1]).write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        linked = []
        try:
            for name in OUTPUTS:
                os.link(stage / name, run / name)
                linked.append(run / name)
        except OSError:
            for path in reversed(linked):
                path.unlink()
            raise


def map_fields(ships, data, run, scene, footprint, matched, settings, inputs):
    """Add display evidence without changing stored rankings or scores."""
    from pyproj import Geod
    from shapely.geometry import Point, shape
    import pyarrow.parquet as pq

    geod = Geod(ellps="WGS84")
    ports, waters = [], []
    for name in ("ports", "eez"):
        path = data / "context" / f"{name}.geojson"
        if not path.is_file():
            continue
        inputs.append(str(path))
        for feature in app_data.read_json(path)["features"]:
            if name == "ports":
                lon, lat = feature["geometry"]["coordinates"]
                ports.append(dict(name=feature["properties"]["name"], lon=lon, lat=lat,
                                  approximate=feature["properties"].get("approximate", False)))
            else:
                waters.append((shape(feature["geometry"]), feature["properties"]["name"]))

    def nearest_port(lon, lat):
        if not ports:
            return None
        return min(ports, key=lambda p: geod.inv(lon, lat, p["lon"], p["lat"])[2])["name"]

    close_pairs = []
    close_threshold = finite_number(settings["viewmodel"]["nearest_ship_distance_m"],
                                    "viewmodel nearest ship distance")
    for ship in ships:
        neighbours = [(geod.inv(ship["lon"], ship["lat"], other["lon"], other["lat"])[2],
                       other["display_number"]) for other in ships
                      if other["id"] != ship["id"]
                      and bool(other.get("example")) == bool(ship.get("example"))]
        ship["nearest_ship"] = None
        if neighbours:
            distance, display = min(neighbours)
            ship["nearest_ship"] = dict(display_number=display, distance_m=distance)
        close_pairs.extend(dict(display_numbers=[ship["display_number"], display], distance_m=distance)
                           for distance, display in neighbours
                           if display > ship["display_number"] and distance <= close_threshold)
        ship["waters"] = next((name for polygon, name in waters
                               if polygon.covers(Point(ship["lon"], ship["lat"]))), None)
        ship["nearest_port"] = nearest_port(ship["lon"], ship["lat"])

    positions = []
    path = run / "ais_at_scene.parquet"
    if path.is_file() and footprint is not None:
        table = pq.read_table(path)
        tags = table.schema.metadata or {}
        if (tags.get(b"scene_id") != scene.encode()
                or not acquisition_in_interval(tags.get(b"acquisition_time_utc", b"").decode(), scene)):
            raise ValueError(f"{path}: AIS provenance disagrees")
        target = datetime.fromisoformat(tags[b"acquisition_time_utc"].decode())
        window_seconds = 60 * finite_number(settings["ais_lookup"]["window_minutes"],
                                            "AIS window minutes")
        polygon = shape(footprint)
        matched_mmsi = {str(f["properties"].get("mmsi", f["properties"].get("ais", {}).get("mmsi")))
                        for f in matched["features"] if f["properties"]["category"] == "matched"}
        for row in table.to_pylist():
            if (row["scene_id"] != scene
                    or row["acquisition_time_utc"] != target):
                raise ValueError(f"{path}: AIS row provenance disagrees")
            seconds = finite_number(row.get("seconds_to_nearest_report"),
                                    "AIS nearest-report offset")
            if seconds > window_seconds:
                continue
            if polygon.covers(Point(row["lon"], row["lat"])):
                course = row.get("cog")
                positions.append(dict(lat=row["lat"], lon=row["lon"],
                    course=course if isinstance(course, (int, float)) and math.isfinite(course) else None,
                    name=row.get("name"), mmsi=row["mmsi"], matched=str(row["mmsi"]) in matched_mmsi))
        inputs.append(str(path))

    coverage = None
    path = run / "preprocess.summary.json"
    if path.is_file():
        summary = app_data.read_json(path)
        provenance(summary, scene, path)
        fraction = summary.get("aoi_covered_fraction")
        if isinstance(fraction, (int, float)) and math.isfinite(fraction) and 0 <= fraction <= 1:
            coverage = fraction
            inputs.append(str(path))
    centre = shape(footprint).centroid if footprint is not None else None
    return dict(ports=ports, ais_positions=positions, close_ship_pairs=close_pairs,
                scene_nearest_port=nearest_port(centre.x, centre.y) if centre is not None else None,
                scene_coverage_fraction=coverage,
                viewmodel={"nearest_ship_distance_m": settings["viewmodel"]["nearest_ship_distance_m"],
                           "infrastructure_near_m": settings["risk"]["thresholds"]["infrastructure_near_m"],
                           "high_min": settings["risk"]["levels"]["high_min"]})


def viewmodel(scene, data_dir, config_path=ROOT / "config.yaml", examples_file=None):
    started = time.perf_counter()
    scene = canonical(scene)
    data = Path(data_dir)
    run = app_data.run_path(data, scene)
    for name in OUTPUTS:
        if (run / name).exists() or (run / name).is_symlink():
            raise FileExistsError(f"refusing to overwrite {run / name}")
    settings = app_data.load_settings(config_path)
    REASON_LABELS["long_ship"] = f"Long ship (over {settings['risk']['thresholds']['long_ship_m']:g} m)"
    unknown = settings["risk"]["points"].keys() - REASON_LABELS.keys()
    if unknown:
        raise ValueError(f"risk reasons need plain-English labels: {sorted(unknown)}")
    inputs = [str(run / name) for name in ("risk.geojson", "match.geojson")]
    risk, matched = (read_scene(path, scene) for path in inputs)
    types = None
    if (run / "shiptype.geojson").is_file():
        inputs.append(str(run / "shiptype.geojson"))
        types = read_scene(inputs[-1], scene)
    ships, counts = build_real_ships(risk, matched, types)
    acquisition = interval(scene)[0]
    metadata = dict(scene_id=scene, product_name=scene, acquisition_time=acquisition.isoformat())
    footprint, footprint_source = scene_footprint(data, run, scene, inputs)
    area = sea_area(run, scene, inputs)
    lines = context_lines(data, settings, inputs)
    connect_infrastructure(ships, lines, settings["risk"]["line_segment_degrees"])
    features = {feature_id(f): f for f in risk["features"]}
    for ship in ships:
        ship.update(metadata)
        props = features[ship["id"]]["properties"]
        chip = app_data.safe_asset(run, props.get("chip_path", f"chips/{ship['id']}.png"))
        if chip:
            ship["chip_image_path"] = str(chip.relative_to(run.resolve()))
            inputs.append(str(chip))
    real_count = len(ships)
    if examples_file is not None:
        ships, counts = merge_examples(ships, counts, examples_file, scene, run)
        inputs.append(str(Path(examples_file).resolve()))
        inputs.extend(str(run / s["chip_image_path"]) for s in ships
                      if s["example"] and s["chip_image_path"] is not None)
    extra = map_fields(ships, data, run, scene, footprint, matched, settings, inputs)
    inputs.append(str(Path(config_path).resolve()))
    sources = [{"path": path} for path in dict.fromkeys(inputs)]
    sources += [{key: line[key] for key in ("source", "attribution", "placeholder", "source_url", "licence")}
                for line in lines]
    document = dict(metadata, scene={"id": scene, "satellite": f"Sentinel-1{scene[2]}",
        "acquisition_time_utc": acquisition.isoformat(),
        "acquisition_time_sofia": acquisition.astimezone(ZoneInfo(settings["scenes"]["display_timezone"])).isoformat(),
        "footprint": footprint, "footprint_source": footprint_source, "sea_area_km2": area},
        counts=counts, context_lines=lines, sources=sources, ships=ships, **extra)
    summary = dict(metadata, step="ships", count=real_count, example_count=counts["examples"]["total"],
        total_cards=len(ships), counts=counts,
        thresholds={"line_segment_degrees": settings["risk"]["line_segment_degrees"],
                    "ais_window_minutes": settings["ais_lookup"]["window_minutes"], **extra["viewmodel"]},
        risk_points_rule="Stored risk terms, totals and levels retained; current risk scoring configuration is not applied",
        input_files=list(dict.fromkeys(inputs)), output_files=list(OUTPUTS),
        sea_area_km2=area, sea_area_rule="Sum WGS84 geodesic pixel areas where cached mask.tif=1; valid sea inside processed AOI",
        count_rule="detections includes ignored radar; radar_only excludes matched/ignored; ais_only includes small, excludes mismatches/outside; risk levels count real scored ships only",
        warnings=(["Scene footprint unavailable"] if footprint is None else [])
                 + (["Sea area unavailable: no mask.tif"] if area is None else []))
    publish(run, document, summary, started)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--examples", type=Path, help="hand-written ships.json records; example_note required")
    args = parser.parse_args(argv)
    try:
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        summary = viewmodel(args.scene, os.environ["MARIS_DATA"], args.config, args.examples)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"viewmodel: {error}\n")
    print(json.dumps(summary, allow_nan=False))


if __name__ == "__main__":
    main()
