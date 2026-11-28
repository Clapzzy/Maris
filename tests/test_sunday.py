import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from maris import run
from test_run import fake, calls


FIXTURE = json.loads((Path(__file__).parent / "fixtures/sunday/run.json").read_text())
SCENE = FIXTURE["scene_id"]


def source_run(data, document=None):
    folder = data / "runs" / SCENE
    folder.mkdir(parents=True)
    (folder / "run.summary.json").write_text(json.dumps(FIXTURE if document is None else document))
    for name in ("sigma0.tif", "mask.tif", "ais_at_scene.parquet", "detect.geojson"):
        (folder / name).write_bytes(b"CFAR original")
    return folder


@pytest.mark.parametrize("method", ["hybrid", "xview3"])
def test_isolated_inputs_and_post_step_order(fake, method):
    source = source_run(fake)
    before = {path.name: path.read_bytes() for path in source.iterdir()}
    tagged = run.prepare_detector_run(SCENE, fake, method)
    target = tagged / "runs" / SCENE
    assert not (target / "detect.geojson").exists()
    assert (target / "sigma0.tif").resolve() == source / "sigma0.tif"
    (target / "detect.summary.json").write_text(json.dumps(dict(
        scene_id=SCENE, method=method + ":fixture", count=3)))
    assert run.detector_post_steps(SCENE, fake, method) == 0
    assert [call["step"] for call in calls(tagged)] == ["match", "aisgaps", "risk", "alerts", "app"]
    assert all(call["data"] == str(tagged) for call in calls(tagged))
    result = json.loads((target / "run.summary.json").read_text())
    assert result["status"] == "ok" and result["detector"] == method
    assert result["scene_id"] == SCENE
    assert result["counts"] == {"detections": 3, "matched": 2, "dark": 1, "high_risk": 1}
    assert {path.name: path.read_bytes() for path in source.iterdir()} == before
    with pytest.raises(FileExistsError):
        run.prepare_detector_run(SCENE, fake, method)
    with pytest.raises(FileExistsError):
        run.detector_post_steps(SCENE, fake, method)


def test_post_step_failure_stops_without_changing_cfar(fake, monkeypatch):
    source_run(fake)
    tagged = run.prepare_detector_run(SCENE, fake, "hybrid")
    target = tagged / "runs" / SCENE
    (target / "detect.summary.json").write_text(json.dumps(dict(
        scene_id=SCENE, method="hybrid:fixture", count=3)))
    monkeypatch.setenv("FAKE_FAIL", "risk")
    assert run.detector_post_steps(SCENE, fake, "hybrid") == 1
    assert [call["step"] for call in calls(tagged)] == ["match", "aisgaps", "risk"]
    result = json.loads((target / "run.summary.json").read_text())
    assert result["failed_step"] == "risk" and result["status"] == "failed"
    assert not (target / ".run.lock").exists()
    assert json.loads((fake / "runs" / SCENE / "run.summary.json").read_text()) == FIXTURE


@pytest.mark.parametrize("change", [dict(status="running"), dict(status="failed"),
                                   dict(thresholds={"method": "hybrid"}), dict(scene_id="wrong")])
def test_source_must_be_successful_cfar(tmp_path, change):
    source_run(tmp_path, dict(FIXTURE, **change))
    with pytest.raises(ValueError):
        run.prepare_detector_run(SCENE, tmp_path, "hybrid")
    assert not (tmp_path / "detectors").exists()


def test_post_steps_reject_wrong_detector_before_execution(fake):
    source_run(fake)
    tagged = run.prepare_detector_run(SCENE, fake, "hybrid")
    (tagged / "runs" / SCENE / "detect.summary.json").write_text(json.dumps(dict(
        scene_id=SCENE, method="xview3:fixture", count=3)))
    with pytest.raises(ValueError, match="method"):
        run.detector_post_steps(SCENE, fake, "hybrid")
    assert not (tagged / "calls.jsonl").exists()


SCRIPT = run.ROOT / "scripts/sunday.sh"


def sunday_remote(tmp_path, monkeypatch):
    from datetime import datetime
    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq
    import rasterio
    from maris.ais_lookup import OUTPUT_SCHEMA
    from maris.preprocess import scene_metadata
    from test_xview3_a5000 import fake_remote

    scene, folder, config, home, log, env, _ = fake_remote(tmp_path, monkeypatch)
    metadata = scene_metadata(scene)
    (folder / "run.summary.json").write_text(json.dumps(dict(FIXTURE, **metadata, product_name=scene)))
    (folder / "detect.geojson").write_text("original CFAR detections")
    with rasterio.open(folder / "mask.tif") as mask:
        profile = dict(mask.profile, count=3, dtype="uint8", nodata=None)
    with rasterio.open(folder / "prep.tif", "w", **profile) as target:
        target.write(np.full((3, profile["height"], profile["width"]), 120, dtype="uint8"))
        target.update_tags(**metadata)
    instant = datetime.fromisoformat(metadata["acquisition_time"])
    # Exactly the fake remote radar position: the hand-expected match distance is zero.
    table = pa.Table.from_pylist([dict(mmsi=271000001, lon=28.00205, lat=43.99875,
        length=55, scene_id=scene, acquisition_time_utc=instant, method="fixture",
        seconds_to_nearest_report=0, report_count=1, sog=0, cog=0, name="fixture", ship_type=80)],
        schema=OUTPUT_SCHEMA).replace_schema_metadata({
            b"scene_id": scene.encode(), b"acquisition_time_utc": instant.isoformat().encode()})
    pq.write_table(table, folder / "ais_at_scene.parquet")
    context = tmp_path / "context"
    context.mkdir()
    for name in ("cables", "pipelines", "zones"):
        (context / f"{name}.geojson").write_text(json.dumps(dict(type="FeatureCollection", features=[])))
    env.update(PYTHON=sys.executable, MARIS_DATA=str(tmp_path))
    command = [str(SCRIPT), "--data", str(tmp_path), "--config", str(config),
               "--poll-seconds", "0.02", "--wait-timeout", "10"]
    return scene, folder, config, home, log, env, command


@pytest.mark.parametrize("mode", ["scene", "since"])
def test_sunday_waits_then_both_detectors_flow_through_real_post_steps(tmp_path, monkeypatch, mode):
    from test_xview3_a5000 import records
    scene, folder, config, home, log, env, command = sunday_remote(tmp_path, monkeypatch)
    document = json.loads((folder / "run.summary.json").read_text())
    document["status"] = "running"
    run.publish_summary(folder, document)
    arguments = ["--scene", scene] if mode == "scene" else ["--since", "2026-11-28T00:00:00Z"]
    with subprocess.Popen(command + arguments, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as process:
        first_line = process.stdout.readline()
        assert "waiting for sunday-batch" in first_line, process.stderr.read()
        assert not log.exists() and not (tmp_path / "detectors").exists()
        document["status"] = "ok"
        run.publish_summary(folder, document)
        before = {path.name: path.read_bytes() for path in folder.iterdir()}
        stdout, stderr = process.communicate(timeout=60)
        assert process.returncode == 0, stdout + stderr
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    computes = [call[-1] for call in records(log) if "-m maris.detect" in call[-1]]
    assert len(computes) == 2
    assert "--method hybrid --ensemble full" in computes[0]
    assert "--method xview3 --ensemble full" in computes[1]
    for method in ("hybrid", "xview3"):
        tagged = run.detector_data_root(tmp_path, method) / "runs" / scene
        summary = json.loads((tagged / "run.summary.json").read_text())
        assert summary["status"] == "ok" and summary["detector"] == method
        assert [record["step"] for record in summary["steps"]] == ["match", "aisgaps", "risk", "alerts", "app"]
        assert summary["counts"]["detections"] == 1
        assert summary["counts"]["matched"] == 1 and summary["counts"]["dark"] == 0
        for name in ("match.geojson", "risk.geojson", "alerts/alerts.json", "app.png", "demo-radar-focus.png"):
            assert (tagged / name).is_file()
    assert not list((home / "maris").glob(".a5000*"))


@pytest.mark.parametrize("status", ["failed", "running"])
def test_sunday_never_connects_before_success(tmp_path, status):
    folder = source_run(tmp_path, dict(FIXTURE, status=status))
    result = subprocess.run([str(SCRIPT), "--scene", SCENE, "--data", str(tmp_path),
                             "--wait-timeout", "0.04", "--poll-seconds", "0.01"],
                            env=dict(os.environ, PYTHON=sys.executable), capture_output=True, text=True)
    assert result.returncode != 0
    assert ("CFAR failed" if status == "failed" else "timed out") in result.stderr
    assert not (tmp_path / "detectors").exists()
    assert json.loads((folder / "run.summary.json").read_text())["status"] == status


def test_sunday_remote_failure_keeps_cfar_and_never_publishes_success(tmp_path, monkeypatch):
    scene, folder, config, home, log, env, command = sunday_remote(tmp_path, monkeypatch)
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    result = subprocess.run(command + ["--scene", scene], env=dict(env, FAKE_REMOTE_FAIL="detect"),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    assert not (run.detector_data_root(tmp_path, "hybrid") / "runs" / scene / "run.summary.json").exists()
    assert not run.detector_data_root(tmp_path, "xview3").exists()
    assert not list((home / "maris").glob(".a5000*"))
