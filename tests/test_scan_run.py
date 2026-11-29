"""Disk boundary and real subprocess orchestration on tiny synthetic scenes."""
import json
from pathlib import Path
import shutil
import sys

import pytest

from maris import scan
from test_scan import FIXTURE, UNTIL, planning  # noqa: F401


@pytest.fixture
def runnable(planning, monkeypatch):
    data, config, geometry, products = planning
    config["scan"]["intermediate_max_bytes"] = 4  # Raw=3, sigma0=5 bytes in the hand fixture.
    candidates = scan.plan_candidates(products, data, config, geometry, UNTIL)[:2]
    plan = data / "dist/plan.json"
    scan.write_json(plan, dict(step="scan_plan", candidates=candidates, data_root=str(data)))
    config_path = data / "config.yaml"
    import yaml
    config_path.write_text(yaml.safe_dump(config))
    monkeypatch.setattr(scan.runner, "memory_wrapper", lambda s: ([shutil.which("prlimit"),
        "--as=536870912:536870912", "--"], "prlimit"))
    monkeypatch.setattr(scan.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(30_000_000_000, 0, 30_000_000_000))
    execute = scan.runner.execute
    fixture = Path(__file__).parent / "fixtures/scan/step.py"

    def child(command, *args):
        if command[0].endswith("a5000.sh"):
            command = [sys.executable, "-m", "maris.detect", "--scene", command[1], *command[2:]]
        return execute([sys.executable, str(fixture), *command[1:]], *args)

    monkeypatch.setattr(scan.runner, "execute", child)
    return data, config_path, plan, candidates


def test_disk_guard_exact_boundary(tmp_path, monkeypatch):
    case = FIXTURE["disk"]
    for free in (case["required"] - 1, case["required"], case["required"] + 1):
        monkeypatch.setattr(scan.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(free, 0, free))
        if free < case["required"]:
            with pytest.raises(RuntimeError, match="disk guard"):
                scan.disk_guard(tmp_path, case["scene_size"], case["reserve"])
        else:
            assert scan.disk_guard(tmp_path, case["scene_size"], case["reserve"])["required_bytes"] == case["required"]


def test_cli_order_cap_counts_and_pending_without_ssh(runnable):
    data, config, plan, candidates = runnable
    result = scan.run_plan(data, config, plan, limit=1)
    calls = [json.loads(line) for line in (data / "calls.jsonl").read_text().splitlines()]
    assert [c["step"] for c in calls] == FIXTURE["step_order"]
    assert "--delete-raw" not in calls[0]["args"]
    assert "--catalogue" in calls[0]["args"]
    assert "cfar" in calls[2]["args"] and "--prepare" in calls[-1]["args"]
    assert not any("ssh" in c["args"] for c in calls)
    run = data / "runs" / candidates[0]["scene_id"]
    summary = json.loads((run / "run.summary.json").read_text())
    assert summary["status"] == "ok" and summary["memory_cap"]["wrapper"] == "prlimit"
    assert summary["counts"] == dict(detections=3, ais_ships=2, matched=1, dark=1, no_ais_coverage=1, high_risk=1)
    assert summary["pending_a5000"]["rebuild_required"] is True
    assert "a5000_scan.sh" in summary["pending_a5000"]["command"]
    assert result["attempted"] == 1
    assert not (data / "runs" / candidates[1]["scene_id"]).exists()
    assert not (run / "sigma0.tif").exists()
    assert not (data / "raw/grd" / (candidates[0]["scene_id"] + ".SAFE")).exists()
    assert "ship-1: Dark +3, near pipeline +3 = 6, HIGH" in (plan.parent / "results.md").read_text()


def test_failed_scene_keeps_error_and_continues(runnable, monkeypatch):
    data, config, plan, candidates = runnable
    monkeypatch.setenv("SCAN_FAIL_SUFFIX", candidates[0]["scene_id"][-4:])
    result = scan.run_plan(data, config, plan)
    assert [r["status"] for r in result["records"]] == ["failed", "ok"]
    summary = json.loads((data / "runs" / candidates[0]["scene_id"] / "run.summary.json").read_text())
    assert summary["error"] == "fixture detection failed" and summary["failed_step"] == "detect"
    assert not (data / "runs" / candidates[0]["scene_id"] / "sigma0.tif").exists()
    assert not (data / "raw/grd" / (candidates[0]["scene_id"] + ".SAFE")).exists()
    assert not (data / ".scan.lock").exists()


def test_disk_refusal_starts_no_children_and_preserves_existing(runnable, monkeypatch):
    data, config, plan, candidates = runnable
    existing = data / "runs" / candidates[0]["scene_id"]
    existing.mkdir(parents=True)
    (existing / "risk.geojson").write_text("retained")
    monkeypatch.setattr(scan.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(1, 0, 1))
    result = scan.run_plan(data, config, plan)
    assert [r["status"] for r in result["records"]] == ["skipped", "disk_refused"]
    assert (existing / "risk.geojson").read_text() == "retained"
    assert not (data / "calls.jsonl").exists()


def test_deferred_gpu_rebuild_uses_isolated_runs_after_cleanup(runnable):
    data, config, plan, candidates = runnable
    scan.run_plan(data, config, plan, limit=1)
    scene = candidates[0]["scene_id"]
    source = data / "runs" / scene
    before = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    result = scan.a5000_rebuild(data, config, plan, scene)
    assert result["outcomes"] == [dict(method="hybrid", status="ok"), dict(method="xview3", status="ok")]
    assert before == {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    for method in ("hybrid", "xview3"):
        tagged = data / "detectors" / method
        run = tagged / "runs" / scene
        summary = json.loads((run / "run.summary.json").read_text())
        assert summary["thresholds"]["method"] == method and summary["status"] == "ok"
        calls = [json.loads(line) for line in (tagged / "calls.jsonl").read_text().splitlines()]
        assert [c["step"] for c in calls][:4] == ["grd", "preprocess", "ais_lookup", "detect"]
        assert "--method" in calls[3]["args"] and method in calls[3]["args"]
        assert not (run / "sigma0.tif").exists()
        assert not (tagged / "raw/grd" / (scene + ".SAFE")).exists()
        assert (run / "risk.geojson").exists()
    assert not (data / "runs" / candidates[1]["scene_id"]).exists()


def test_plan_cannot_target_another_data_root(runnable):
    data, config, plan, _ = runnable
    content = json.loads(plan.read_text())
    content["data_root"] = str(data / "elsewhere")
    scan.write_json(plan, content)
    with pytest.raises(ValueError, match="data root"):
        scan.run_plan(data, config, plan)
    assert not (data / "calls.jsonl").exists()


def test_resuming_preserves_previous_scene_report_and_journal(runnable):
    data, config, plan, candidates = runnable
    scan.run_plan(data, config, plan, limit=1)
    events = json.loads((plan.parent / "scan.log.json").read_text())["events"]
    result = scan.run_plan(data, config, plan, limit=1)
    assert [r["status"] for r in result["records"]] == ["ok", "ok"]
    assert result["attempted"] == 1
    report = (plan.parent / "results.md").read_text()
    assert all(c["scene_id"] in report for c in candidates)
    assert report.count("| ok | 3 | 1 | 1 | 1 | 1 | 1 | 1 |") == 2
    assert json.loads((plan.parent / "scan.log.json").read_text())["events"][:len(events)] == events


def test_cleanup_failure_stops_current_and_resumed_batch(runnable, monkeypatch):
    data, config, plan, candidates = runnable

    def cannot_clean(*args):
        raise RuntimeError("fixture cleanup refused")

    monkeypatch.setattr(scan, "cleanup_scene", cannot_clean)
    first = scan.run_plan(data, config, plan)
    assert first["attempted"] == 1 and first["records"][0]["status"] == "cleanup_failed"
    assert first["records"][0]["error"] == "fixture cleanup refused"
    calls = (data / "calls.jsonl").read_bytes()
    resumed = scan.run_plan(data, config, plan)
    assert resumed["attempted"] == 0
    assert resumed["records"][0]["status"] == "cleanup_failed"
    assert (data / "calls.jsonl").read_bytes() == calls
    assert not (data / "runs" / candidates[1]["scene_id"]).exists()
