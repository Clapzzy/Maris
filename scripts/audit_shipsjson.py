"""Offline independent audit; deliberately imports no maris implementation.

Distances minimize WGS84 inverse distance on original lon/lat line segments,
without the production AEQD projection/densification/nearest-point algorithm.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path

import pyarrow.parquet as pq
from pyproj import Geod
from scipy.optimize import minimize_scalar
from shapely.geometry import Point, shape
import yaml

GEOD = Geod(ellps="WGS84")
MISSING = "<missing>"


def read(path):
    return json.loads(Path(path).read_text())


def ident(feature):
    return feature.get("id", feature["properties"].get("id"))


def distance(a, b):
    return GEOD.inv(*a, *b)[2]


def line_distance(point, geometry):
    """Minimize geodesic distance over straight lon/lat source segments."""
    parts = ([geometry["coordinates"]] if geometry["type"] == "LineString"
             else geometry["coordinates"])
    candidates = []
    for part in parts:
        for a, b in zip(part, part[1:]):
            def objective(t):
                return distance(point, [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])])
            result = minimize_scalar(objective, bounds=(0, 1), method="bounded",
                                     options={"xatol": 1e-12})
            candidates.extend((objective(0), objective(1), result.fun))
    return min(candidates)


def expected_counts(match, risk, examples):
    categories = Counter(f["properties"]["category"] for f in match)
    radar = [f for f in match if f["properties"].get("source") == "radar"
             or f["properties"].get("detection_id") is not None]
    result = dict(detections=len(radar), matched=categories["matched"],
                  radar_only=len([f for f in radar if f["properties"]["category"] not in ("matched", "ignored")]),
                  ais_only=categories["ais_only"] + categories["ais_only_small"],
                  ais_mismatch=categories["suspected_spoofing"], no_ais_coverage=categories["no_ais_coverage"],
                  outside_radar=categories["not_observable"], ignored=categories["ignored"])
    result.update({level: sum(f["properties"]["level"] == level for f in risk)
                   for level in ("low", "medium", "high")})
    result["examples"] = dict(total=len(examples), **{
        level: sum(s["risk_level"] == level for s in examples) for level in ("low", "medium", "high")})
    return result


def eligible_ais(row, scene, target, footprint, window_seconds):
    return (row["scene_id"] == scene and row["acquisition_time_utc"] == target
            and math.isfinite(row["seconds_to_nearest_report"])
            and 0 <= row["seconds_to_nearest_report"] <= window_seconds
            and footprint.covers(Point(row["lon"], row["lat"])))


def audit_scene(data, run, settings):
    document = read(run / "ships.json")
    risk, matched = (read(run / name)["features"] for name in ("risk.geojson", "match.geojson"))
    lookup = read(run / "ais_lookup.summary.json")
    table = pq.read_table(run / "ais_at_scene.parquet")
    ais = table.to_pylist()
    by_mmsi = {r["mmsi"]: r for r in ais}
    by_match = {ident(f): f for f in matched}
    types = {ident(f): f for f in read(run / "shiptype.geojson")["features"]} if (run / "shiptype.geojson").exists() else {}
    ships = {s["id"]: s for s in document["ships"] if not s["example"]}
    examples = [s for s in document["ships"] if s["example"]]
    mismatches, checks, errors = [], 0, {}

    def check(subject, field, expected, found, cause, relative=False):
        nonlocal checks
        checks += 1
        good = expected == found
        if relative and isinstance(found, (int, float)) and math.isfinite(found):
            absolute = abs(expected - found)
            fraction = absolute / expected if expected else (0 if absolute <= .01 else float("inf"))
            errors[field] = max(errors.get(field, 0), fraction)
            good = absolute <= max(.01, .02 * abs(expected))
        if not good:
            mismatches.append(dict(scene=run.name, subject=subject, field=field, expected=expected, found=found, cause=cause))

    check("ships", "IDs", sorted(ident(f) for f in risk), sorted(ships), "Missing, duplicate or stale risk cards")
    check("ships", "unique IDs", len(document["ships"]), len({s['id'] for s in document['ships']}), "Duplicate card identity")
    ranking = sorted(document["ships"], key=lambda s: (-s["total_points"], s["id"]))
    for number, ship in enumerate(ranking, 1):
        check(ship["id"], "display_number", number, ship.get("display_number", MISSING), "Rank/display order differs from stored scores")
    expected = expected_counts(matched, risk, examples)
    for key in set(expected) | document["counts"].keys():
        if key == "examples":
            for sub in set(expected[key]) | document['counts'].get(key, {}).keys():
                check("counts", f"examples.{sub}", expected[key].get(sub, MISSING), document['counts'].get(key, {}).get(sub, MISSING), "Example counts differ")
        else:
            check("counts", key, expected.get(key, MISSING), document["counts"].get(key, MISSING), "Counts differ from match categories or stored risk levels")

    lines = [(f, kind) for layer, kind in (("cables", "cable"), ("pipelines", "pipeline"))
             for f in read(data / "context" / f"{layer}.geojson")["features"]]
    waters = [(shape(f["geometry"]), f["properties"]["name"]) for f in read(data / "context/eez.geojson")["features"]]
    reference_cards = {ident(f): f["geometry"]["coordinates"] for f in risk}
    for f in risk:
        key, props = ident(f), f["properties"]
        if key not in ships:
            continue
        ship, match = ships[key], by_match[key]["properties"]
        point = f["geometry"]["coordinates"]
        facts = dict(lon=point[0], lat=point[1], risk_level=props["level"], total_points=props["points"], ais_status=match["category"])
        source = by_mmsi.get(match.get("mmsi"), {}) if match["category"] == "matched" else {}
        facts["length_m"] = props.get("length_m", source.get("length"))
        facts["type_label"] = types.get(key, {}).get("properties", {}).get("type_label", props.get("type_label"))
        for field, value in facts.items():
            check(key, field, value, ship.get(field, MISSING), "Display value differs from authoritative pipeline field")
        for field, source_field in (("name", "name"), ("mmsi", "mmsi"), ("speed_knots", "sog"), ("course_degrees", "cog")):
            check(key, f"ais.{field}", source.get(source_field), ship.get("ais", {}).get(field, MISSING), "Matched AIS identity/motion differs from scene Parquet, or unmatched identity leaked")
        check(key, "sum(reasons)", sum(t["points"] for t in props["risk_terms"]), sum(t["points"] for t in ship["reasons"]), "Displayed reason points differ from stored risk terms")
        check(key, "total_points == sum(reasons)", ship["total_points"], sum(t["points"] for t in ship["reasons"]), "Displayed points do not add up")
        check(key, "reason point terms", [t["points"] for t in props["risk_terms"] if t["points"]], [t["points"] for t in ship["reasons"]], "A scored risk term was lost or altered")
        expected_waters = next((name for polygon, name in waters if polygon.covers(Point(*point))), None)
        check(key, "waters", expected_waters, ship.get("waters", MISSING), "EEZ point-in-polygon differs")
        candidates = [(distance(point, other), ships[other_id]["display_number"]) for other_id, other in reference_cards.items() if other_id != key and other_id in ships]
        nearest = ship.get("nearest_ship")
        if candidates:
            metres, number = min(candidates)
            check(key, "nearest_ship.display_number", number, (nearest or {}).get("display_number", MISSING), "Nearest scored-card identity differs (ignored radar is excluded)")
            check(key, "nearest_ship.distance_m", metres, (nearest or {}).get("distance_m", MISSING), "Independent WGS84 inverse distance differs by >2%", relative=True)
        else:
            check(key, "nearest_ship", None, nearest, "Single card must have no neighbour")
        if lines:
            metres, index = min((line_distance(point, line["geometry"]), i) for i, (line, _) in enumerate(lines))
            line, kind = lines[index]
            actual = ship.get("nearest_infrastructure") or {}
            for field, value in dict(name=line["properties"]["name"], kind=kind, placeholder=line["properties"].get("placeholder", False)).items():
                check(key, f"nearest_infrastructure.{field}", value, actual.get(field, MISSING), "Nearest current context route differs from cached connector")
            check(key, "nearest_infrastructure.distance_m", metres, actual.get("distance_m", MISSING), "Independent geodesic segment minimization differs by >2%", relative=True)

    target = datetime.fromisoformat(table.schema.metadata[b"acquisition_time_utc"].decode())
    window_seconds = settings["ais_lookup"]["window_minutes"] * 60
    footprint = shape(lookup["footprint"])
    check("scene", "footprint", lookup["footprint"], document["scene"].get("footprint", MISSING), "Catalogue/lookup footprint differs")
    check("AIS input", "unique MMSI", len(ais), len(by_mmsi), "Upstream Parquet contains duplicate MMSIs")
    check("AIS input", "time window seconds", window_seconds, (datetime.fromisoformat(lookup['window_end_utc']) - target).total_seconds(), "Lookup window differs from configured audit window")
    expected_rows = [r for r in ais if eligible_ais(r, run.name, target, footprint, window_seconds)]
    positions = document.get("ais_positions", [])
    check("ais_positions", "count", len(expected_rows), len(positions), "AIS footprint/time-window filtering differs")
    check("ais_positions", "MMSIs", sorted(r["mmsi"] for r in expected_rows), sorted(p["mmsi"] for p in positions), "AIS membership differs from footprint and inclusive ±window")
    matched_mmsi = {f["properties"]["mmsi"] for f in matched if f["properties"]["category"] == "matched"}
    for i, position in enumerate(positions):
        key = f"AIS {position['mmsi']} row {i}"
        row = by_mmsi.get(position["mmsi"])
        if row is None:
            check(key, "source row", "present", MISSING, "AIS marker lacks scene Parquet row")
            continue
        check(key, "eligible", True, eligible_ais(row, run.name, target, footprint, window_seconds), "AIS row lies outside scene footprint/time window or has invalid provenance")
        for field, source in (("lon", "lon"), ("lat", "lat"), ("course", "cog"), ("name", "name")):
            value = row.get(source)
            if field == "course" and (value is None or not math.isfinite(value)):
                value = None
            check(key, field, value, position.get(field, MISSING), "AIS marker metadata differs from Parquet")
        check(key, "matched", position["mmsi"] in matched_mmsi, position.get("matched", MISSING), "AIS matched flag differs from match.geojson")
    paths = [run / n for n in ("ships.json", "risk.geojson", "match.geojson", "ais_at_scene.parquet", "ais_lookup.summary.json")]
    paths += sorted((data / "context").glob("*.geojson"))
    return dict(scene=run.name, checks=checks, ships=len(ships), ais_input=len(ais), ais_positions=len(positions), counts=expected,
                maximum_relative_distance_errors=errors, mismatches=mismatches,
                sha256={str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    settings = yaml.safe_load(args.config.read_text())
    results = [audit_scene(args.data, run, settings) for run in sorted((args.data / "runs").iterdir()) if (run / "ships.json").is_file()]
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(dict(scenes=len(results), checks=sum(r['checks'] for r in results), mismatches=sum(len(r['mismatches']) for r in results))))
    if any(result["mismatches"] for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
