import json
from pathlib import Path
import shutil
import sys

import pytest

from maris import app_data as data
from test_app_demo import demo_run
from test_app_data import SCENE, write_json


COUNTS = json.loads((Path(__file__).parent / "fixtures/sunday/detectors.json").read_text())


def tagged_runs(root, source):
    for method, counts in COUNTS.items():
        candidate = root / "detectors" / method
        folder = candidate / "runs" / SCENE
        shutil.copytree(source, folder)
        (candidate / "scenes.json").symlink_to(root / "scenes.json")
        write_json(folder / "run.summary.json", dict(scene_id=SCENE, product_name=SCENE,
            acquisition_time=data.scene_time(SCENE).isoformat(), status="ok", detector=method,
            tag=method, thresholds={"method": method}))
        detected = data.read_json(folder / "detect.summary.json")
        detected.update(method=method + ":fixture", count=counts["detections"])
        write_json(folder / "detect.summary.json", detected)
        matched = data.read_json(folder / "match.summary.json")
        matched["counts_by_category"] = {"dark": counts["dark"]}
        write_json(folder / "match.summary.json", matched)


def test_detector_roots_default_and_completed_variants(demo_run):
    root, source = demo_run
    assert data.detector_roots(root, SCENE) == {"cfar": root}
    tagged_runs(root, source)
    roots = data.detector_roots(root, SCENE)
    assert list(roots) == ["cfar", "xview3", "hybrid"]
    assert roots["cfar"] == root
    assert data.load_demo_view(roots["cfar"], SCENE)["steps"][1]["metrics"][0]["value"] == 31
    for method, counts in COUNTS.items():
        view = data.load_demo_view(roots[method], SCENE)
        assert view["steps"][1]["metrics"][0]["value"] == counts["detections"]
        assert data.load_view(roots[method], SCENE)["category_counts"] == {"dark": counts["dark"]}


@pytest.mark.parametrize("damage", ["running", "failed", "wrong_scene", "wrong_product", "wrong_time",
                                    "wrong_detector", "wrong_method", "missing_risk", "missing_app", "invalid_json"])
def test_incomplete_or_mislabelled_results_are_unavailable(demo_run, damage):
    root, source = demo_run
    tagged_runs(root, source)
    folder = root / "detectors/xview3/runs" / SCENE
    path = folder / "run.summary.json"
    document = data.read_json(path)
    if damage in ("running", "failed"):
        document["status"] = damage
    elif damage == "wrong_scene":
        document["scene_id"] = SCENE.replace("20261127", "20261126")
    elif damage == "wrong_product":
        document["product_name"] = SCENE.replace("20261127", "20261126")
    elif damage == "wrong_time":
        document["acquisition_time"] = "2026-11-26T00:00:00Z"
    elif damage == "wrong_detector":
        document["detector"] = "hybrid"
    elif damage == "wrong_method":
        detected = data.read_json(folder / "detect.summary.json")
        detected["method"] = "hybrid:fixture"
        write_json(folder / "detect.summary.json", detected)
    elif damage == "missing_risk":
        (folder / "risk.geojson").unlink()
    elif damage == "missing_app":
        (folder / "app.png").unlink()
    write_json(path, document)
    if damage == "invalid_json":
        path.write_text("{")
    assert list(data.detector_roots(root, SCENE)) == ["cfar", "hybrid"]


@pytest.mark.parametrize("demo", [False, True])
def test_both_modes_select_and_name_cached_detector_with_cfar_default(demo_run, monkeypatch, demo):
    from streamlit.testing.v1 import AppTest

    root, source = demo_run
    tagged_runs(root, source)
    before = {str(path): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    monkeypatch.setenv("MARIS_DATA", str(root))
    monkeypatch.setattr(sys, "argv", ["app.py"] + (["--demo", "--scene", SCENE] if demo else []))

    def forbidden(*args, **kwargs):
        pytest.fail("Detector switching must only read precomputed files")

    for name in ("prepare_overlay", "prepare_demo_basemap", "prepare_demo_chip"):
        monkeypatch.setattr(data, name, forbidden)
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception and not app.error
    assert app.selectbox[1].label == "Detector"
    assert app.selectbox[1].options == ["CFAR", "xView3", "Hybrid"]
    assert app.selectbox[1].value == "cfar"
    assert any("Detector: CFAR" in row.value for row in app.text)
    if demo:
        app.session_state.demo_step = 1
        app.run(timeout=20)
    for method, counts in COUNTS.items():
        app.selectbox[1].select(method).run(timeout=20)
        assert not app.exception and not app.error
        assert any(f"Detector: {data.DETECTOR_LABELS[method]}" in row.value for row in app.text)
        label = "Radar detections" if demo else "dark"
        expected = counts["detections"] if demo else counts["dark"]
        assert [metric.value for metric in app.metric if metric.label == label] == [str(expected)]
    app.selectbox[1].select("cfar").run(timeout=20)
    assert not app.exception and any("Detector: CFAR" in row.value for row in app.text)
    assert {str(path): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before
