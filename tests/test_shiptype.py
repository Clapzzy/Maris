from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from maris import shiptype

FIXTURE = Path(__file__).parent / "fixtures" / "shiptype"
CASES = json.loads((FIXTURE / "cases.json").read_text())
MODEL = dict(method="xview3:r34", is_vessel=True, is_fishing=True,
             score=0.91, fishing_score=0.82)
SCENE_FIXTURE = json.loads((FIXTURE / "scene.json").read_text())
SCENE = SCENE_FIXTURE["scene_id"]


def collection(features):
    metadata = {key: SCENE_FIXTURE[key] for key in ("scene_id", "acquisition_time")}
    features = deepcopy(features)
    for feature in features:
        feature["properties"].update(metadata)
    return dict(type="FeatureCollection", **metadata, features=features)


def write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))


@pytest.fixture
def scene_files(tmp_path):
    run = tmp_path / "runs" / SCENE
    write_json(run / "risk.geojson", collection(SCENE_FIXTURE["ships"]))
    archive = tmp_path / "ais" / "ais.sqlite"
    archive.parent.mkdir()
    with sqlite3.connect(archive) as connection:
        connection.executescript((FIXTURE / "ais.sql").read_text())
    model = tmp_path / "detectors" / "xview3" / "runs" / SCENE / "detect.geojson"
    write_json(model, collection(SCENE_FIXTURE["models"]))
    return tmp_path, run, archive, model


@pytest.fixture
def classifier_evidence(monkeypatch):
    from maris import classify

    evidence = {}
    for feature in collection(SCENE_FIXTURE["ships"])["features"]:
        feature["properties"].update(type_model="cargo", type_model_score=0.73)
        evidence[feature["id"]] = feature
    # Isolate wording from the reader's gate/provenance checks (test_classify.py).
    monkeypatch.setattr(classify, "ship_evidence", lambda *args: (evidence, {"passed": True}))
    return evidence


@pytest.mark.parametrize("kind", ["cargo", "tanker", "fishing", "other", "merchant"])
def test_classifier_label_and_provenance(scene_files, classifier_evidence, kind):
    data, run, _, _ = scene_files
    classifier_evidence["ship-000003"]["properties"]["type_model"] = kind
    summary = shiptype.shiptype(SCENE, data)
    output = json.loads((run / "shiptype.geojson").read_text())
    props = output["features"][2]["properties"]
    expected = f"probable type: {kind} (experimental)"
    assert props["type_label"] == expected
    assert props["type_class"] == kind
    assert props["type_source"] == "classify"
    assert props["type_confidence"] == 0.73
    assert props["type_model_file"] == str(run / "classify.geojson")
    assert props["type_model_id"] == "ship-000003"
    assert props["reasons"] == f"Dark +3, Length 140 m +1 = 4, MEDIUM; {expected}"
    assert summary["counts_by_source"] == {"ais": 1, "xview3": 1, "classify": 1}
    assert summary["classifier_gate"] == {"passed": True}
    assert summary["classifier_limitations"] == "OpenSARShip Chinese ports; Black Sea domain shift unmeasured"
    assert json.loads((run / "shiptype.summary.json").read_text()) == summary


@pytest.mark.parametrize("fishing,expected", [
    (True, b"probably fishing (radar model)"),
    (False, b"vessel; type unknown (radar model)"),
])
def test_classifier_does_not_change_ais_or_xview3_text(scene_files, classifier_evidence, fishing, expected):
    data, run, _, model = scene_files
    document = json.loads(model.read_text())
    document["features"][0]["properties"]["is_fishing"] = fishing
    write_json(model, document)
    shiptype.shiptype(SCENE, data)
    props = [f["properties"] for f in json.loads((run / "shiptype.geojson").read_text())["features"]]
    assert [p["type_source"] for p in props] == ["ais", "xview3", "classify"]
    assert props[0]["type_label"].encode("utf-8") == b"likely tanker (AIS)"
    assert props[0]["reasons"].encode("utf-8") == b"Length 140 m +1 = 1, LOW; likely tanker (AIS)"
    assert props[0]["type_class"] == "tanker"
    assert props[0]["type_confidence"] == "high"
    assert props[1]["type_label"].encode("utf-8") == expected
    assert props[1]["reasons"].encode("utf-8") == b"Dark +3 = 3, MEDIUM; " + expected
    assert props[1]["type_class"] == ("fishing" if fishing else "unknown")
    assert props[1]["type_confidence"] == (0.82 if fishing else 0.91)


@pytest.mark.parametrize("code,expected", CASES["mapping"].items())
def test_ais_mapping(code, expected):
    assert shiptype.ais_class(code) == expected


@pytest.mark.parametrize("code", [None, True, "bad", 70.5, float("nan"), float("inf")])
def test_invalid_ais(code):
    assert shiptype.ais_class(code) == "unknown"


@pytest.mark.parametrize("length,label", CASES["sizes"])
def test_size_wording(length, label):
    result = shiptype.classify(dict(category="dark", length_m=length), shiptype.load_settings())
    assert result == dict(type_class="unknown", type_source="size", type_confidence="low", type_label=label)


def test_precedence_and_no_nearest_ais_leak():
    props = dict(category="matched", mmsi=123456789, length_m=140, ais=dict(ship_type=70), **MODEL)
    original = deepcopy(props)
    settings = shiptype.load_settings()
    result = shiptype.classify(props, settings, static=dict(ship_type=80))
    assert result["type_class"] == "tanker"
    assert result["type_source"] == "ais"
    assert result["type_confidence"] == "high"
    assert result["type_label"] == "likely tanker (AIS)"
    assert shiptype.classify(props, settings)["type_class"] == "cargo"
    assert props == original
    props.update(category="dark", mmsi=None, nearest_ais_mmsi=123456789)
    result = shiptype.classify(props, settings, static=dict(ship_type=80))
    assert result["type_source"] == "xview3"
    assert result["type_class"] == "fishing"
    assert result["type_confidence"] == 0.82
    assert result["type_label"] == "probably fishing (radar model)"
    props.pop("is_fishing")
    assert shiptype.classify(props, settings)["type_source"] == "size"
    assert original["category"] == "matched"


@pytest.mark.parametrize("fishing,expected", [(0.5, "unknown"), (0.51, "fishing"), (False, "unknown")])
def test_model_threshold_and_nonfishing_does_not_mean_cargo(fishing, expected):
    result = shiptype.classify(dict(MODEL, is_fishing=fishing, length_m=140), shiptype.load_settings())
    assert result["type_class"] == expected
    assert result["type_source"] == "xview3"


@pytest.mark.parametrize("updates", [dict(is_vessel=False), dict(is_fishing=None),
                                     dict(method="cfar"), dict(score=None, fishing_score=None)])
def test_incomplete_model_falls_back(updates):
    props = dict(MODEL, length_m=140)
    props.update(updates)
    assert shiptype.classify(props, shiptype.load_settings())["type_source"] == "size"


def test_wording_is_idempotent():
    props = dict(type_source="ais", type_label="likely tanker (AIS)")
    text = shiptype.with_type_text("Dark +3 = 3, MEDIUM", props)
    assert text == "Dark +3 = 3, MEDIUM; likely tanker (AIS)"
    assert shiptype.with_type_text(text, props) == text
    assert shiptype.with_type_text("original", {}) == "original"


def test_cli_read_only_inputs_and_summary(scene_files):
    data, run, archive, model = scene_files
    before = {p: p.read_bytes() for p in (run / "risk.geojson", archive, model)}
    result = subprocess.run([sys.executable, "-B", "-m", "maris.shiptype", "--scene", SCENE],
                            env=dict(os.environ, MARIS_DATA=str(data)), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["counts_by_source"] == {"ais": 1, "xview3": 1, "size": 1}
    assert summary["counts_by_type"] == {"tanker": 1, "fishing": 1, "unknown": 1}
    assert summary["count"] == 3
    assert summary["thresholds"]["fishing_threshold"] == 0.5
    assert summary["runtime_seconds"] >= 0
    assert summary["input_files"] == list(map(str, before))
    output = json.loads((run / "shiptype.geojson").read_text())
    for record in [output, summary, *(f["properties"] for f in output["features"])]:
        assert record["scene_id"] == record["product_name"] == SCENE
        assert record["acquisition_time"] == SCENE_FIXTURE["acquisition_time"]
    props = [f["properties"] for f in output["features"]]
    assert props[0]["type_label"] == "likely tanker (AIS)"
    assert props[1]["type_model_id"] == "ship-000001"  # Ordinal ID is not an association.
    assert props[1]["type_confidence"] == 0.82
    assert props[2]["type_label"] == "large: cargo or tanker (size only)"
    assert props[2]["reasons"].endswith("large: cargo or tanker (size only)")
    assert [p["points"] for p in props] == [1, 3, 4]
    assert before == {p: p.read_bytes() for p in before}
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        shiptype.shiptype(SCENE, data)


def test_match_only_and_missing_optional_inputs(scene_files):
    data, run, archive, model = scene_files
    (run / "risk.geojson").rename(run / "match.geojson")
    archive.unlink()
    model.unlink()
    summary = shiptype.shiptype(SCENE, data)
    assert summary["counts_by_source"] == {"ais": 1, "size": 2}
    assert len(summary["warnings"]) == 2
    props = json.loads((run / "shiptype.geojson").read_text())["features"][0]["properties"]
    assert props["type_class"] == "cargo"  # Retained matched AIS metadata still works.
    assert summary["input_files"] == [str(run / "match.geojson")]


@pytest.mark.parametrize("target,key,value", [
    ("risk", "scene_id", "other"), ("model", "product_name", "other"),
    ("model", "acquisition_time", "2026-11-26T12:00:00+00:00"),
])
def test_provenance_failure_publishes_nothing(scene_files, target, key, value):
    data, run, _, model = scene_files
    path = run / "risk.geojson" if target == "risk" else model
    document = json.loads(path.read_text())
    document["features"][0]["properties"][key] = value
    write_json(path, document)
    with pytest.raises(ValueError, match="provenance"):
        shiptype.shiptype(SCENE, data)
    assert not any((run / name).exists() for name in shiptype.OUTPUTS)


def test_trial_tag_discovery_and_explicit_selection(scene_files):
    data, run, _, model = scene_files
    model.unlink()
    trial = run / "detections_xview3.full.geojson"
    write_json(trial, collection(SCENE_FIXTURE["models"]))
    path, models = shiptype.select_model(data, SCENE)
    assert path == trial and len(models) == 1
    other = run / "detections_xview3.r34.geojson"
    write_json(other, collection([]))
    assert shiptype.select_model(data, SCENE, other) == (other, [])


def test_tagged_data_uses_shared_ais(scene_files):
    data, run, archive, model = scene_files
    tagged = data / "detectors" / "xview3"
    write_json(model.parent / "match.geojson", json.loads((run / "risk.geojson").read_text()))
    summary = shiptype.shiptype(SCENE, tagged)
    assert str(archive) in summary["input_files"]
    assert summary["counts_by_source"]["ais"] == 1


def test_ambiguous_and_distant_models_are_not_associated():
    features = collection(SCENE_FIXTURE["ships"])["features"]
    models = collection(SCENE_FIXTURE["models"])["features"]
    assert set(shiptype.associate_models(features, models, 150)) == {1}
    duplicate = deepcopy(models[0])
    duplicate["id"] = "another-model-point"
    assert shiptype.associate_models(features, [*models, duplicate], 150) == {}
    nearby_ship = deepcopy(features[1])
    nearby_ship["id"] = "another-ship"
    assert shiptype.associate_models([*features, nearby_ship], models, 150) == {}
    models[0]["geometry"]["coordinates"] = [29, 43]
    assert shiptype.associate_models(features, models, 150) == {}


def test_partial_publication_rolls_back(scene_files, monkeypatch):
    data, run, _, _ = scene_files
    link = os.link

    def fail_summary(source, target):
        if target.name.endswith("summary.json"):
            raise OSError("synthetic publish failure")
        link(source, target)

    monkeypatch.setattr(os, "link", fail_summary)
    with pytest.raises(OSError, match="synthetic"):
        shiptype.shiptype(SCENE, data)
    assert not any((run / name).exists() for name in shiptype.OUTPUTS)


def test_hybrid_heads_and_native_precedence(scene_files):
    data, run, _, _ = scene_files
    document = json.loads((run / "risk.geojson").read_text())
    native = dict(MODEL, method="hybrid:r34", is_fishing=False, vessel_score=0.94)
    document["features"][1]["properties"].update(native)
    write_json(run / "risk.geojson", document)
    shiptype.shiptype(SCENE, data)
    props = json.loads((run / "shiptype.geojson").read_text())["features"][1]["properties"]
    assert props["type_source"] == "xview3"
    assert props["type_class"] == "unknown"  # External fishing does not override native nonfishing.
    assert props["type_confidence"] == 0.94
    assert props["type_label"] == "vessel; type unknown (radar model)"
    assert "type_model_id" not in props


def test_tagged_hybrid_file_is_discovered(scene_files):
    data, _, _, model = scene_files
    model.unlink()
    hybrid = data / "detectors" / "hybrid" / "runs" / SCENE / "detect.geojson"
    document = collection(SCENE_FIXTURE["models"])
    document["features"][0]["properties"]["method"] = "hybrid:r34"
    write_json(hybrid, document)
    assert shiptype.select_model(data, SCENE)[0] == hybrid
    assert shiptype.shiptype(SCENE, data)["counts_by_source"]["xview3"] == 1


def test_risk_wording_preserves_scores_and_inputs():
    from datetime import datetime, timezone
    from maris import risk

    feature = collection(SCENE_FIXTURE["ships"])["features"][2]
    feature["properties"].update(shiptype.classify(feature["properties"], shiptype.load_settings()))
    before = deepcopy(feature)
    result = risk.score_ships([feature], dict(cables=[], pipelines=[], zones=[]),
                             risk.load_config()["risk"], datetime(2026, 11, 27, 12, tzinfo=timezone.utc))[0]
    props = result["properties"]
    assert props["points"] == 4
    assert props["level"] == "medium"
    assert props["reasons"] == "Dark +3, Length 140 m +1 = 4, MEDIUM; large: cargo or tanker (size only)"
    assert sum(term["points"] for term in props["risk_terms"]) == 4
    assert feature == before


def test_cached_popup_and_step5_are_read_only(scene_files, monkeypatch):
    import app
    from maris import app_data
    import rasterio

    data, run, _, _ = scene_files
    shiptype.shiptype(SCENE, data)
    before = {p: p.read_bytes() for p in run.glob("*.geojson")}
    monkeypatch.setattr(shiptype, "classify", lambda *a, **k: pytest.fail("app must not classify"))
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: pytest.fail("app must not query AIS"))
    monkeypatch.setattr(rasterio, "open", lambda *a, **k: pytest.fail("app must not compute radar"))
    feature = json.loads((run / "risk.geojson").read_text())["features"][1]
    detail = app_data.ship_details(data, SCENE, feature)
    assert detail["type_source"] == "xview3"
    assert "probably fishing (radar model)" in app.detail_html(detail)
    fallback = app_data.demo_alert(data, SCENE)
    assert fallback["id"] == "ship-000003"
    assert "large: cargo or tanker (size only)" in fallback["text"]
    assert "shiptype.geojson" in fallback["text_source"]
    write_json(run / "alerts" / "alerts.json", {"scene_id": SCENE, "alerts": [
        {"id": "ship-000002", "reasons": "Review this candidate", "lon": 28.01, "lat": 43}]})
    (run / "alerts" / "alert_1.md").write_text("Draft for human review")
    alert = app_data.demo_alert(data, SCENE)
    assert alert["fallback"] is False
    assert alert["text"] == "Draft for human review; probably fishing (radar model)"
    assert alert["type_source"] == "xview3"
    assert alert["text_source"] == "alerts/alert_1.md + shiptype.geojson"
    assert (run / "alerts" / "alert_1.md").read_text() == "Draft for human review"
    assert before == {p: p.read_bytes() for p in before}


@pytest.mark.parametrize("draft_mode", ["fallback", "plain", "labelled"])
def test_classifier_label_in_cached_app_and_alerts(scene_files, classifier_evidence, monkeypatch, draft_mode):
    import app
    import rasterio
    from streamlit.testing.v1 import AppTest
    from maris import alerts, app_data, classify

    data, run, _, _ = scene_files
    shiptype.shiptype(SCENE, data)
    label = "probable type: cargo (experimental)"
    output = json.loads((run / "shiptype.geojson").read_text())
    record = alerts.build_records(output, SCENE)[0]
    assert record["id"] == "ship-000003"
    assert record["text"].count(label) == 1
    assert record["reasons"] == f"Dark +3, Length 140 m +1 = 4, MEDIUM; {label}"
    if draft_mode != "fallback":
        draft = "Draft for human review" if draft_mode == "plain" else record["text"]
        write_json(run / "alerts" / "alerts.json", {"scene_id": SCENE, "alerts": [record]})
        (run / "alerts" / "alert_1.md").write_text(draft)
    before = {p: p.read_bytes() for p in data.rglob("*") if p.is_file()}

    def no_computation(*args, **kwargs):
        pytest.fail("cached rendering must not classify or read radar")

    monkeypatch.setattr(shiptype, "classify", no_computation)
    monkeypatch.setattr(classify, "ship_evidence", no_computation)
    monkeypatch.setattr(rasterio, "open", no_computation)
    feature = json.loads((run / "risk.geojson").read_text())["features"][2]
    detail = app_data.ship_details(data, SCENE, feature)
    assert detail["type_source"] == "classify"
    assert detail["type_label"] == label
    assert detail["reasons"].count(label) == 1
    assert label in app.detail_html(detail)
    alert = app_data.demo_alert(data, SCENE)
    assert alert["fallback"] is (draft_mode == "fallback")
    assert alert["type_label"] == label
    assert alert["text"].count(label) == 1
    if draft_mode == "plain":
        assert alert["text"] == f"Draft for human review; {label}"
    elif draft_mode == "labelled":
        assert alert["text"] == draft

    monkeypatch.setenv("MARIS_DATA", str(data))
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo", "--scene", SCENE])
    ui = AppTest.from_file(str(app_data.ROOT / "app.py"))
    ui.session_state["demo_scene"] = SCENE
    ui.session_state["demo_step"] = 4
    ui.run(timeout=20)
    assert not ui.exception and not ui.error
    assert ui.subheader[0].value.startswith("5 / 5")
    rendered = "\n".join(element.value for element in ui.markdown)
    assert rendered.count(label) == 1
    assert "probably cargo (SAR classifier)" not in rendered
    assert before == {p: p.read_bytes() for p in data.rglob("*") if p.is_file()}


def test_app_without_type_cache_preserves_original_text(scene_files):
    from maris import app_data

    data, run, _, _ = scene_files
    feature = json.loads((run / "risk.geojson").read_text())["features"][0]
    detail = app_data.ship_details(data, SCENE, feature)
    assert "type_label" not in detail
    assert detail["reasons"] == feature["properties"]["reasons"]


def test_app_rejects_wrong_scene_or_stale_ship_identity(scene_files):
    from maris import app_data

    data, run, _, _ = scene_files
    shiptype.shiptype(SCENE, data)
    feature = json.loads((run / "risk.geojson").read_text())["features"][0]
    feature["geometry"]["coordinates"][0] += 0.1
    with pytest.raises(ValueError, match="identity disagrees"):
        app_data.ship_details(data, SCENE, feature)
    path = run / "shiptype.geojson"
    document = json.loads(path.read_text())
    document["scene_id"] = "other"
    write_json(path, document)
    with pytest.raises(ValueError, match="provenance"):
        app_data.ship_details(data, SCENE, feature)


def test_empty_scene_is_valid(scene_files):
    data, run, _, _ = scene_files
    write_json(run / "risk.geojson", collection([]))
    summary = shiptype.shiptype(SCENE, data)
    assert summary["count"] == 0
    assert summary["counts_by_source"] == summary["counts_by_type"] == {}
    assert json.loads((run / "shiptype.geojson").read_text())["features"] == []
