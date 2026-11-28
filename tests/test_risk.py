from copy import deepcopy
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
from shapely.geometry import Polygon
import yaml

from maris import risk

FIXTURE = Path(__file__).parent / "fixtures" / "risk"
ACQUISITION = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)
SCENE = "S1A_IW_GRDH_1SDV_20261127T120000_20261127T120025_061234_079ABC_ABCD"
METRES_PER_DEGREE = 111319.49079327357


def ship(lon=0.2, lat=0, **properties):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"category": "matched", "mmsi": None, "distance_m": None,
                           **properties}}


def line(name="Balchik–Poti", lon=0):
    return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[lon, -1], [lon, 1]]},
            "properties": {"name": name, "source": "placeholder", "placeholder": True}}


def layers():
    return {"cables": [line()], "pipelines": [], "zones": []}


def gap(start="2026-11-25T00:00:00Z", end="2026-11-26T00:00:00Z", **properties):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]},
            "properties": {"mmsi": 111111111, "start": start, "end": end, **properties}}


def score(features, context=None, settings=None, gaps=(), land=None):
    return risk.score_ships(features, context or layers(), settings or risk.load_config()["risk"],
                            ACQUISITION, gaps, land)


def upstream_match(name, radar_length=None):
    from maris.match import match_features, load_settings

    inputs = json.loads((FIXTURE / "upstream_match.json").read_text())[name]
    if radar_length is not None:
        inputs["radar"][0]["properties"]["length_m"] = radar_length
    # These risk fixtures explicitly model received AIS near the radar.
    reception = [dict(mmsi=1, lon=f["geometry"]["coordinates"][0],
                      lat=f["geometry"]["coordinates"][1])
                 for f in inputs["radar"] for _ in range(20)]
    features = match_features(settings=load_settings(), coverage_reports=reception, **inputs)
    for feature in features:
        feature["properties"].update(scene_id=SCENE, acquisition_time=ACQUISITION.isoformat())
    return features


def upstream_gaps():
    from maris.gfw import gap_features

    page = json.loads((FIXTURE / "upstream_gaps.json").read_text())
    client = SimpleNamespace(settings={"gaps_dataset": "public-global-gaps-events:latest"},
                             pages=lambda *args: [page])
    return gap_features(client, [-1, -1, 1, 1], date(2026, 11, 20), date(2026, 11, 28))


@pytest.mark.parametrize("event_id,expected", [
    ("recent-open", 2), ("old-open", 2), ("acquisition-open", 2),
    ("future-open", 0), ("identity-only-open", 0),
])
def test_upstream_ongoing_gaps(event_id, expected):
    event = next(f for f in upstream_gaps() if f["id"] == event_id)
    assert event["properties"]["end"] is None
    props = score([ship(mmsi=111111111)], gaps=[event, event])[0]["properties"]
    assert props["points"] == expected


def test_scene_with_cached_ongoing_gaps(scene_files):
    data, run, config_path = scene_files
    directory = data / "gfw"
    directory.mkdir()
    (directory / "gaps_2026-11-20_2026-11-28.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": upstream_gaps()}))
    summary = risk.risk(SCENE, data, config_path)
    assert summary["counts_by_level"] == {"low": 0, "medium": 0, "high": 2}
    assert summary["evidence"]["gap_events"] == 5
    assert summary["evidence"]["gap_events_without_mmsi"] == 1
    props = json.loads((run / "risk.geojson").read_text())["features"][1]["properties"]
    assert props["points"] == 6  # Spoof 3 + gap once 2 + length 1.


def test_not_observable_ais_is_neither_scored_nor_a_ship_neighbour():
    features = upstream_match("not_observable")
    original = deepcopy(features)
    # Excluded AIS within 2 km cannot hide dark; the distant long AIS cannot spoof.
    assert [f["properties"]["category"] for f in features] == [
        "dark", "not_observable", "not_observable"]
    for feature in features[1:]:
        assert feature["properties"]["nearest_unmatched_radar_id"] is None
        assert feature["properties"]["nearest_unmatched_radar_distance_m"] is None
    land = Polygon([[-1, -1], [-.5, -1], [-.5, 1], [-1, 1]])
    results = score(features, land=land)
    assert [f["id"] for f in results] == ["vessel"]
    assert results[0]["properties"]["points"] == 3  # Dark only; no false offshore +2.
    assert results[0]["properties"]["nearest_ship_distance_m"] is None
    assert features == original


@pytest.mark.parametrize("only_excluded", [False, True])
def test_not_observable_excluded_from_scene_ship_counts(scene_files, only_excluded):
    data, run, config_path = scene_files
    add_land(data)
    document = json.loads((run / "match.geojson").read_text())
    document["features"] = upstream_match("not_observable")[1 if only_excluded else 0:]
    # Keep ignored_count separate from the two outside-mask AIS positions.
    document["features"].append(upstream_match("ignored")[1])
    source = run / "match.geojson"
    source.write_text(json.dumps(document))
    before = source.read_bytes()
    summary = risk.risk(SCENE, data, config_path)
    assert summary["count"] == (0 if only_excluded else 1)
    assert summary["not_observable_count"] == 2
    assert summary["ignored_count"] == 1
    assert summary["counts_by_level"] == {"low": 0, "medium": 0 if only_excluded else 1, "high": 0}
    assert summary["evidence"]["ships_without_ais_speed"] == (0 if only_excluded else 1)
    output = json.loads((run / "risk.geojson").read_text())
    assert [f["id"] for f in output["features"]] == ([] if only_excluded else ["vessel"])
    assert json.loads((run / "risk.summary.json").read_text()) == summary
    assert (run / "risk.png").is_file()
    assert source.read_bytes() == before


def test_ignored_platform_is_neither_scored_nor_a_ship_neighbour():
    features = upstream_match("ignored")
    original = deepcopy(features)
    assert [f["properties"]["category"] for f in features] == ["dark", "ignored"]
    land = Polygon([[-1, -1], [-.5, -1], [-.5, 1], [-1, 1]])
    results = score(features, land=land)
    assert [f["id"] for f in results] == ["vessel"]
    assert results[0]["properties"]["points"] == 3
    assert results[0]["properties"]["nearest_ship_distance_m"] is None
    assert features == original


@pytest.mark.parametrize("only_ignored", [False, True])
def test_ignored_platform_excluded_from_scene_ship_counts(scene_files, only_ignored):
    data, run, config_path = scene_files
    add_land(data)
    document = json.loads((run / "match.geojson").read_text())
    document["features"] = upstream_match("ignored")[1 if only_ignored else 0:]
    (run / "match.geojson").write_text(json.dumps(document))
    summary = risk.risk(SCENE, data, config_path)
    assert summary["count"] == (0 if only_ignored else 1)
    assert summary["ignored_count"] == 1
    assert summary["counts_by_level"] == {"low": 0, "medium": 0 if only_ignored else 1, "high": 0}
    assert summary["evidence"]["ships_without_ais_speed"] == (0 if only_ignored else 1)
    output = json.loads((run / "risk.geojson").read_text())
    assert [f["id"] for f in output["features"]] == ([] if only_ignored else ["vessel"])
    assert (run / "risk.png").is_file()


@pytest.mark.parametrize("radar_length,total", [(None, 6), (90, 5), (110, 6)])
def test_matched_nested_ais_measurements_and_radar_length_precedence(radar_length, total):
    matched = upstream_match("competition", radar_length)[0]
    assert matched["properties"]["category"] == "matched"
    assert "sog" not in matched["properties"]
    props = score([matched])[0]["properties"]
    # Cable 3 + AIS slow 2 + length 1 when >100 m; radar length wins.
    assert props["points"] == total
    assert "AIS speed 1.5 kn near cable +2" in props["reasons"]


def test_upstream_radar_competing_for_assigned_ais_is_scored():
    features = upstream_match("competition")
    assert [f["properties"]["category"] for f in features] == ["matched", "unmatched_radar"]
    props = score(features)[1]["properties"]
    assert props["points"] == 3  # Cable only; competition is not evidence of silence/spoofing.
    assert [term["rule"] for term in props["risk_terms"]] == ["infrastructure_near"]


def test_cli_fixture_spoofing_is_inside_upstream_gate():
    from maris.match import distance_matrix, load_settings

    features = json.loads((FIXTURE / "match.geojson").read_text())["features"]
    radar, ais = features
    distance = distance_matrix([radar["geometry"]["coordinates"]],
                               [ais["geometry"]["coordinates"]])[0, 0]
    assert distance <= load_settings()["spoof_radius_m"]
    assert ais["properties"]["nearest_unmatched_radar_distance_m"] == pytest.approx(distance)
    assert features == upstream_match("spoof")


def test_nested_ais_speed_summary(scene_files):
    data, run, config_path = scene_files
    document = json.loads((run / "match.geojson").read_text())
    document["features"] = upstream_match("competition")[:1]
    (run / "match.geojson").write_text(json.dumps(document))
    summary = risk.risk(SCENE, data, config_path)
    assert summary["evidence"]["ships_without_ais_speed"] == 0
    assert summary["counts_by_level"] == {"low": 0, "medium": 0, "high": 1}


@pytest.mark.parametrize("setup", ["densification", "transformer"])
def test_scene_reuses_geometry_setup(setup, monkeypatch):
    from collections import Counter
    from shapely.geometry import shape

    context = {key: json.loads((FIXTURE / f"{key}.geojson").read_text())["features"]
               for key in ("cables", "pipelines", "zones")}
    land = shape(json.loads((FIXTURE / "land.geojson").read_text())["features"][0]["geometry"])
    features = upstream_match("competition") + upstream_match("ignored")[1:]
    densified, transformers = [], []
    original_segmentize, original_from_crs = risk.segmentize, risk.Transformer.from_crs

    def segmentize_once(geometry, length):
        densified.append(geometry.wkb)
        return original_segmentize(geometry, length)

    def transformer_once(*args, **kwargs):
        transformers.append(args[1])
        return original_from_crs(*args, **kwargs)

    monkeypatch.setattr(risk, "segmentize", segmentize_once)
    monkeypatch.setattr(risk.Transformer, "from_crs", transformer_once)
    results = score(features, context, land=land)
    # Cable 3 + offshore neighbour 2 on each, plus matched AIS slow 2/length 1.
    assert [f["properties"]["points"] for f in results] == [8, 5]
    for feature, lon in zip(results, [.01, .011]):
        assert feature["properties"]["nearest_infrastructure_distance_m"] == pytest.approx(
            lon * METRES_PER_DEGREE, abs=.01)
    if setup == "densification":
        expected = [shape(context[key][0]["geometry"]).wkb for key in ("cables", "pipelines")]
        assert Counter(densified) == Counter([*expected, land.wkb])
    else:
        assert len(transformers) == 2  # One per ship, none for the ignored platform.
        assert len(set(transformers)) == 2  # Each ship has its own projection centre.


@pytest.mark.parametrize("case", json.loads((FIXTURE / "cases.json").read_text()), ids=lambda c: c["id"])
def test_hand_calculated_rules(case):
    context = layers()
    props = {k: case[k] for k in ("category", "mmsi", "sog", "length", "length_m") if k in case}
    features = [ship(case["lon"], **props)]
    if case.get("neighbour"):
        features.append(ship(case["lon"] + .001))
    if case.get("zone"):
        x = case["lon"]
        context["zones"] = [{"type": "Feature", "properties": {"name": "Fixture zone", "kind": case["zone"]},
                              "geometry": {"type": "Polygon", "coordinates": [
                                  [[x-.01, -.01], [x+.01, -.01], [x+.01, .01], [x-.01, .01], [x-.01, -.01]]]}}]
    land = Polygon([[-1, -1], [-.5, -1], [-.5, 1], [-1, 1]]) if case.get("land") else None
    original = deepcopy(features)
    result = score(features, context, gaps=[gap()] if case.get("gap") else [], land=land)[0]["properties"]
    assert result["points"] == case["expected"]
    expected_level = "low" if case["expected"] < 3 else "medium" if case["expected"] < 6 else "high"
    assert result["level"] == expected_level
    assert result["reasons"].endswith(f" = {case['expected']}, {expected_level.upper()}")
    assert features == original


def test_exact_plain_reason_and_nearest_metadata():
    props = score([ship(.012576414, category="dark")])[0]["properties"]
    assert props["reasons"] == "Dark +3, 1.4 km from cable Balchik–Poti +3 = 6, HIGH"
    assert props["nearest_infrastructure_name"] == "Balchik–Poti"
    assert props["nearest_infrastructure_distance_m"] == pytest.approx(1400, abs=.01)
    assert props["nearest_infrastructure_placeholder"] is True


@pytest.mark.parametrize("distance,total", [(1999, 3), (2000, 3), (2001, 1), (9999, 1), (10000, 1), (10001, 0)])
def test_infrastructure_band_boundaries(distance, total):
    assert score([ship(distance / METRES_PER_DEGREE)])[0]["properties"]["points"] == total


def test_pipeline_nearest_does_not_award_slow_cable_points():
    context = {"cables": [line(lon=-1)], "pipelines": [line("Pipe")], "zones": []}
    props = score([ship(.01, mmsi=111111111, sog=0)], context)[0]["properties"]
    assert props["points"] == 3
    assert props["nearest_infrastructure_kind"] == "pipeline"
    # A nearby cable counts for slow motion even when the pipeline is nearer.
    context["cables"] = [line(lon=-.01)]
    assert score([ship(.01, mmsi=111111111, sog=0)], context)[0]["properties"]["points"] == 5


@pytest.mark.parametrize("start,end,expected", [
    ("2026-11-19T00:00:00Z", "2026-11-20T11:59:59Z", 0),
    ("2026-11-19T00:00:00Z", "2026-11-20T12:00:00Z", 2),
    ("2026-11-27T12:00:01Z", "2026-11-28T00:00:00Z", 0),
    ("2026-11-27T11:00:00Z", "2026-11-28T00:00:00Z", 2),
])
def test_gap_window_and_duplicates(start, end, expected):
    event = gap(start, end)
    props = score([ship(mmsi=111111111)], gaps=[event, event])[0]["properties"]
    assert props["points"] == expected


def test_vessel_id_is_not_mmsi_and_gap_order_is_validated():
    assert score([ship(mmsi=111111111)], gaps=[gap(mmsi=None, vessel_id="111111111")])[0]["properties"]["points"] == 0
    with pytest.raises(ValueError, match="end precedes"):
        score([ship()], gaps=[gap(start="2026-11-28T00:00:00Z")])


@pytest.mark.parametrize("separation,expected", [(499, 2), (500, 2), (501, 0)])
def test_neighbour_metric_boundary(separation, expected):
    land = Polygon([[-1, -1], [-.5, -1], [-.5, 1], [-1, 1]])
    props = score([ship(), ship(.2 + separation / METRES_PER_DEGREE)], land=land)[0]["properties"]
    assert props["points"] == expected
    # No land or a lone ship cannot supply evidence of offshore rendezvous.
    assert score([ship(), ship(.201)])[0]["properties"]["points"] == 0
    assert score([ship()], land=land)[0]["properties"]["points"] == 0


def test_offshore_distance_uses_land_not_ports():
    land = Polygon([[.19, -.01], [.21, -.01], [.21, .01], [.19, .01]])
    props = score([ship(), ship(.201)], land=land)[0]["properties"]
    assert props["offshore_distance_m"] == 0
    assert props["points"] == 0


def test_config_changes_points_thresholds_and_levels():
    settings = risk.load_config()["risk"]
    settings["points"]["dark"] = 8
    settings["levels"]["high_min"] = 9
    assert score([ship(category="dark")], settings=settings)[0]["properties"]["level"] == "medium"
    settings["thresholds"]["infrastructure_outer_m"] = 30000
    assert score([ship(category="dark")], settings=settings)[0]["properties"]["points"] == 9


@pytest.mark.parametrize("field,value", [("sog", float("nan")), ("sog", -1), ("length_m", -2)])
def test_bad_measurements_rejected(field, value):
    with pytest.raises(ValueError, match="invalid"):
        score([ship(**{field: value})])


@pytest.fixture
def scene_files(tmp_path):
    run = tmp_path / "runs" / SCENE
    run.mkdir(parents=True)
    shutil.copyfile(FIXTURE / "match.geojson", run / "match.geojson")
    context = tmp_path / "context"
    context.mkdir()
    for layer in ("cables", "pipelines", "zones"):
        shutil.copyfile(FIXTURE / f"{layer}.geojson", context / f"{layer}.geojson")
    config = risk.load_config()
    config["aoi"]["bbox"] = [-1, -1, 1, 1]
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    return tmp_path, run, config_path


def add_land(data, crs="EPSG:4326"):
    import pyogrio.raw

    _, _, geometries, _ = pyogrio.raw.read(FIXTURE / "land.geojson")
    pyogrio.raw.write(str(data / "context" / "land.gpkg"), geometries, [], [],
                     layer="land", driver="GPKG", geometry_type="Polygon", crs=crs)


def add_gaps(data):
    directory = data / "gfw"
    directory.mkdir()
    source = FIXTURE / "gaps_2026-11-20_2026-11-27.geojson"
    shutil.copyfile(source, directory / source.name)


def assert_no_outputs(run):
    assert not any((run / name).exists() for name in risk.OUTPUTS)
    assert not list(run.glob(".risk-*"))


def test_cli_outputs_cached_evidence_and_preserves_inputs(scene_files):
    from PIL import Image
    import numpy as np

    data, run, config_path = scene_files
    add_land(data)
    add_gaps(data)
    before = {path: path.read_bytes() for path in data.rglob("*") if path.is_file()}
    result = subprocess.run(
        [sys.executable, "-B", "-m", "maris.risk", "--scene", SCENE, "--config", str(config_path)],
        env=dict(os.environ, MARIS_DATA=str(data)), capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    summary = json.loads((run / "risk.summary.json").read_text())
    assert json.loads(result.stdout) == summary
    assert summary["count"] == 2
    assert summary["counts_by_level"] == {"low": 0, "medium": 0, "high": 2}
    assert summary["thresholds"] == risk.load_config(config_path)["risk"]
    assert summary["runtime_seconds"] > 0
    assert summary["warnings"] == []
    assert summary["context"]["cables"]["placeholder_count"] == 1
    assert summary["context"]["pipelines"]["approximate_count"] == 1
    assert summary["context"]["zones"]["placeholder_count"] == 1
    assert summary["evidence"] == {"offshore_available": True, "gap_files": 1,
        "gap_events": 2, "loiter_events": 0, "gap_events_without_mmsi": 1, "ships_without_ais_speed": 1}
    assert set(summary["input_files"]) == {str(path) for path in before if path != config_path}
    assert summary["output_files"] == list(risk.OUTPUTS)
    original = json.loads((FIXTURE / "match.geojson").read_text())
    output = json.loads((run / "risk.geojson").read_text())
    for obj in (summary, output, *(f["properties"] for f in output["features"])):
        assert obj["scene_id"] == SCENE
        assert obj["acquisition_time"] == "2026-11-27T12:00:00+00:00"
        assert obj["acquisition_end"] == "2026-11-27T12:00:25+00:00"
    for old, new in zip(original["features"], output["features"]):
        assert new["id"] == old["id"]
        assert new["geometry"] == old["geometry"]
        assert all(new["properties"][key] == value for key, value in old["properties"].items())
    dark, spoof = [feature["properties"] for feature in output["features"]]
    assert dark["reasons"] == "Dark +3, 1.4 km from cable Balchik–Poti +3 = 6, HIGH"
    assert spoof["reasons"] == "Suspected spoofing +3, AIS gap in last 7 days +2, Length 101 m +1 = 6, HIGH"
    assert dark["nearest_infrastructure_distance_m"] == pytest.approx(1400, abs=.01)
    assert spoof["offshore_distance_m"] > 55000
    with Image.open(run / "risk.png") as quicklook:
        assert quicklook.size == (900, 600)
        assert quicklook.info["scene_id"] == SCENE
        assert quicklook.info["acquisition_time"] == summary["acquisition_time"]
        assert np.any(np.all(np.asarray(quicklook)[..., :3] == [197, 32, 48], axis=2))
    for path, content in before.items():
        assert path.read_bytes() == content


def test_optional_evidence_unavailable_is_disclosed(scene_files):
    data, run, config_path = scene_files
    summary = risk.risk(SCENE, data, config_path)
    assert summary["counts_by_level"] == {"low": 0, "medium": 1, "high": 1}
    assert summary["warnings"] == ["Offshore rule unavailable: no land polygons",
                                   "AIS gap evidence unavailable: no cached gap files"]
    assert summary["evidence"]["offshore_available"] is False
    features = json.loads((run / "risk.geojson").read_text())["features"]
    assert [f["properties"]["points"] for f in features] == [6, 4]
    assert all(f["properties"]["offshore_distance_m"] is None for f in features)


def test_empty_scene(scene_files):
    data, run, config_path = scene_files
    document = json.loads((run / "match.geojson").read_text())
    document["features"] = []
    (run / "match.geojson").write_text(json.dumps(document))
    summary = risk.risk(SCENE, data, config_path)
    assert summary["count"] == 0
    assert summary["not_observable_count"] == 0
    assert summary["counts_by_level"] == {"low": 0, "medium": 0, "high": 0}
    assert json.loads((run / "risk.geojson").read_text())["features"] == []
    assert (run / "risk.png").is_file()


@pytest.mark.parametrize("scope,key,value", [
    ("collection", "scene_id", "another scene"),
    ("collection", "acquisition_time", "2026-11-28T12:00:00Z"),
    ("collection", "acquisition_time", "2026-11-27T12:00:00"),
    ("collection", "scene_id", None),
    ("feature", "scene_id", "another scene"),
    ("feature", "acquisition_time", "2026-11-28T12:00:00Z"),
    ("feature", "acquisition_time", None),
    ("feature", "product_name", "another scene"),
])
def test_provenance_failures_publish_nothing(scene_files, scope, key, value):
    data, run, config_path = scene_files
    source = run / "match.geojson"
    document = json.loads(source.read_text())
    target = document if scope == "collection" else document["features"][0]["properties"]
    if value is None:
        target.pop(key)
    else:
        target[key] = value
    source.write_text(json.dumps(document))
    with pytest.raises(ValueError):
        risk.risk(SCENE, data, config_path)
    assert_no_outputs(run)


@pytest.mark.parametrize("problem", ["missing_match", "missing_context", "projected_match",
                                   "bad_point", "bad_category", "bad_zone", "bad_gap", "projected_land"])
def test_invalid_inputs_publish_nothing(scene_files, problem):
    data, run, config_path = scene_files
    source = run / "match.geojson"
    document = json.loads(source.read_text())
    if problem == "missing_match":
        source.unlink()
    elif problem == "missing_context":
        (data / "context" / "cables.geojson").unlink()
    elif problem == "projected_match":
        document["crs"] = {"properties": {"name": "EPSG:3857"}}
    elif problem == "bad_point":
        document["features"][0]["geometry"]["coordinates"] = [181, 0]
    elif problem == "bad_category":
        document["features"][0]["properties"]["category"] = "typo"
    elif problem == "bad_zone":
        source = data / "context" / "zones.geojson"
        document = json.loads(source.read_text())
        document["features"][0]["properties"]["kind"] = "typo"
    elif problem == "bad_gap":
        add_gaps(data)
        source = next((data / "gfw").glob("*.geojson"))
        document = json.loads(source.read_text())
        document["features"][0]["properties"]["end"] = "2020-01-01T00:00:00Z"
    elif problem == "projected_land":
        add_land(data, "EPSG:3857")
    if problem not in {"missing_match", "missing_context", "projected_land"}:
        source.write_text(json.dumps(document))
    with pytest.raises((ValueError, OSError)):
        risk.risk(SCENE, data, config_path)
    assert_no_outputs(run)


@pytest.mark.parametrize("name", risk.OUTPUTS)
def test_existing_outputs_never_overwritten(scene_files, name):
    data, run, config_path = scene_files
    target = run / name
    target.write_bytes(b"existing output")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        risk.risk(SCENE, data, config_path)
    assert target.read_bytes() == b"existing output"
    assert set(p.name for p in run.iterdir()) == {"match.geojson", name}


def test_broken_output_symlink_never_overwritten(scene_files):
    data, run, config_path = scene_files
    target = run / "risk.geojson"
    target.symlink_to(run / "missing.geojson")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        risk.risk(SCENE, data, config_path)
    assert target.is_symlink()


def test_publication_race_rolls_back_own_outputs_only(scene_files, monkeypatch):
    data, run, config_path = scene_files
    original_link = os.link

    def concurrent_link(source, target):
        if target.name == "risk.png":
            target.write_bytes(b"concurrent output")
        original_link(source, target)

    monkeypatch.setattr(risk.os, "link", concurrent_link)
    with pytest.raises(FileExistsError):
        risk.risk(SCENE, data, config_path)
    assert (run / "risk.png").read_bytes() == b"concurrent output"
    assert set(p.name for p in run.iterdir()) == {"match.geojson", "risk.png"}


def test_quicklook_failure_leaves_no_partial_outputs(scene_files, monkeypatch):
    data, run, config_path = scene_files

    def failed_quicklook(*args):
        raise OSError("fixture disk failure")

    monkeypatch.setattr(risk, "draw_quicklook", failed_quicklook)
    with pytest.raises(OSError, match="fixture disk failure"):
        risk.risk(SCENE, data, config_path)
    assert_no_outputs(run)


def test_quicklook_labels_placeholder_and_approximate_context(scene_files, monkeypatch):
    from matplotlib.figure import Figure

    data, _, config_path = scene_files
    labels = []
    original_savefig = Figure.savefig

    def capture_labels(figure, *args, **kwargs):
        labels.extend(text.get_text() for text in figure.texts)
        for ax in figure.axes:
            labels.append(ax.get_title())
            labels.extend(text.get_text() for text in ax.texts)
        original_savefig(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture_labels)
    risk.risk(SCENE, data, config_path)
    assert "Risk points per ship — placeholder context" in labels
    assert "Balchik–Poti [placeholder]" in labels
    assert "Fixture pipeline [approximate]" in labels
    assert "Fixture thin AIS [placeholder]" in labels
    assert "6" in labels and "4" in labels
    assert any("Offshore rule unavailable" in text for text in labels)


@pytest.mark.parametrize("group,key,value", [
    ("points", "dark", -1), ("points", "dark", 1.5), ("points", "dark", True),
    ("thresholds", "slow_speed_knots", float("nan")),
    ("thresholds", "infrastructure_outer_m", 1000),
    ("levels", "high_min", 2), (None, "line_segment_degrees", 0),
    (None, "quicklook_width_px", 1),
])
def test_invalid_config_rejected(scene_files, group, key, value):
    data, run, config_path = scene_files
    config = yaml.safe_load(config_path.read_text())
    target = config["risk"][group] if group else config["risk"]
    target[key] = value
    config_path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError):
        risk.risk(SCENE, data, config_path)
    assert_no_outputs(run)


def test_cli_requires_data_directory(monkeypatch, capsys):
    monkeypatch.delenv("MARIS_DATA", raising=False)
    with pytest.raises(SystemExit) as error:
        risk.main(["--scene", SCENE])
    assert error.value.code == 1
    assert "set MARIS_DATA" in capsys.readouterr().err


def test_cli_rejects_non_product_scene(scene_files, monkeypatch, capsys):
    data, run, _ = scene_files
    monkeypatch.setenv("MARIS_DATA", str(data))
    with pytest.raises(SystemExit) as error:
        risk.main(["--scene", "../../example"])
    assert error.value.code == 1
    assert "official Sentinel-1 product" in capsys.readouterr().err
    assert_no_outputs(run)


def test_ownlog_export_is_discovered_and_loiter_is_not_an_ais_gap(scene_files):
    data, run, config_path = scene_files
    directory = data / "gfw"
    directory.mkdir()
    event = gap(start="2026-11-27T08:00:00Z", end="2026-11-27T10:00:00Z",
                kind="loiter", source="own AIS log", infrastructure_kind="pipeline", loiter_hours=2)
    (directory / "gaps_ownlog.geojson").write_text(json.dumps(
        dict(type="FeatureCollection", features=[event, event])))
    summary = risk.risk(SCENE, data, config_path)
    output = json.loads((run / "risk.geojson").read_text())
    props = output["features"][1]["properties"]
    assert props["points"] == 6  # Spoof 3 + length 1 + historical loiter once 2.
    assert "loiter_near_infrastructure" in [t["rule"] for t in props["risk_terms"]]
    assert "ais_gap" not in [t["rule"] for t in props["risk_terms"]]
    assert summary["evidence"]["gap_events"] == 0
    assert summary["evidence"]["loiter_events"] == 2


def test_scene_history_overrides_full_log_export_for_replay(scene_files):
    data, run, config_path = scene_files
    directory = data / "gfw"
    directory.mkdir()
    event = gap(start="2026-11-27T08:00:00Z", end="2026-11-27T10:00:00Z",
                kind="gap", source="own AIS log", gap_hours=2)
    (directory / "gaps_ownlog.geojson").write_text(json.dumps(
        dict(type="FeatureCollection", features=[event])))
    metadata = risk.scene_metadata(SCENE)
    (run / "aisgaps.geojson").write_text(json.dumps(dict(type="FeatureCollection", **metadata,
        until=metadata["acquisition_time"], features=[])))
    summary = risk.risk(SCENE, data, config_path)
    output = json.loads((run / "risk.geojson").read_text())
    assert output["features"][1]["properties"]["points"] == 4
    assert summary["evidence"]["gap_events"] == 0
    assert str(run / "aisgaps.geojson") in summary["input_files"]


def test_scene_history_rejects_future_cutoff_before_publishing(scene_files):
    data, run, config_path = scene_files
    metadata = risk.scene_metadata(SCENE)
    (run / "aisgaps.geojson").write_text(json.dumps(dict(type="FeatureCollection", **metadata,
        until="2026-11-27T12:00:01+00:00", features=[])))
    with pytest.raises(ValueError, match="after scene acquisition"):
        risk.risk(SCENE, data, config_path)
    assert_no_outputs(run)
