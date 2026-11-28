"""Hand-placed raw reception evidence is independent of estimated AIS tracks."""
import json
from pathlib import Path
import sqlite3

import pytest

from maris import match, risk, alerts, app_data

FIXTURE = Path(__file__).parent / "fixtures/aisgaps/coverage.json"
SCENE = "S1A_IW_GRDH_1SDV_20261127T195959_20261127T200001_061234_07ABCD_1234"


def test_report_threshold_and_local_neighbourhood():
    fixture = json.loads(FIXTURE.read_text())
    radar = [dict(type="Feature", id=str(i), geometry=dict(type="Point", coordinates=[lon, 0]),
                  properties={}) for i, lon in enumerate(fixture["radar_longitudes"])]
    for count, expected in fixture["cases"]:
        reports = [dict(mmsi=1, lon=fixture["report_longitude"], lat=0)] * count
        output = match.match_features(radar, [], match.load_settings(), coverage_reports=reports)
        assert [f["properties"]["category"] for f in output] == expected
        assert [f["properties"]["ais_coverage_reports"] for f in output] == [count, 0]
    custom = dict(match.load_settings(), min_coverage_reports=19, coverage_radius_m=120000)
    output = match.match_features(radar, [], custom, coverage_reports=reports[:19])
    assert [f["properties"]["category"] for f in output] == ["dark", "dark"]


def test_raw_window_footprint_counts_and_read_only(tmp_path):
    (tmp_path / "ais").mkdir()
    archive = tmp_path / "ais/ais.sqlite"
    with sqlite3.connect(archive) as writer:
        writer.execute("CREATE TABLE positions (mmsi, timestamp_utc, lon, lat)")
        writer.executemany("INSERT INTO positions VALUES (?, ?, ?, ?)", [
            (1, "2026-11-27T19:30:00Z", .1, 0),
            (1, "2026-11-27T20:30:00+00:00", .1, 0),
            (2, "2026-11-27T20:00:00Z", .2, 0),
            (3, "2026-11-27T20:00:00Z", 2, 0),  # outside footprint
            (4, "2026-11-27T20:30:01Z", .1, 0)])  # outside window
    (tmp_path / "scenes.json").write_text(json.dumps([dict(name=SCENE,
        mid_time="2026-11-27T20:00:00Z", footprint=dict(type="Polygon",
        coordinates=[[[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]]]))]))
    before = archive.read_bytes()
    metadata = dict(scene_id=SCENE, acquisition_time_utc="2026-11-27T20:00:00Z")
    reports, summary, inputs = match.reception_coverage(tmp_path, metadata, match.ROOT / "config.yaml")
    assert summary["reports"] == 3
    assert summary["distinct_mmsis"] == 2
    assert len(reports) == 3
    assert str(archive) in inputs
    assert archive.read_bytes() == before


def test_unverified_risk_and_display_wording():
    metadata = dict(scene_id=SCENE, acquisition_time="2026-11-27T19:59:59+00:00")
    feature = dict(type="Feature", id="unverified", geometry=dict(type="Point", coordinates=[0, 0]),
                   properties=dict(category="no_ais_coverage", source="radar", **metadata))
    layers = dict(cables=[], pipelines=[], zones=[])
    output = risk.score_ships([feature], layers, risk.load_config()["risk"],
                              risk.utc_time(metadata["acquisition_time"]))
    props = output[0]["properties"]
    assert props["points"] == 0 and props["level"] == "low"
    assert "No AIS reception here at this time" in props["reasons"]
    assert "dark" not in props["reasons"].lower()
    document = dict(type="FeatureCollection", features=output, **metadata)
    assert alerts.build_records(document, SCENE) == []
    # Proximity or other evidence may still justify a MEDIUM alert.
    props.update(points=3, level="medium")
    text = alerts.build_records(document, SCENE)[0]["text"]
    assert "Unverified (no AIS coverage)" in text
    assert "dark" not in text.lower()
    assert app_data.demo_metrics({"counts_by_category": {"no_ais_coverage": 1}}, "match", "categories")[0]["label"] == "Unverified (no AIS coverage)"


@pytest.mark.parametrize("key,value", [("min_coverage_reports", -1), ("min_coverage_reports", True),
                                       ("coverage_radius_m", 0)])
def test_invalid_coverage_config(tmp_path, key, value):
    import yaml
    config = yaml.safe_load((match.ROOT / "config.yaml").read_text())
    config["match"][key] = value
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match=key):
        match.load_settings(path)
