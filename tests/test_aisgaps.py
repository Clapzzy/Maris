from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
import sqlite3

import pytest
from shapely.geometry import Polygon

from maris import aisgaps, risk

FIXTURE = Path(__file__).parent / "fixtures/aisgaps/tracks.json"
START = risk.utc_time("2026-11-27T00:00:00Z")
SCENE = "S1A_IW_GRDH_1SDV_20261127T030000_20261127T030025_061234_079ABC_ABCD"
LAND = Polygon([[-1, -1], [0, -1], [0, 1], [-1, 1]])
CABLE = dict(type="Feature", geometry=dict(type="LineString", coordinates=[[.1, -1], [.1, 1]]),
             properties=dict(name="test cable", source="hand fixture", placeholder=False))
LAYERS = dict(cables=[CABLE], pipelines=[])


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "ais/ais.sqlite"
    path.parent.mkdir()
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE positions (mmsi INTEGER, timestamp_utc TEXT, lon REAL, lat REAL, sog REAL)")
    fixture = json.loads(FIXTURE.read_text())
    for track in fixture["tracks"]:
        db.executemany("INSERT INTO positions VALUES (?, ?, ?, 0, ?)", [
            (track["mmsi"], (START + timedelta(hours=h)).isoformat(), lon, track["sog"])
            for h, lon in zip(track["hours"], track["longitudes"])])
    db.commit()
    try:
        yield path, db, fixture
    finally:
        db.close()


def extract(path, until=3, settings=None, layers=LAYERS, land=LAND):
    reports = aisgaps.read_reports(path, START, START + timedelta(hours=until))
    return aisgaps.extract_events(reports, settings or aisgaps.load_config()["aisgaps"],
                                  land, layers, (0, 0), .01)


def test_offshore_gaps_port_exclusion_loiter_and_future(archive):
    path, _, fixture = archive
    events = extract(path)
    expected = fixture["until_3h"]
    for kind, hours_key in (("gap", "gap_hours"), ("loiter", "loiter_hours")):
        selected = [f["properties"] for f in events if f["properties"]["kind"] == kind]
        assert [f["mmsi"] for f in selected] == expected[kind + "_mmsis"]
        assert [f[hours_key] for f in selected] == expected[hours_key]
        assert all(f["source"] == "own AIS log" for f in selected)
        assert all("last_position" in f and "next_position" in f for f in selected)
    full = extract(path, until=4)
    assert {f["properties"]["mmsi"] for f in full if f["properties"]["kind"] == "gap"} == {111, 777, 888}
    assert {f["properties"]["mmsi"] for f in full if f["properties"]["kind"] == "loiter"} == {444, 999}
    assert all(r["time"] <= START + timedelta(hours=3) for r in aisgaps.read_reports(path, START, START + timedelta(hours=3)))
    for f in events:
        assert risk.shape(f["geometry"]).is_valid


def test_wal_visible_read_only_and_no_log_mutation(archive, monkeypatch):
    path, writer, _ = archive
    assert Path(str(path) + "-wal").exists()
    before = path.read_bytes()
    connect = sqlite3.connect
    calls = []

    def reader(database, **kwargs):
        assert database.endswith("?mode=ro") and kwargs["uri"]
        db = connect(database, **kwargs)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("INSERT INTO positions VALUES (0, '', 0, 0, 0)")
        calls.append(database)
        return db

    monkeypatch.setattr(aisgaps.sqlite3, "connect", reader)
    assert len(extract(path)) == 3
    assert calls and path.read_bytes() == before
    assert writer.execute("SELECT count(*) FROM positions WHERE mmsi=0").fetchone()[0] == 0


def test_missing_land_and_missing_speed_do_not_invent_evidence(archive):
    path, writer, _ = archive
    assert not any(f["properties"]["kind"] == "gap" for f in extract(path, land=None))
    writer.execute("UPDATE positions SET sog=NULL WHERE mmsi=444 AND timestamp_utc=?",
                   ((START + timedelta(hours=1)).isoformat(),))
    writer.commit()
    assert not any(f["properties"]["kind"] == "loiter" for f in extract(path))


def test_configurable_limits_and_pipeline_history(archive):
    path, _, _ = archive
    settings = dict(aisgaps.load_config()["aisgaps"], min_gap_hours=3, min_loiter_hours=2.1)
    events = extract(path, settings=settings)
    assert [(f["properties"]["kind"], f["properties"]["mmsi"]) for f in events] == [("gap", 777)]
    events = extract(path, layers=dict(cables=[], pipelines=[CABLE]))
    loiter = next(f for f in events if f["properties"]["kind"] == "loiter")
    assert loiter["properties"]["infrastructure_kind"] == "pipeline"


def test_risk_history_kind_separation_no_double_points_and_no_future(archive):
    path, _, _ = archive
    events = extract(path, until=4)
    features = [dict(type="Feature", id=str(mmsi), geometry=dict(type="Point", coordinates=[.5, 0]),
                     properties=dict(category="matched", mmsi=mmsi, sog=10))
                for mmsi in (111, 444, 888, 999)]
    output = risk.score_ships(features, dict(LAYERS, zones=[]), risk.load_config()["risk"],
                              START + timedelta(hours=3), events + events)
    assert [f["properties"]["points"] for f in output] == [2, 2, 0, 0]
    assert [f["properties"]["risk_terms"][0]["rule"] for f in output[:2]] == ["ais_gap", "slow_near_cable"]
    pipeline = deepcopy(events)
    for f in pipeline:
        if f["properties"]["kind"] == "loiter":
            f["properties"]["infrastructure_kind"] = "pipeline"
    output = risk.score_ships(features[1:2], dict(LAYERS, zones=[]), risk.load_config()["risk"],
                              START + timedelta(hours=3), pipeline)
    assert output[0]["properties"]["risk_terms"][0]["rule"] == "loiter_near_infrastructure"
    features[1]["geometry"]["coordinates"] = [.1, 0]
    features[1]["properties"]["sog"] = 1
    output = risk.score_ships(features[1:2], dict(LAYERS, zones=[]), risk.load_config()["risk"],
                              START + timedelta(hours=3), events)
    assert [t["rule"] for t in output[0]["properties"]["risk_terms"]] == ["infrastructure_near", "slow_near_cable"]


def test_scene_output_cutoff_provenance_no_clobber(archive, monkeypatch):
    path, _, _ = archive
    data = path.parents[1]
    monkeypatch.setattr(aisgaps, "load_land", lambda _: LAND)
    (data / "context").mkdir()
    (data / "context/land.gpkg").touch()
    monkeypatch.setattr(aisgaps, "load_layer", lambda _, layer: LAYERS[layer])
    for layer in LAYERS:
        (data / "context" / f"{layer}.geojson").touch()
    config = aisgaps.load_config()
    config["aoi"]["bbox"] = [-1, -1, 1, 1]
    import yaml
    config_path = data / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    summary = aisgaps.aisgaps(data, config_path, scene=SCENE)
    run = data / "runs" / SCENE
    events = json.loads((run / "aisgaps.geojson").read_text())
    assert summary["counts_by_kind"] == {"gap": 2, "loiter": 1}
    assert summary["until"] == "2026-11-27T03:00:00+00:00"
    assert summary["scene_id"] == SCENE
    assert all(f["properties"]["scene_id"] == SCENE for f in events["features"])
    before = (run / "aisgaps.geojson").read_bytes()
    with pytest.raises(FileExistsError):
        aisgaps.aisgaps(data, config_path, scene=SCENE)
    assert (run / "aisgaps.geojson").read_bytes() == before
    with pytest.raises(ValueError, match="fixes the cutoff"):
        aisgaps.aisgaps(data, config_path, scene=SCENE, until="2026-11-28T00:00:00Z")


def test_standalone_cli_and_missing_archive(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    out = tmp_path / "gfw/gaps_ownlog.geojson"
    aisgaps.main(["--since", "2026-11-27", "--until", "2026-11-28T00:00:00Z", "--out", str(out)])
    summary = json.loads(capsys.readouterr().out)
    assert summary["counts_by_kind"] == {"gap": 0, "loiter": 0}
    assert summary["warnings"]
    assert not (tmp_path / "ais/ais.sqlite").exists()
    assert json.loads(out.read_text())["features"] == []
    assert out.with_suffix(".summary.json").exists()


def test_scene_replay_keeps_only_observed_prefix_of_later_loiter(archive, monkeypatch):
    path, writer, _ = archive
    data = path.parents[1]
    for hour in (2.5, 3, 3.5, 4):
        writer.execute("INSERT INTO positions VALUES (?, ?, ?, ?, ?)",
                       (444, (START + timedelta(hours=hour)).isoformat(), .1, 0, 1))
    writer.commit()
    # A full export closes this streak after acquisition, so it cannot supply
    # the evidence known at 03:00. The scene extraction retains the observed prefix.
    full = extract(path, until=4)
    assert "444" not in risk.gap_mmsis(full, START + timedelta(hours=3), 7, kind="loiter")
    events = extract(path, until=3)
    loiter = next(f for f in events if f["properties"]["kind"] == "loiter")
    assert loiter["properties"]["mmsi"] == 444
    assert loiter["properties"]["loiter_hours"] == 3
    assert loiter["properties"]["end"] == "2026-11-27T03:00:00+00:00"
    assert "444" in risk.gap_mmsis(events, START + timedelta(hours=3), 7, kind="loiter")
