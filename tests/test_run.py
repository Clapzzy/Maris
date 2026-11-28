import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from maris import run


FIXTURES = Path(__file__).parent / "fixtures" / "run"
SCENE = "S1D_IW_GRDH_1SDV_20261129T041200_20261129T041225_005626_00ACA7_0FF7"
NAMES = ["grd", "preprocess", "detect", "ais_lookup", "match", "aisgaps", "risk", "alerts", "app"]


@pytest.fixture
def fake(monkeypatch, tmp_path):
    def command(step, scene, config_path, method):
        return [sys.executable, str(FIXTURES / "fake_step.py"), step.name, scene,
                "--method", method]
    monkeypatch.setattr(run, "step_command", command)
    def wrapper(settings):
        size = run.memory_bytes(settings["memory_max"])
        return [shutil.which("prlimit"), f"--as={size}:{size}", "--"], "prlimit"
    monkeypatch.setattr(run, "memory_wrapper", wrapper)
    return tmp_path


def calls(data):
    return [json.loads(line) for line in (data / "calls.jsonl").read_text().splitlines()]


def summary(data):
    return json.loads((data / "runs" / SCENE / "run.summary.json").read_text())


def test_commands():
    commands = [run.step_command(step, SCENE, Path("config.yaml"), "other") for step in run.STEPS]
    assert [command[2] for command in commands] == [
        "maris.grd", "maris.preprocess", "maris.detect", "maris.ais_lookup",
        "maris.match", "maris.aisgaps", "maris.risk", "maris.alerts", "maris.app_data"]
    assert commands[0][-1] == "--delete-raw"
    assert commands[2][-2:] == ["--method", "other"]
    assert commands[-2][-2:] == ["--min-level", "MEDIUM"]
    assert commands[-1][-1] == "--prepare"
    assert all(command[3:5] == ["--scene", SCENE] for command in commands)


def test_order_counts_and_environment(fake):
    assert run.run_scene(SCENE, fake, method="other") == 0
    assert [call["step"] for call in calls(fake)] == NAMES
    assert all(call["data"] == str(fake) and call["args"] == ["--method", "other"]
               for call in calls(fake))
    result = summary(fake)
    assert result["status"] == "ok"
    assert [record["status"] for record in result["steps"]] == ["ok"] * len(NAMES)
    assert result["counts"] == {"detections": 3, "matched": 2, "dark": 1, "high_risk": 1}
    assert result["product_name"] == SCENE


def test_resume(fake, capsys):
    assert run.run_scene(SCENE, fake) == 0
    original = (fake / "runs" / SCENE / "run.summary.json").read_bytes()
    assert run.run_scene(SCENE, fake) == 0
    assert len(calls(fake)) == len(NAMES)
    assert all(record["status"] == "skipped" for record in summary(fake)["steps"])
    assert "skip grd" in capsys.readouterr().out
    assert next((fake / "runs" / SCENE).glob("run.summary.json.prev.*")).read_bytes() == original


def test_force_preserves_downstream_files_directories_and_symlinks(fake):
    assert run.run_scene(SCENE, fake) == 0
    directory = fake / "runs" / SCENE
    old_summary = (directory / "detect.summary.json").read_bytes()
    (directory / "detect.geojson").write_text("old detections")
    (directory / "chips").mkdir()
    (directory / "chips" / "ship.txt").write_text("old chip")
    (directory / "app.png").symlink_to("missing.png")
    assert run.run_scene(SCENE, fake, force="detect") == 0
    assert [call["step"] for call in calls(fake)][len(NAMES):] == NAMES[2:]
    assert next(directory.glob("detect.summary.json.prev.*")).read_bytes() == old_summary
    assert next(directory.glob("detect.geojson.prev.*")).read_text() == "old detections"
    assert (next(directory.glob("chips.prev.*")) / "ship.txt").read_text() == "old chip"
    assert next(directory.glob("app.png.prev.*")).is_symlink()
    assert not list(directory.glob("grd.summary.json.prev.*"))


@pytest.mark.parametrize("force", ["match", "risk", "app", "app_data"])
def test_force_regenerates_demo_caches_and_preserves_previous_backups(fake, monkeypatch, force):
    monkeypatch.setenv("FAKE_DEMO_CACHE", "1")
    assert run.run_scene(SCENE, fake) == 0
    directory = fake / "runs" / SCENE
    names = json.loads((FIXTURES / "demo_cache.json").read_text())
    original = {name: (directory / name).read_bytes() for name in names}
    for name, content in original.items():
        (directory / f"{name}.prev.earlier").write_bytes(content)
    (directory / "demo-notes.txt").write_text("human notes")

    assert run.run_scene(SCENE, fake, force=force) == 0
    first = "app" if force == "app_data" else force
    assert [call["step"] for call in calls(fake)][len(NAMES):] == NAMES[NAMES.index(first):]
    assert summary(fake)["steps"][-1]["status"] == "ok"
    stamp = next(directory.glob("app.summary.json.prev.*")).name.split(".prev.")[1]
    for name, content in original.items():
        assert (directory / f"{name}.prev.{stamp}").read_bytes() == content
        assert (directory / f"{name}.prev.earlier").read_bytes() == content
        assert (directory / name).is_file()
        assert len(list(directory.glob(f"{name}.prev.*"))) == 2
    radar = json.loads((directory / "demo-radar-focus.summary.json").read_text())
    assert radar["signature"]["match_mtime_ns"] == (directory / "match.geojson").stat().st_mtime_ns
    assert (directory / "demo-notes.txt").read_text() == "human notes"
    if first != "match":
        assert not list(directory.glob("match.geojson.prev.*"))


def test_resume_keeps_demo_caches(fake, monkeypatch):
    monkeypatch.setenv("FAKE_DEMO_CACHE", "1")
    assert run.run_scene(SCENE, fake) == 0
    directory = fake / "runs" / SCENE
    names = json.loads((FIXTURES / "demo_cache.json").read_text())
    original = {name: ((directory / name).read_bytes(), (directory / name).stat().st_mtime_ns)
                for name in names}
    assert run.run_scene(SCENE, fake) == 0
    assert len(calls(fake)) == len(NAMES)
    for name, before in original.items():
        assert ((directory / name).read_bytes(), (directory / name).stat().st_mtime_ns) == before
        assert not list(directory.glob(f"{name}.prev.*"))


def test_failure_stops_and_records(fake, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL", "detect")
    assert run.run_scene(SCENE, fake) == 1
    assert [call["step"] for call in calls(fake)] == NAMES[:3]
    result = summary(fake)
    assert result["status"] == "failed" and result["failed_step"] == "detect"
    assert result["steps"][-1]["returncode"] == 7
    assert result["steps"][-1]["error"] == "fixture step failed"


@pytest.mark.parametrize("document", [
    {}, {"scene_id": SCENE.replace("0FF7", "0FF8")},
    {"scene_id": SCENE, "product_name": SCENE.replace("0FF7", "0FF8")},
    {"scene_id": SCENE, "acquisition_time": "2026-11-28T00:00:00Z"},
])
def test_rejects_conflicting_summary(fake, document):
    directory = fake / "runs" / SCENE
    directory.mkdir(parents=True)
    (directory / "grd.summary.json").write_text(json.dumps(document))
    assert run.run_scene(SCENE, fake) == 1
    assert summary(fake)["failed_step"] == "grd"
    assert not (fake / "calls.jsonl").exists()


def test_cli_environment(fake, monkeypatch):
    monkeypatch.setenv("MARIS_DATA", str(fake))
    assert run.main(["--scene", SCENE]) == 0
    assert summary(fake)["status"] == "ok"


@pytest.mark.parametrize("available,probe_code,expected", [
    ({"systemd-run", "prlimit"}, 0, "systemd"),
    ({"systemd-run", "prlimit"}, 1, "prlimit"),
    ({"prlimit"}, None, "prlimit"),
])
def test_cap_wrapper(monkeypatch, available, probe_code, expected):
    monkeypatch.setattr(run.shutil, "which", lambda name: f"/usr/bin/{name}" if name in available else None)
    probes = []
    def probe(command, **kwargs):
        probes.append(command)
        assert kwargs["timeout"] == 5
        return SimpleNamespace(returncode=probe_code)
    monkeypatch.setattr(run.subprocess, "run", probe)
    command, cap = run.memory_wrapper(run.load_settings(run.ROOT / "config.yaml"))
    assert cap == expected
    if expected == "systemd":
        assert command == ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "-p",
                           "MemoryMax=9G", "-p", "MemorySwapMax=2G", "--"]
        assert probes == [command + ["/bin/true"]]
    else:
        assert command == ["/usr/bin/prlimit", "--as=9663676416:9663676416", "--"]


def test_unavailable_cap_fails_closed(monkeypatch):
    monkeypatch.setattr(run.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="no hard memory cap"):
        run.memory_wrapper(run.load_settings(run.ROOT / "config.yaml"))


def test_unreachable_systemd_falls_back(monkeypatch):
    monkeypatch.setattr(run.shutil, "which", lambda name: f"/usr/bin/{name}")
    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 5)
    monkeypatch.setattr(run.subprocess, "run", timeout)
    assert run.memory_wrapper(run.load_settings(run.ROOT / "config.yaml"))[1] == "prlimit"


def test_real_cap_memory_error_and_rss(fake, monkeypatch, capsys):
    config = yaml.safe_load((run.ROOT / "config.yaml").read_text())
    config["run"]["memory_max"] = "64M"
    path = fake / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    monkeypatch.setenv("FAKE_ALLOCATE", "detect")
    assert run.run_scene(SCENE, fake, config_path=path) == 1
    record = summary(fake)["steps"][-1]
    assert record["step"] == "detect"
    assert "MemoryError" in record["error"]
    assert "hard cap 64M" in record["memory_failure"]
    assert "hard cap 64M" in capsys.readouterr().err
    assert [call["step"] for call in calls(fake)] == NAMES[:3]
    if shutil.which("time"):
        assert record["peak_rss_mib"] > 0
    assert summary(fake)["memory_cap"]["memory_max_bytes"] == 67108864
    assert summary(fake)["memory_cap"]["swap_max_bytes"] is None


@pytest.mark.parametrize("value", ["0", "-1G", "9.5G", "unlimited"])
def test_invalid_memory(value):
    with pytest.raises(ValueError, match="memory limits"):
        run.memory_bytes(value)


@pytest.fixture
def selection(fake, monkeypatch):
    archive = fake / "ais" / "ais.sqlite"
    archive.parent.mkdir()
    with sqlite3.connect(archive) as db:
        db.executescript((FIXTURES / "ais.sql").read_text())
    monkeypatch.setenv("MARIS_DATA", str(fake))
    monkeypatch.setattr(run, "now_utc", lambda: run.scenes.utc("2026-11-29T07:00:00Z"))
    catalogue = json.loads((FIXTURES / "scenes.json").read_text())
    return fake, catalogue, run.load_settings(run.ROOT / "config.yaml")


def choose(selection, **kwargs):
    data, catalogue, settings = selection
    return run.choose_scene(catalogue, data, settings,
                            kwargs.get("since", run.scenes.utc("2026-11-29T00:00:00Z")),
                            kwargs.get("until", run.scenes.utc("2026-11-29T07:00:00Z")),
                            kwargs.get("min_sea", 0.2))


def test_scene_selection_coverage_and_ais_window(selection):
    choice = choose(selection)
    assert choice["product_name"] == SCENE
    assert choice["sea_fraction"] == pytest.approx(0.5)
    assert choice["ais_ships"] == 3
    assert choice["ais_time_reference"] == "scene midpoint"
    assert choice["ais_archive"]["min_time"] == "2026-11-29T03:50:00Z"
    assert choose(selection, min_sea=0.5)["product_name"] == SCENE
    assert choose(selection, min_sea=0.6)["acquisition_time"] == "2026-11-29T04:00:00Z"
    assert choose(selection, since=run.scenes.utc("2026-11-29T04:13:00Z")) is None
    assert choose(selection, until=run.scenes.utc("2026-11-29T04:12:00Z"))["acquisition_time"] == "2026-11-29T04:00:00Z"


def test_missing_ais_never_selects(tmp_path):
    catalogue = json.loads((FIXTURES / "scenes.json").read_text())
    settings = run.load_settings(run.ROOT / "config.yaml")
    assert choose((tmp_path, catalogue, settings)) is None
    assert not (tmp_path / "ais").exists()


def test_ais_archive_time_boundaries(selection):
    data, catalogue, settings = selection
    with sqlite3.connect(data / "ais" / "ais.sqlite") as db:
        db.execute("DELETE FROM positions WHERE mmsi = 100")
        db.executemany("INSERT INTO positions VALUES (?, ?, ?, ?)", [
            (100, "2026-11-29T04:12:00.000000+00:00", 0, 0),
            (100, "2026-11-29T04:12:25.000000+00:00", 0, 0)])
        db.execute("DELETE FROM positions WHERE mmsi != 100")
    assert choose(selection)["product_name"] == SCENE
    with sqlite3.connect(data / "ais" / "ais.sqlite") as db:
        db.execute("DELETE FROM positions WHERE timestamp_utc LIKE '%25.%'")
    assert choose(selection) is None


def test_polygon_holes_and_multipolygon_area():
    # Exclude the hole; two disjoint full-latitude quarters sum to half.
    outer = [[28,41.5],[31.5,41.5],[31.5,45.3],[28,45.3],[28,41.5]]
    # A hole is bounded away from the edges; use an equatorial square for symmetry.
    footprint = {"type": "Polygon", "coordinates": [
        [[-2,-2],[2,-2],[2,2],[-2,2],[-2,-2]],
        [[-1,-1],[1,-1],[1,1],[-1,1],[-1,-1]]]}
    assert 0.749 < run.coverage_fraction(footprint, [-2,-2,2,2]) < 0.751
    multipolygon = {"type": "MultiPolygon", "coordinates": [
        [[[28,41.5],[28.875,41.5],[28.875,45.3],[28,45.3],[28,41.5]]],
        [[[30.625,41.5],[31.5,41.5],[31.5,45.3],[30.625,45.3],[30.625,41.5]]]]}
    assert run.coverage_fraction(multipolygon, [28,41.5,31.5,45.3]) == pytest.approx(0.5)
    assert run.coverage_fraction({"type": "Polygon", "coordinates": [outer]}, [20,0,21,1]) == 0


def test_single_pol_not_runnable(selection):
    data, catalogue, settings = selection
    catalogue[2]["product_name"] = SCENE.replace("1SDV", "1SSV")
    assert choose(selection)["acquisition_time"] == "2026-11-29T04:00:00Z"


def mock_catalogue(monkeypatch, catalogue):
    requests = []
    def collect(config, start, end, data, path, client=None):
        requests.append((start, end, client))
        return catalogue, {"scene_count": len(catalogue), "requests": 1}
    monkeypatch.setattr(run.scenes, "collect", collect)
    return requests


def test_newest_dry_run_preserves_catalogue_and_never_spawns(selection, monkeypatch, capsys):
    data, catalogue, settings = selection
    (data / "scenes.json").write_text("old catalogue")
    (data / "scenes.summary.json").write_text("old summary")
    before = {path.name: path.read_bytes() for path in data.glob("*.json")}
    requests = mock_catalogue(monkeypatch, catalogue)
    assert run.main(["--newest", "--since", "2026-11-29T00:00Z", "--dry-run"]) == 0
    assert {path.name: path.read_bytes() for path in data.glob("*.json")} == before
    assert not (data / "runs").exists() and not (data / "calls.jsonl").exists()
    output = capsys.readouterr().out
    assert "coverage=50.0%" in output and "footprint=3" in output
    assert all(f"run {name}:" in output for name in NAMES)
    assert len(requests) == 1
    assert requests[0][0] == run.scenes.utc("2026-11-29T00:00:00Z")


def test_newest_publishes_preserved_catalogue_then_runs(selection, monkeypatch):
    data, catalogue, settings = selection
    (data / "scenes.json").write_text("previous catalogue")
    (data / "scenes.summary.json").write_text("previous summary")
    mock_catalogue(monkeypatch, catalogue)
    assert run.main(["--newest", "--since", "2026-11-29T00:00Z"]) == 0
    assert json.loads((data / "scenes.json").read_text()) == catalogue
    assert next(data.glob("scenes.json.prev.*")).read_text() == "previous catalogue"
    assert next(data.glob("scenes.summary.json.prev.*")).read_text() == "previous summary"
    assert summary(data)["selection"]["ais_ships"] == 3
    assert [call["step"] for call in calls(data)] == NAMES


def test_watch_waits_then_runs_once_and_shares_request_budget(selection, monkeypatch, capsys):
    data, catalogue, settings = selection
    polls, sleeps = [], []
    def collect(config, start, end, data, path, client=None):
        polls.append(client)
        return ([] if len(polls) == 1 else catalogue), {"requests": 1}
    monkeypatch.setattr(run.scenes, "collect", collect)
    monkeypatch.setattr(run.time, "sleep", sleeps.append)
    assert run.main(["--watch", "--since", "2026-11-29T00:00Z", "--every", "600"]) == 0
    assert len(polls) == 2 and polls[0] is polls[1]
    assert sleeps == [600]
    assert [call["step"] for call in calls(data)] == NAMES
    assert "no qualifying scene" in capsys.readouterr().out


def test_newest_no_candidate_does_not_publish_or_run(selection, monkeypatch):
    data, catalogue, settings = selection
    mock_catalogue(monkeypatch, [])
    assert run.main(["--newest"]) == 1
    assert not (data / "scenes.json").exists()
    assert not (data / "runs").exists()


def test_refresh_failure_preserves_catalogue(selection, monkeypatch):
    data, catalogue, settings = selection
    (data / "scenes.json").write_text("preserve me")
    def failure(*args, **kwargs):
        raise ValueError("catalogue request budget exhausted")
    monkeypatch.setattr(run.scenes, "collect", failure)
    assert run.main(["--newest"]) == 1
    assert (data / "scenes.json").read_text() == "preserve me"
    assert not list(data.glob("*.prev.*"))


def test_explicit_scene_dry_run_force_preserves_everything(fake, monkeypatch, capsys):
    monkeypatch.setenv("MARIS_DATA", str(fake))
    assert run.run_scene(SCENE, fake) == 0
    before = {str(path): path.read_bytes() for path in fake.rglob("*") if path.is_file()}
    assert run.main(["--scene", SCENE, "--dry-run", "--force", "detect"]) == 0
    assert {str(path): path.read_bytes() for path in fake.rglob("*") if path.is_file()} == before
    output = capsys.readouterr().out
    assert "skip grd" in output and "preserve outputs and run detect" in output


@pytest.mark.parametrize("arguments", [
    ["--newest", "--min-sea", "nan"], ["--newest", "--min-sea", "1.1"],
    ["--watch", "--every", "0"], ["--watch", "--every", "inf"],
])
def test_invalid_selection_flags(fake, arguments):
    assert run.main(arguments) == 1
    assert not (fake / "runs").exists()


def test_force_app_module_alias(fake):
    assert run.run_scene(SCENE, fake) == 0
    assert run.run_scene(SCENE, fake, force="app_data") == 0
    assert [call["step"] for call in calls(fake)][len(NAMES):] == ["app"]
    assert [record["status"] for record in summary(fake)["steps"]] == ["skipped"] * (len(NAMES) - 1) + ["ok"]


def test_force_grd_preserves_lock_left_by_killed_child(fake):
    assert run.run_scene(SCENE, fake) == 0
    directory = fake / "runs" / SCENE
    (directory / ".grd.lock").write_text("")
    assert run.run_scene(SCENE, fake, force="grd") == 0
    assert not (directory / ".grd.lock").exists()
    assert len(list(directory.glob(".grd.lock.prev.*"))) == 1


def test_success_without_completion_marker_is_failure(fake, monkeypatch):
    monkeypatch.setattr(run, "step_command", lambda *args: [sys.executable, "-c", "pass"])
    assert run.run_scene(SCENE, fake) == 1
    result = summary(fake)
    assert result["failed_step"] == "grd"
    assert len(result["steps"]) == 1
    assert "grd.summary.json" in result["steps"][0]["error"]


def test_method_default_comes_from_config(fake):
    config = yaml.safe_load((run.ROOT / "config.yaml").read_text())
    config["run"]["method"] = "configured-method"
    path = fake / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    assert run.run_scene(SCENE, fake, config_path=path) == 0
    assert all(call["args"] == ["--method", "configured-method"] for call in calls(fake))


@pytest.mark.parametrize("now", ["2026-11-28T23:59:59Z", "2026-11-29T00:00:00Z"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_newest_window_not_open_exits_cleanly(selection, monkeypatch, capsys, now, dry_run):
    data, catalogue, settings = selection
    monkeypatch.setattr(run, "now_utc", lambda: run.scenes.utc(now))
    requests = mock_catalogue(monkeypatch, catalogue)
    arguments = ["--newest", "--since", "2026-11-29T00:00Z"]
    assert run.main(arguments + (["--dry-run"] if dry_run else [])) == 0
    assert "window not open yet" in capsys.readouterr().out
    assert requests == []
    assert not (data / "scenes.json").exists()
    assert not (data / "runs").exists()
    assert not (data / "calls.jsonl").exists()


def test_watch_waits_for_future_window_then_runs_once(selection, monkeypatch, capsys):
    data, catalogue, settings = selection
    current = [run.scenes.utc("2026-11-28T23:50:00Z")]
    monkeypatch.setattr(run, "now_utc", lambda: current[0])
    sleeps, requests = [], []
    def sleep(seconds):
        sleeps.append(seconds)
        # First wake equals since (still closed), second has the fixture scene.
        current[0] = run.scenes.utc("2026-11-29T00:00:00Z" if len(sleeps) == 1
                                   else "2026-11-29T07:00:00Z")
    def collect(config, start, end, data, path, client=None):
        assert start < end, "closed windows must not reach the catalogue"
        requests.append((start, end))
        return catalogue, {"requests": 1}
    monkeypatch.setattr(run.time, "sleep", sleep)
    monkeypatch.setattr(run.scenes, "collect", collect)
    assert run.main(["--watch", "--since", "2026-11-29T00:00Z", "--every", "600"]) == 0
    assert sleeps == [600, 600]
    assert len(requests) == 1
    assert [call["step"] for call in calls(data)] == NAMES
    output = capsys.readouterr().out
    assert output.count("window not open yet") == 2
    assert "next check 2026-11-29T00:00:00Z" in output
    assert "next check 2026-11-29T00:10:00Z" in output


@pytest.mark.parametrize("force", ["alerts", "risk"])
def test_force_preserves_alerts_directory_marker_and_downstream_app(fake, force):
    assert run.run_scene(SCENE, fake) == 0
    directory = fake / "runs" / SCENE
    old_summary = (directory / "alerts.summary.json").read_bytes()
    old_app = (directory / "app.summary.json").read_bytes()
    drafts = directory / "alerts"
    drafts.mkdir()
    (drafts / "alerts.json").write_text("old drafts")
    (drafts / "alerts.summary.json").write_bytes(old_summary)
    assert run.run_scene(SCENE, fake, force=force) == 0
    assert [call["step"] for call in calls(fake)][len(NAMES):] == NAMES[NAMES.index(force):]
    assert next(directory.glob("alerts.summary.json.prev.*")).read_bytes() == old_summary
    backup = next(directory.glob("alerts.prev.*"))
    assert (backup / "alerts.json").read_text() == "old drafts"
    assert (backup / "alerts.summary.json").read_bytes() == old_summary
    assert next(directory.glob("app.summary.json.prev.*")).read_bytes() == old_app
    assert not list(directory.glob("match.summary.json.prev.*"))


def test_resume_alerts_from_root_summary(fake, capsys):
    directory = fake / "runs" / SCENE
    directory.mkdir(parents=True)
    (directory / "alerts.summary.json").write_text(json.dumps({"product_name": SCENE}))
    assert run.run_scene(SCENE, fake) == 0
    assert [call["step"] for call in calls(fake)] == [name for name in NAMES if name != "alerts"]
    assert summary(fake)["steps"][-2]["step"] == "alerts"
    assert summary(fake)["steps"][-2]["status"] == "skipped"
    assert "skip alerts" in capsys.readouterr().out


def test_alerts_failure_stops_before_app(fake, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL", "alerts")
    assert run.run_scene(SCENE, fake) == 1
    assert [call["step"] for call in calls(fake)] == NAMES[:-1]
    result = summary(fake)
    assert result["failed_step"] == "alerts"
    assert result["steps"][-1]["error"] == "fixture step failed"
    assert not (fake / "runs" / SCENE / "app.summary.json").exists()


def test_alerts_requires_root_completion_marker(fake, monkeypatch):
    fake_command = run.step_command
    def command(step, *args):
        if step.name == "alerts":
            return [sys.executable, "-c", "pass"]
        return fake_command(step, *args)
    monkeypatch.setattr(run, "step_command", command)
    assert run.run_scene(SCENE, fake) == 1
    assert summary(fake)["failed_step"] == "alerts"
    assert "alerts.summary.json" in summary(fake)["steps"][-1]["error"]
    assert not (fake / "runs" / SCENE / "app.summary.json").exists()


def test_alerts_min_level_from_run_config(tmp_path):
    config = yaml.safe_load((run.ROOT / "config.yaml").read_text())
    config["run"]["alerts_min_level"] = "HIGH"
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    alerts = run.Step("alerts", ("alerts",))
    assert run.step_command(alerts, SCENE, path, "cfar")[-2:] == ["--min-level", "HIGH"]


def test_invalid_alerts_min_level(tmp_path):
    config = yaml.safe_load((run.ROOT / "config.yaml").read_text())
    config["run"]["alerts_min_level"] = "URGENT"
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match="run.alerts_min_level"):
        run.load_settings(path)


def test_aisgaps_precedes_risk_is_resumable_and_force_preserves_history(fake, monkeypatch):
    assert NAMES.index("aisgaps") + 1 == NAMES.index("risk")
    assert run.run_scene(SCENE, fake) == 0
    directory = fake / "runs" / SCENE
    previous = (directory / "aisgaps.summary.json").read_bytes()
    (directory / "aisgaps.geojson").write_text("old scene-bounded history")
    assert run.run_scene(SCENE, fake) == 0
    assert all(record["status"] == "skipped" for record in summary(fake)["steps"])
    assert run.run_scene(SCENE, fake, force="aisgaps") == 0
    assert [call["step"] for call in calls(fake)][len(NAMES):] == NAMES[NAMES.index("aisgaps"):]
    assert next(directory.glob("aisgaps.summary.json.prev.*")).read_bytes() == previous
    assert next(directory.glob("aisgaps.geojson.prev.*")).read_text() == "old scene-bounded history"
    assert not list(directory.glob("match.summary.json.prev.*"))
    monkeypatch.setenv("FAKE_FAIL", "aisgaps")
    assert run.run_scene(SCENE, fake, force="aisgaps") == 1
    assert summary(fake)["failed_step"] == "aisgaps"
    assert summary(fake)["steps"][-1]["step"] == "aisgaps"


def test_counts_expose_unverified_reception_category():
    assert run.key_counts(run.Step("match", ()), {"counts_by_category": {
        "matched": 4, "dark": 0, "no_ais_coverage": 101}}) == {
        "matched": 4, "dark": 0, "no_ais_coverage": 101}
