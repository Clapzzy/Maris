"""Hand-calculated keep/delete cases and prepared app integration, with 2×2 rasters."""
import json
from pathlib import Path

import pytest
import yaml

from maris import app_data, scan
from test_app_data import SCENE, make_radar
from test_app_demo import demo_run  # noqa: F401
from test_scan import FIXTURE


def owned(root, run, status="ok"):
    config = app_data.load_settings()
    config_path = root / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    metadata = dict(scene_id=SCENE, product_name=SCENE, acquisition_time=app_data.scene_time(SCENE).isoformat())
    raw = root / "raw/grd" / (SCENE + ".SAFE")
    scan.write_json(run / "scan.summary.json", dict(metadata, step="scan", status=status,
                    raw_directory=str(raw), config_file=str(config_path)))
    scan.write_json(run / "run.summary.json", dict(metadata, step="run", status=status))
    return config["scan"], raw, root / "dist/scan.log.json"


def snapshot(run):
    return {str(p.relative_to(run)): p.read_bytes() for p in run.rglob("*")
            if p.is_file() and p.suffix in {".json", ".geojson", ".png"}}


def test_cleanup_keeps_results_chips_caches_and_both_overlays(demo_run):
    root, run = demo_run
    settings, raw, log = owned(root, run)
    settings["intermediate_max_bytes"] = 1
    raw.mkdir(parents=True)
    (raw / "measurement.tif").write_bytes(b"raw")
    (raw.with_suffix(".zip")).write_bytes(b"zip")
    (run / "sigma0.tif").write_bytes(b"radar")
    (run / "tiles").mkdir()
    (run / "tiles/tile.png").write_bytes(b"tile")
    # Context, AIS, labels, models and benchmarks must remain outside the deletion set.
    protected = [root / "models/model.pt", root / "train/training.tif", root / "labels/hand.geojson",
                 root / "ais/ais.sqlite", root / "runs/xv3_benchmark/sigma0.tif"]
    for path in protected:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"retain")
    before = snapshot(run)
    ordinary = app_data.load_overlay(root, SCENE)
    demo = app_data.load_overlay(root, SCENE, demo=True)
    result = scan.cleanup_scene(root, SCENE, settings, log)
    assert not raw.exists() and not raw.with_suffix(".zip").exists()
    assert not any((run / name).exists() for name in ("sigma0.tif", "prep.tif", "mask.tif", "tiles"))
    assert app_data.load_overlay(root, SCENE) == ordinary
    assert app_data.load_overlay(root, SCENE, demo=True) == demo
    assert all(path.read_bytes() == b"retain" for path in protected)
    after = snapshot(run)
    assert all(after[name] == value for name, value in before.items() if name != "tiles/tile.png")
    events = json.loads(log.read_text())["events"]
    deleted = [e for e in events if e["phase"] == "deleted"]
    assert [(e["path"], e["bytes"]) for e in deleted] == [(e["path"], e["bytes"]) for e in result["deleted"]]
    assert len(events) == 2 * len(deleted)
    # 3 raw + 3 zip + 5 radar + 4 tile, plus the two tiny raster files' recorded sizes.
    assert result["bytes_deleted"] == 15 + sum(s["source_size"] for s in result["retired_sources"].values())
    unchanged = log.read_bytes()
    assert scan.cleanup_scene(root, SCENE, settings, log) == result
    assert log.read_bytes() == unchanged


@pytest.mark.parametrize("extra", [0, 1])
def test_exact_200_mb_boundary_with_sparse_intermediate(demo_run, extra):
    root, run = demo_run
    settings, _, log = owned(root, run)
    threshold = FIXTURE["cleanup_threshold"]
    assert settings["intermediate_max_bytes"] == threshold
    with (run / "sigma0.tif").open("wb") as target:
        target.truncate(threshold + extra)
    # Unknown outputs are preserved even when large; cleanup has a named allowlist.
    with (run / "other-output.tif").open("wb") as target:
        target.truncate(threshold + 1)
    result = scan.cleanup_scene(root, SCENE, settings, log)
    assert (run / "sigma0.tif").exists() is (extra == 0)
    assert (run / "other-output.tif").stat().st_size == threshold + 1
    assert result["bytes_deleted"] == (threshold + 1 if extra else 0)
    assert (run / "prep.tif").is_file()


@pytest.mark.parametrize("damage", ["missing_manifest", "wrong_scene", "wrong_product", "missing_identity", "failed_run", "incomplete_cleanup",
                                   "image_changed", "signature_changed", "unlogged_deletion", "focus_changed", "settings_changed"])
def test_retired_overlay_rejects_unverified_or_stale_cache(demo_run, damage):
    root, run = demo_run
    settings, _, log = owned(root, run)
    settings["intermediate_max_bytes"] = 1
    scan.cleanup_scene(root, SCENE, settings, log)
    cleanup = run / "scan-cleanup.summary.json"
    options = app_data.load_settings()
    if damage == "missing_manifest":
        cleanup.unlink()
    elif damage in {"wrong_scene", "wrong_product", "missing_identity", "incomplete_cleanup", "unlogged_deletion"}:
        document = json.loads(cleanup.read_text())
        if damage == "wrong_scene":
            document["scene_id"] = SCENE.replace("ABCD", "ABCE")
        elif damage == "wrong_product":
            document["product_name"] = SCENE.replace("ABCD", "ABCE")
        elif damage == "missing_identity":
            document.pop("scene_id")
            document.pop("product_name")
        elif damage == "incomplete_cleanup":
            document["status"] = "running"
        else:
            document["deleted"] = []
        scan.write_json(cleanup, document)
    elif damage == "failed_run":
        path = run / "run.summary.json"
        document = json.loads(path.read_text())
        document["status"] = "failed"
        scan.write_json(path, document)
    elif damage == "image_changed":
        (run / "demo-radar-focus.png").write_bytes(b"changed")
    elif damage == "signature_changed":
        path = run / "demo-radar-focus.summary.json"
        document = json.loads(path.read_text())
        document["signature"]["padding_m"] += 1
        scan.write_json(path, document)
    elif damage == "focus_changed":
        with (run / "match.geojson").open("a") as target:
            target.write(" ")
    elif damage == "settings_changed":
        options["demo"]["focus_padding_m"] += 1
    with pytest.raises(ValueError):
        app_data.load_overlay(root, SCENE, options, demo=True)


def test_new_live_raster_still_has_to_match_original_signature(demo_run):
    root, run = demo_run
    settings, _, log = owned(root, run)
    settings["intermediate_max_bytes"] = 1
    scan.cleanup_scene(root, SCENE, settings, log)
    make_radar(run)
    with pytest.raises(ValueError, match="stale"):
        app_data.load_overlay(root, SCENE)


def test_symlink_anywhere_in_raw_aborts_before_first_deletion(demo_run):
    root, run = demo_run
    settings, raw, log = owned(root, run)
    raw.mkdir(parents=True)
    (raw / "a.tif").write_bytes(b"raw")
    external = root / "models/checkpoint.pt"
    external.parent.mkdir()
    external.write_bytes(b"preserve")
    (raw / "z.tif").symlink_to(external)
    with pytest.raises(ValueError, match="symlink"):
        scan.cleanup_scene(root, SCENE, settings, log)
    assert (raw / "a.tif").read_bytes() == b"raw" and external.read_bytes() == b"preserve"
    assert not log.exists()


@pytest.mark.parametrize("suffix", ["A1F4", "0FF7"])
def test_protected_demo_scene_cannot_be_deleted(tmp_path, suffix):
    scene = SCENE[:-4] + suffix
    settings = scan.load_config(scan.ROOT / "config.yaml")["scan"]
    with pytest.raises(ValueError, match="protected"):
        scan.cleanup_scene(tmp_path, scene, settings, tmp_path / "scan.log.json")


def test_report_uses_saved_counts_and_top_reason(demo_run):
    root, run = demo_run
    # One row says 31 detections even though the fixture map has only three points.
    match = json.loads((run / "match.summary.json").read_text())
    match["counts_by_category"] = dict(matched=9, dark=7, no_ais_coverage=15)
    scan.write_json(run / "match.summary.json", match)
    record = dict(scene_id=SCENE, acquisition_time="2026-11-27T12:00:00Z", status="ok")
    output = root / "results.md"
    scan.write_report(root, [record], output)
    report = output.read_text()
    assert "| ok | 31 | 9 | 7 | 15 | 2 | 8 | 4 |" in report
    assert "Dark +3, 1.4 km from cable Balchik–Poti +3 = 6, HIGH" in report


def test_failed_run_cleans_raw_without_requiring_app_cache(demo_run):
    root, run = demo_run
    settings, raw, log = owned(root, run, status="failed")
    settings["intermediate_max_bytes"] = 1
    raw.mkdir(parents=True)
    (raw / "measurement.tif").write_bytes(b"raw")
    (run / "app.png").unlink()
    before = (run / "run.summary.json").read_bytes()
    scan.cleanup_scene(root, SCENE, settings, log)
    assert not raw.exists() and not (run / "prep.tif").exists()
    assert (run / "run.summary.json").read_bytes() == before
    with pytest.raises(ValueError):
        app_data.load_overlay(root, SCENE, demo=True)


def test_invalid_successful_app_cache_preserves_raw_and_stops_cleanup(demo_run):
    root, run = demo_run
    settings, raw, log = owned(root, run)
    raw.mkdir(parents=True)
    (raw / "measurement.tif").write_bytes(b"raw")
    (run / "app.png").unlink()
    with pytest.raises(ValueError, match="missing"):
        scan.cleanup_scene(root, SCENE, settings, log)
    assert (raw / "measurement.tif").read_bytes() == b"raw"
    assert not log.exists()


def test_every_geojson_and_summary_survives_even_inside_intermediates(demo_run):
    root, run = demo_run
    settings, raw, log = owned(root, run)
    raw.mkdir(parents=True)
    (raw / "receipt.summary.json").write_text("{}")
    tiles = run / "tiles"
    tiles.mkdir()
    (tiles / "retained.geojson").write_text("{}")
    (tiles / "intermediate.png").write_bytes(b"tile")
    # Tile group = 6 bytes > 5; retained evidence survives alongside raster cleanup.
    settings["intermediate_max_bytes"] = 5
    scan.cleanup_scene(root, SCENE, settings, log)
    assert (tiles / "retained.geojson").read_text() == "{}"
    assert not (tiles / "intermediate.png").exists()
    assert (raw / "receipt.summary.json").read_text() == "{}"


def test_cleanup_refuses_active_runner_without_removing_its_lock(demo_run):
    root, run = demo_run
    settings, _, log = owned(root, run)
    lock = run / ".run.lock"
    lock.write_text("fixture owner")
    with pytest.raises(FileExistsError):
        scan.cleanup_scene(root, SCENE, settings, log)
    assert lock.read_text() == "fixture owner" and (run / "prep.tif").is_file()
