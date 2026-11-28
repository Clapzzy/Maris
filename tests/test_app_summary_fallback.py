"""The aggregate fallback accepts only the selected scene's two canonical summaries."""

import json
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from maris import app_data
from test_app_data import FIXTURE, SCENE, write_json


@pytest.fixture
def failed_run(tmp_path):
    folder = tmp_path / "runs" / SCENE
    fixture = json.loads((Path(__file__).parent / "fixtures/app/no_reception.json").read_text())
    for step in ("match", "alerts"):
        document = dict(fixture[f"{step}_summary"], scene_id=SCENE, step=step,
                        acquisition_time="2026-11-27T12:00:01Z")
        write_json(folder / f"{step}.summary.json", document)
    # This diagnostic breaks full provenance validation. It must stay broken.
    write_json(folder / "diagnostic.summary.json", {"scene_id": FIXTURE["fallback_scene"]})
    return tmp_path, folder


@pytest.mark.parametrize("guided", [True, False])
def test_load_error_preserves_validated_aggregates_without_rendering_map(failed_run, monkeypatch, guided):
    root, _ = failed_run
    monkeypatch.setenv("MARIS_DATA", str(root))
    monkeypatch.setattr(sys, "argv", ["app.py"] + (["--demo", "--scene", SCENE] if guided else []))
    app = AppTest.from_file(str(app_data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception and len(app.error) == 1
    assert "diagnostic.summary.json: scene provenance disagrees" in app.error[0].value
    assert app.subheader[0].value == "Cached summary only"
    assert {metric.label: metric.value for metric in app.metric} == {
        "AIS reports received": "0", "Unverified (no AIS coverage)": "1", "Dark": "0", "Drafted alerts": "0"}
    assert not app.get("component_instance") and not app.button and not app.markdown


@pytest.mark.parametrize("change", [
    {"scene_id": FIXTURE["fallback_scene"]},
    {"product_name": FIXTURE["fallback_scene"]},
    {"acquisition_time": "2026-11-27T13:00:00Z"},
    {"acquisition_time": None},
    {"step": "detect"},
])
def test_refused_match_summary_keeps_valid_alert_count(failed_run, change):
    root, folder = failed_run
    path = folder / "match.summary.json"
    write_json(path, dict(json.loads(path.read_text()), **change))
    assert app_data.replay_summary_counts(root, SCENE) == {
        "AIS reports received": None, "Unverified (no AIS coverage)": None, "Dark": None, "Drafted alerts": 0}


def test_missing_or_invalid_summary_displays_unavailable(failed_run, monkeypatch):
    root, folder = failed_run
    monkeypatch.setenv("MARIS_DATA", str(root))
    monkeypatch.setattr(sys, "argv", ["app.py"])
    match = folder / "match.summary.json"
    write_json(match, {"step": "match", "counts_by_category": {"dark": 431}})
    app = AppTest.from_file(str(app_data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception
    assert {metric.label: metric.value for metric in app.metric} == {
        "AIS reports received": "Unavailable", "Unverified (no AIS coverage)": "Unavailable",
        "Dark": "Unavailable", "Drafted alerts": "0"}
    (folder / "alerts.summary.json").unlink()
    app.run()
    assert not app.exception and app.error and not app.metric
    assert any("aggregate counts are unavailable" in item.value for item in app.info)


def test_aggregate_fallback_rejects_aliases_oversize_and_invalid_counts(failed_run):
    root, folder = failed_run
    match = folder / "match.summary.json"
    alerts = folder / "alerts.summary.json"
    renamed = match.rename(folder / "archived.summary.json")
    alerts.unlink()
    assert all(value is None for value in app_data.replay_summary_counts(root, SCENE).values())
    match.symlink_to(renamed)
    assert app_data.replay_summary_counts(root, SCENE)["Dark"] is None
    match.unlink()
    match.write_bytes(renamed.read_bytes() + b" " * (1024 * 1024))
    assert app_data.replay_summary_counts(root, SCENE)["Dark"] is None
    document = json.loads(renamed.read_text())
    document["coverage"]["archive_present"] = False
    document["counts_by_category"].update(dark=True, no_ais_coverage=-1)
    write_json(match, document)
    assert all(value is None for value in app_data.replay_summary_counts(root, SCENE).values())
