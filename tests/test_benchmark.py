"""Tiny generated xView3-layout rasters with hand-calculated expectations."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
import yaml

from maris import benchmark

FIXTURES = Path(__file__).parent / "fixtures" / "benchmark"


@pytest.fixture
def scene_files(tmp_path):
    fixture = json.loads((FIXTURES / "scene.json").read_text())
    root = tmp_path / "download"
    scene = root / fixture["scene"]
    scene.mkdir(parents=True)
    transform = from_origin(*fixture["origin"], fixture["spacing"], fixture["spacing"])
    shape = fixture["shape"]
    for name, value in (("VV_dB.tif", fixture["vv_db"]), ("VH_dB.tif", fixture["vh_db"]),
                        ("bathymetry.tif", fixture["depth_m"]),
                        ("distance_from_shore.tif", fixture["distance_m"])):
        values = np.full(shape, value, dtype="float32")
        if name == "bathymetry.tif":
            values[:, fixture["land_column"]] = 10
        if name == "VV_dB.tif":
            values[tuple(fixture["nodata_pixel"])] = np.nan
        with rasterio.open(scene / name, "w", driver="GTiff", height=shape[0], width=shape[1],
                           count=1, dtype="float32", crs="EPSG:4326", transform=transform,
                           nodata=float("nan")) as target:
            target.write(values, 1)
            target.update_tags(product_name=fixture["product_name"])
            if name == "distance_from_shore.tif":
                target.set_band_unit(1, "m")
    with (root / "validation.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["scene_id", *fixture["labels"][0]])
        writer.writeheader()
        writer.writerows(dict(scene_id=fixture["scene"], **row) for row in fixture["labels"])
    config = yaml.safe_load((benchmark.ROOT / "config.yaml").read_text())
    models = tmp_path / "data/models/xview3_trial"
    models.mkdir(parents=True)
    for asset in config["xview3_trial"]["ensemble_weights"]:
        content = asset["name"].encode()
        (models / asset["name"]).write_bytes(content)
        asset.update(size_bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
        if asset["name"] == config["xview3_trial"]["model"]:
            config["xview3_trial"]["weights_sha256"] = asset["sha256"]
    config["benchmark"]["window_size_px"] = 4
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    return fixture, root, tmp_path / "data", config_path


def do_ingest(scene_files):
    fixture, root, data, config = scene_files
    summary = benchmark.ingest(root, fixture["scene"], data, config)
    return summary, data / "runs" / f"xv3_{fixture['scene']}"


def test_ingest_hand_power_mask_labels_and_provenance(scene_files):
    fixture, root, data, config = scene_files
    summary, run = do_ingest(scene_files)
    with rasterio.open(run / "sigma0.tif") as power:
        np.testing.assert_allclose(power.read()[:, 1, 1], fixture["expected_power"])
        assert np.isnan(power.read()[:, 0, 1]).all()
        assert power.descriptions == ("VV", "VH")
        assert power.tags()["scene_id"] == fixture["product_name"]
    with rasterio.open(run / "mask.tif") as mask:
        assert int(mask.read().sum()) == fixture["expected_sea_pixels"]
    with rasterio.open(run / "shore_distance_km.tif") as shore:
        assert shore.read(1)[1, 1] == 2
    labels = json.loads((data / "labels" / f"xv3_{fixture['scene']}.geojson").read_text())
    assert [f["properties"]["class"] for f in labels["features"]] == fixture["expected_classes"]
    assert labels["features"][0]["geometry"]["coordinates"] == pytest.approx(fixture["expected_first_lonlat"])
    assert all(f["properties"]["split"] == "test" for f in labels["features"])
    assert summary["sea_pixels"] == fixture["expected_sea_pixels"]
    assert summary["test_set_file"] == str(root / "validation.csv")
    assert summary["scene_id"] == fixture["product_name"]
    assert summary["ship_count"] == 2 and summary["label_count"] == 4
    assert summary["acquisition_time"] == "2026-11-27T12:00:00+00:00"


def test_ingest_outputs_are_tiled_and_large_scene_bigtiff_safe(scene_files, monkeypatch, tmp_path):
    # The live 28872 x 24809 output is 5.73 GB for sigma0 alone. Inspect the
    # actual creation options on a tiny input instead of allocating gigabytes.
    original_open = benchmark.rasterio.open
    creation_options = []
    def checked_open(path, mode="r", **kwargs):
        if mode == "w":
            creation_options.append(kwargs)
        return original_open(path, mode, **kwargs)
    monkeypatch.setattr(benchmark.rasterio, "open", checked_open)
    _, run = do_ingest(scene_files)
    assert len(creation_options) == 4
    for name in ("sigma0.tif", "prep.tif", "mask.tif", "shore_distance_km.tif"):
        with original_open(run / name) as source:
            assert source.is_tiled, f"{name}: window writes must not rewrite full-width strips"
    assert all(options.get("BIGTIFF") == "IF_SAFER" for options in creation_options)
    grid = json.loads((FIXTURES / "large_scene.json").read_text())
    large = tmp_path / "large-sparse.tif"
    # Sparse tiles test GDAL's real size decision without writing 5.73 GB.
    with original_open(large, "w", **dict(creation_options[0], **grid, SPARSE_OK=True)):
        pass
    assert large.read_bytes()[:4] in (b"II+\x00", b"MM\x00+")


def test_coarse_bathymetry_warps_nodata_and_sea_to_vv_grid(scene_files):
    fixture, root, data, config = scene_files
    # Each bathymetry cell covers 4x4 VV cells: first column land, second sea,
    # third nodata, fourth sea. One invalid VV pixel is already on land.
    depth = np.array([[10, -100, -32768, -100]] * 3, dtype="float32")
    with rasterio.open(root / fixture["scene"] / "bathymetry.tif", "w", driver="GTiff",
                       height=3, width=4, count=1, dtype="float32", crs="EPSG:4326",
                       transform=from_origin(*fixture["origin"], .0004, .0004), nodata=-32768) as target:
        target.write(depth, 1)
    summary, run = do_ingest(scene_files)
    with rasterio.open(run / "mask.tif") as source:
        expected = np.tile(np.repeat([0, 1, 0, 1], 4), (12, 1))
        np.testing.assert_array_equal(source.read(1), expected)
    assert summary["sea_pixels"] == 96


def test_ingest_refuses_overwrite_without_changing_outputs(scene_files):
    _, run = do_ingest(scene_files)
    original = (run / "sigma0.tif").read_bytes()
    with pytest.raises(FileExistsError, match="overwrite"):
        do_ingest(scene_files)
    assert (run / "sigma0.tif").read_bytes() == original


@pytest.mark.parametrize("failure", ["product", "mask", "csv"])
def test_ingest_rejects_missing_provenance_mask_or_invalid_labels(scene_files, failure):
    fixture, root, data, config = scene_files
    if failure == "product":
        fixture["product_name"] = "unknown"
        for name in ("VV_dB.tif", "VH_dB.tif"):
            with rasterio.open(root / fixture["scene"] / name, "r+") as target:
                target.update_tags(product_name="unknown")
    elif failure == "mask":
        (root / fixture["scene"] / "bathymetry.tif").unlink()
    else:
        path = root / "validation.csv"
        path.write_text(path.read_text().replace("HIGH", "MAYBE"))
    with pytest.raises((ValueError, OSError)):
        do_ingest(scene_files)
    assert not (data / "runs" / f"xv3_{fixture['scene']}").exists()
    assert not list(data.glob("labels/*.geojson"))


def test_global_assignment_then_hand_counted_strata():
    from shapely.geometry import box, mapping
    fixture = json.loads((FIXTURES / "scoring.json").read_text())
    def feature(item):
        return dict(type="Feature", properties=dict(item, split="test"),
                    geometry=dict(type="Point", coordinates=[item["lon"], 43]))
    labels = dict(type="FeatureCollection", split="test", features=list(map(feature, fixture["labels"])),
                  labelled_areas=[mapping(box(*fixture["area"]))])
    detections = dict(type="FeatureCollection", features=list(map(feature, fixture["detections"])))
    samples = {item["lon"]: item.get("shore_sample_km") for item in fixture["detections"]}
    report = benchmark.score_collections(detections, labels, benchmark.accuracy.load_settings(),
                                         [2, 20], lambda position: samples.get(position[0]))
    for key, expected in fixture["expected_overall"].items():
        assert report["overall"][key] == expected
    for field, expected in (("by_size", fixture["expected_size"]), ("by_shore", fixture["expected_shore"])):
        for name, counts in expected.items():
            assert [report[field][name][key] for key in ("tp", "fp", "fn")] == counts
        for key in ("tp", "fp", "fn"):
            assert sum(item[key] for item in report[field].values()) == report["overall"][key]
    assert report["excluded_non_ship_detection_count"] == fixture["expected_excluded_non_ship"]
    assert benchmark.shore_class(None, [2, 20]) == "unknown"


def fake_detector(command, **kwargs):
    """Only the process boundary is replaced; ingest/validation/scoring stay real."""
    from types import SimpleNamespace
    workspace = Path(command[1].split("=", 1)[1])
    product = command[command.index("--scene") + 1]
    method = command[command.index("--method") + 1]
    run = workspace / "runs" / product
    metadata = benchmark.scene_metadata(product)
    declared = "cfar" if method == "cfar" else method + ":fixture"
    config = yaml.safe_load(Path(command[command.index("--config") + 1]).read_text())
    ensemble = command[command.index("--ensemble") + 1]
    from maris.xview3_trial import ensemble_settings
    weights = [] if method == "cfar" else [dict(name=a["name"], sha256=a["sha256"])
                                           for a in ensemble_settings(config["xview3_trial"], ensemble)]
    benchmark.write_json(run / "detect.geojson", dict(type="FeatureCollection", **metadata, features=[]))
    benchmark.write_json(run / "detect.summary.json", dict(metadata, method=declared, count=0,
                         thresholds=config["detect"] if method == "cfar" else config["xview3_trial"],
                         render_thresholds=dict(detect=config["detect"], preprocess=config["preprocess"]),
                         cfar_thresholds=config["detect"], weights=weights, ensemble=ensemble))
    return SimpleNamespace(returncode=0, stderr="", stdout="")


def test_methods_have_isolated_outputs_and_original_product_cli(scene_files, monkeypatch):
    import subprocess
    fixture, _, data, config = scene_files
    _, run = do_ingest(scene_files)
    calls = []
    def runner(command, **kwargs):
        calls.append(command)
        return fake_detector(command, **kwargs)
    monkeypatch.setattr(subprocess, "run", runner)
    result = benchmark.run_detectors("xv3_" + fixture["scene"], data, config_path=config)
    assert len(calls) == 3
    assert {report["method"] for report in result["reports"]} == set(benchmark.METHODS)
    for method, report in zip(benchmark.METHODS, result["reports"]):
        assert report["overall"]["fn"] == 2 and report["overall"]["tp"] == report["overall"]["fp"] == 0
        assert report["by_shore"]["near"]["fn"] == report["by_shore"]["coastal"]["fn"] == 1
        assert report["test_set_file"].endswith("validation.csv")
        target = run / "methods" / method / "runs" / fixture["product_name"]
        assert (target / "sigma0.tif").resolve() == run / "sigma0.tif"
        assert (target / "detect.summary.json").is_file()
    assert not (run / "detect.geojson").exists()
    benchmark.run_detectors("xv3_" + fixture["scene"], data, config_path=config)
    assert len(calls) == 3  # Complete detector outputs resume without recomputing.


def test_a5000_commands_keep_cfar_local_without_executing(scene_files, monkeypatch):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    def forbidden(*args, **kwargs):
        pytest.fail("commands-only must not execute a process")
    monkeypatch.setattr(subprocess, "run", forbidden)
    result = benchmark.run_detectors("xv3_" + fixture["scene"], data, config_path=config,
                                      ensemble="full", a5000=True, commands_only=True)
    assert "-m maris.detect" in result["commands"][0]
    for command in result["commands"][1:]:
        assert "scripts/a5000.sh" in command and "--ensemble full" in command
        assert fixture["product_name"] in command and "--data" in command
    assert result["reports"] == []


def test_scoring_rejects_method_provenance_mismatch(scene_files, monkeypatch):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    monkeypatch.setattr(subprocess, "run", fake_detector)
    scene = "xv3_" + fixture["scene"]
    benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    _, target, _ = benchmark.method_workspace(scene, data, "cfar")
    summary_path = target / "detect.summary.json"
    summary = json.loads(summary_path.read_text())
    summary["method"] = "xview3:fixture"
    benchmark.write_json(summary_path, summary)
    with pytest.raises(ValueError, match="method disagrees"):
        benchmark.score_method(scene, data, "cfar", config)


def cli_command(scene_files, *args):
    import os
    import subprocess
    import sys
    _, _, data, config = scene_files
    return subprocess.run([sys.executable, "-m", "maris.benchmark", *args, "--config", str(config)],
                          env=dict(os.environ, MARIS_DATA=str(data)), cwd=benchmark.ROOT,
                          text=True, capture_output=True)


def test_cli_ingest_real_cpu_detector_accuracy_and_markdown(scene_files, tmp_path):
    fixture, root, data, _ = scene_files
    result = cli_command(scene_files, "ingest", "--xview3", str(root), "--scene", fixture["scene"])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["sea_pixels"] == fixture["expected_sea_pixels"]
    out = tmp_path / "dist/benchmark/xview3.md"
    args = ("run", "--scene", "xv3_" + fixture["scene"], "--methods", "cfar", "--out", str(out))
    result = cli_command(scene_files, *args)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["scene_count"] == 1
    assert summary["methods"]["cfar"]["overall"]["tp"] == 0
    assert summary["methods"]["cfar"]["overall"]["fn"] == 2
    assert summary["methods"]["cfar"]["overall"]["fp"] == 0
    text = out.read_text()
    assert "| cfar | Shore 2–20 km |" in text
    assert "| cfar | Length <25 m |" in text
    assert fixture["product_name"] in text and str(root / "validation.csv") in text
    assert "were trained on xView3 data" in text and "not independent of the model family" in text
    assert out.with_suffix(".summary.json").is_file()
    run = data / "runs" / ("xv3_" + fixture["scene"])
    report = json.loads(next((run / "methods/cfar/runs").glob("*/accuracy_cfar.json")).read_text())
    assert report["by_shore"]["near"]["fn"] == 1
    assert (run / "benchmark.summary.json").is_file()
    original = out.read_bytes()
    result = cli_command(scene_files, *args)
    assert result.returncode == 1 and "refusing to overwrite" in result.stderr
    assert "Traceback" not in result.stderr
    assert out.read_bytes() == original


def test_all_method_report_and_a5000_cli_plan(scene_files, monkeypatch, tmp_path, capsys):
    import subprocess
    fixture, root, data, config = scene_files
    monkeypatch.setenv("MARIS_DATA", str(data))
    benchmark.main(["ingest", "--xview3", str(root), "--all", "--config", str(config)])
    assert len(json.loads(capsys.readouterr().out)) == 1
    monkeypatch.setattr(subprocess, "run", fake_detector)
    out = tmp_path / "xview3.md"
    benchmark.main(["run", "--all", "--config", str(config), "--out", str(out)])
    summary = json.loads(capsys.readouterr().out)
    assert set(summary["methods"]) == set(benchmark.METHODS)
    assert "| hybrid | Overall |" in out.read_text()
    assert "xView3 data*" in out.read_text()
    # A plan can be printed after a completed run; it does not replace scores.
    benchmark.main(["run", "--all", "--config", str(config), "--a5000", "--commands-only"])
    commands = json.loads(capsys.readouterr().out)["commands"]
    assert sum("scripts/a5000.sh" in command for command in commands) == 2


@pytest.mark.parametrize("bad_scene,all_failed", [("000-bad", False), ("zzz-bad", False), ("000-bad", True)])
def test_cli_all_continues_and_reports_each_scene(scene_files, bad_scene, all_failed):
    import shutil
    fixture, root, data, _ = scene_files
    shutil.copytree(root / fixture["scene"], root / bad_scene)
    (root / bad_scene / "VH_dB.tif").unlink()
    if all_failed:
        (root / fixture["scene"] / "VH_dB.tif").unlink()
    result = cli_command(scene_files, "ingest", "--xview3", str(root), "--all")
    assert result.returncode == 1  # Failed batches remain visible to the job runner.
    statuses = json.loads(result.stdout)
    assert [row["benchmark_scene_id"] for row in statuses] == ["xv3_" + scene for scene in sorted([bad_scene, fixture["scene"]])]
    by_scene = {row["benchmark_scene_id"]: row for row in statuses}
    bad = by_scene["xv3_" + bad_scene]
    assert bad["status"] == "failed" and "VH_dB.tif" in bad["error"]
    good = by_scene["xv3_" + fixture["scene"]]
    assert good["status"] == ("failed" if all_failed else "ok")
    if not all_failed:
        assert good["sea_pixels"] == fixture["expected_sea_pixels"]
        assert (data / "runs" / good["benchmark_scene_id"] / "benchmark_ingest.summary.json").is_file()
    assert not (data / "runs" / ("xv3_" + bad_scene)).exists()
    assert not list((data / "runs").glob(".benchmark-ingest-*"))
    assert "Traceback" not in result.stderr
    assert "xv3_" + bad_scene + ": failed" in result.stderr
    assert good["benchmark_scene_id"] + ": " + good["status"] in result.stderr


def test_cli_all_write_failure_cleans_stage_and_keeps_next_scene(scene_files, monkeypatch, capsys):
    import shutil
    fixture, root, data, config = scene_files
    bad_scene = "000-write-failure"
    shutil.copytree(root / fixture["scene"], root / bad_scene)
    original_ingest = benchmark.ingest
    def write_error(*args):
        raise rasterio.errors.RasterioIOError("fixture block write failed") from RuntimeError("fixture disk failure")
    def ingest_with_failure(xview3, scene, *args):
        if scene == bad_scene:
            with monkeypatch.context() as patch:
                # Fail only after staging files and writers have been created.
                patch.setattr(benchmark, "sigma0_to_rgb", write_error)
                return original_ingest(xview3, scene, *args)
        return original_ingest(xview3, scene, *args)
    monkeypatch.setattr(benchmark, "ingest", ingest_with_failure)
    monkeypatch.setenv("MARIS_DATA", str(data))
    with pytest.raises(SystemExit) as result:
        benchmark.main(["ingest", "--xview3", str(root), "--all", "--config", str(config)])
    assert result.value.code == 1
    captured = capsys.readouterr()
    statuses = json.loads(captured.out)
    assert [row["status"] for row in statuses] == ["failed", "ok"]
    assert "fixture disk failure" in statuses[0]["error"]
    assert "fixture disk failure" in captured.err
    assert not (data / "runs" / ("xv3_" + bad_scene)).exists()
    assert not (data / "labels" / ("xv3_" + bad_scene + ".geojson")).exists()
    assert not list((data / "runs").glob(".benchmark-ingest-*"))
    assert (data / "runs" / ("xv3_" + fixture["scene"]) / "benchmark_ingest.summary.json").is_file()


def test_all_raster_reads_are_bounded_windows(scene_files, monkeypatch):
    original = benchmark.WarpedVRT
    calls = []
    class CheckedVRT:
        def __init__(self, *args, **kwargs):
            self.source = original(*args, **kwargs)
        def __enter__(self):
            self.source.__enter__()
            return self
        def __exit__(self, *args):
            return self.source.__exit__(*args)
        def read(self, *args, **kwargs):
            window = kwargs.get("window")
            assert window is not None and window.width <= 4 and window.height <= 4
            calls.append(window)
            return self.source.read(*args, **kwargs)
    monkeypatch.setattr(benchmark, "WarpedVRT", CheckedVRT)
    do_ingest(scene_files)
    assert calls


def test_lat_lon_labels_and_sidecar_product_metadata(scene_files):
    fixture, root, data, config = scene_files
    for name in ("VV_dB.tif", "VH_dB.tif"):
        with rasterio.open(root / fixture["scene"] / name, "r+") as source:
            source.update_tags(product_name="")
    benchmark.write_json(root / fixture["scene"] / "metadata.json", dict(product_name=fixture["product_name"]))
    with (root / "validation.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["scene_id", "lon", "lat", "vessel_length_m", "is_vessel",
                                                   "confidence", "distance_from_shore_km"])
        writer.writeheader()
        writer.writerow(dict(scene_id=fixture["scene"], lon=fixture["expected_first_lonlat"][0],
                             lat=fixture["expected_first_lonlat"][1], vessel_length_m=20,
                             is_vessel="True", confidence="HIGH", distance_from_shore_km=0))
    summary, _ = do_ingest(scene_files)
    labels = json.loads(Path(summary["labels_file"]).read_text())
    assert summary["ship_count"] == 1
    assert labels["features"][0]["geometry"]["coordinates"] == fixture["expected_first_lonlat"]
    assert labels["features"][0]["properties"]["distance_from_shore_km"] == 0


def test_unknown_distance_units_do_not_invent_shore_false_positives(scene_files, monkeypatch):
    import subprocess
    fixture, root, data, config = scene_files
    with rasterio.open(root / fixture["scene"] / "distance_from_shore.tif", "r+") as target:
        target.set_band_unit(1, "unknown")
    _, run = do_ingest(scene_files)
    with rasterio.open(run / "shore_distance_km.tif") as source:
        assert np.isnan(source.read()).all()
    monkeypatch.setattr(subprocess, "run", fake_detector)
    scene = "xv3_" + fixture["scene"]
    benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    _, target, metadata = benchmark.method_workspace(scene, data, "cfar")
    benchmark.write_json(target / "detect.geojson", dict(type="FeatureCollection", **metadata, features=[
        dict(type="Feature", properties=dict(length_m=30, method="cfar"),
             geometry=dict(type="Point", coordinates=[29.00155, 42.99995]))]))
    summary = json.loads((target / "detect.summary.json").read_text())
    summary["count"] = 1
    benchmark.write_json(target / "detect.summary.json", summary)
    report = benchmark.score_method(scene, data, "cfar", config)
    assert report["overall"]["fp"] == report["by_shore"]["unknown"]["fp"] == 1
    assert report["by_shore"]["coastal"]["fp"] == 0


def test_source_time_conflict_rejected_before_publication(scene_files):
    fixture, root, data, config = scene_files
    with rasterio.open(root / fixture["scene"] / "VV_dB.tif", "r+") as target:
        target.update_tags(acquisition_time="2020-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="acquisition time disagrees"):
        do_ingest(scene_files)
    assert not (data / "runs").exists()


def test_aggregate_sums_counts_before_metrics():
    from copy import deepcopy
    fixture = json.loads((FIXTURES / "scoring.json").read_text())
    first = dict(method="cfar", thresholds={}, detection_count=4, label_count=4, excluded_detection_count=2,
                 overall=benchmark.accuracy.metrics(2, 2, 2),
                 by_size={k: benchmark.accuracy.metrics(*v) for k, v in fixture["expected_size"].items()},
                 by_shore={k: benchmark.accuracy.metrics(*v) for k, v in fixture["expected_shore"].items()})
    second = deepcopy(first)
    # An additional empty-detection scene has one small near-shore missed ship.
    second.update(overall=benchmark.accuracy.metrics(0, 0, 1), detection_count=0, label_count=1,
                  excluded_detection_count=0,
                  by_size={k: benchmark.accuracy.metrics(0, 0, int(k == "small")) for k in benchmark.accuracy.SIZE_CLASSES},
                  by_shore={k: benchmark.accuracy.metrics(0, 0, int(k == "near")) for k in benchmark.SHORE_CLASSES})
    combined = benchmark.aggregate_reports([first, second])["cfar"]
    assert combined["overall"]["tp"] == 2 and combined["overall"]["fn"] == 3
    assert combined["overall"]["precision"] == .5
    assert combined["overall"]["recall"] == 2 / 5
    assert combined["overall"]["f1"] == 4 / 9
    assert combined["scene_count"] == 2
    assert combined["by_size"]["small"]["fn"] == 1


@pytest.mark.parametrize("args,error", [
    (["run", "--all"], "distinct ingested scenes"),
    (["ingest", "--xview3", "/tmp/042-no-such-xview3", "--all"], "No such file"),
    (["run", "--scene", "../escape"], "start with xv3_"),
])
def test_cli_missing_data_and_invalid_scene_errors_are_clean(tmp_path, monkeypatch, capsys, args, error):
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    with pytest.raises(SystemExit) as result:
        benchmark.main(args)
    assert result.value.code == 1
    output = capsys.readouterr().err
    assert error in output and "Traceback" not in output


@pytest.mark.parametrize("explicit_cause", [True, False])
def test_cli_reports_underlying_rasterio_write_exception_chain(scene_files, monkeypatch, capsys, explicit_cause):
    fixture, root, data, config = scene_files
    monkeypatch.setenv("MARIS_DATA", str(data))
    def failed_ingest(*args):
        try:
            raise RuntimeError("TIFFAppendToStrip:Maximum TIFF file size exceeded. Use BIGTIFF=YES creation option.")
        except RuntimeError as cause:
            if explicit_cause:
                raise rasterio.errors.RasterioIOError("Write failed. See previous exception for details.") from cause
            raise rasterio.errors.RasterioIOError("Write failed. See previous exception for details.")
    monkeypatch.setattr(benchmark, "ingest", failed_ingest)
    with pytest.raises(SystemExit) as result:
        benchmark.main(["ingest", "--xview3", str(root), "--scene", fixture["scene"], "--config", str(config)])
    assert result.value.code == 1
    error = capsys.readouterr().err
    assert "RasterioIOError: Write failed" in error
    assert "Maximum TIFF file size exceeded" in error and "BIGTIFF=YES" in error
    assert "Traceback" not in error


def test_cli_requires_explicit_shared_data_directory(monkeypatch, capsys):
    monkeypatch.delenv("MARIS_DATA", raising=False)
    with pytest.raises(SystemExit) as error:
        benchmark.main(["run", "--all"])
    assert error.value.code == 1
    assert "set MARIS_DATA" in capsys.readouterr().err


def test_real_aoi_land_fallback_keeps_hand_mask(scene_files):
    import pyogrio.raw
    import shapely
    from shapely.geometry import box
    fixture, root, data, config_path = scene_files
    (root / fixture["scene"] / "bathymetry.tif").unlink()
    land = data / "context/land.gpkg"
    land.parent.mkdir(parents=True)
    polygon = box(29, 42.9988, 29.0001, 43)
    pyogrio.raw.write(str(land), shapely.to_wkb(np.array([polygon], dtype=object)), [], [],
                     driver="GPKG", layer="land", geometry_type="Polygon", crs="EPSG:4326")
    config = yaml.safe_load(config_path.read_text())
    config["preprocess"]["coast_buffer_m"] = 0  # Unbuffered one-pixel coast is hand-countable.
    config_path.write_text(yaml.safe_dump(config))
    summary, run = do_ingest(scene_files)
    assert "land.gpkg" in summary["mask_rule"]
    with rasterio.open(run / "mask.tif") as mask:
        assert int(mask.read().sum()) == fixture["expected_sea_pixels"]


def test_projected_scene_converts_positions_and_power_to_wgs84(scene_files):
    fixture, root, data, config = scene_files
    # UTM zone 35N: easting 500000 is the 27-degree central meridian.
    for path in (root / fixture["scene"]).glob("*.tif"):
        with rasterio.open(path, "r+") as target:
            target.crs = "EPSG:32635"
            target.transform = from_origin(500000, 4700000, 10, 10)
    summary, run = do_ingest(scene_files)
    with rasterio.open(run / "sigma0.tif") as power:
        assert power.crs.to_epsg() == 4326
        values = power.read()
        valid = np.all(np.isfinite(values), axis=0)
        assert valid.any()
        for band, expected in zip(values, fixture["expected_power"]):
            np.testing.assert_allclose(band[valid], expected)
    labels = json.loads(Path(summary["labels_file"]).read_text())
    for feature in labels["features"]:
        lon, lat = feature["geometry"]["coordinates"]
        assert 27 < lon < 27.01 and 42 < lat < 43


def test_ingest_publication_race_keeps_other_writers_labels(scene_files, monkeypatch):
    fixture, root, data, config = scene_files
    original_link = benchmark.os.link
    label = data / "labels" / f"xv3_{fixture['scene']}.geojson"
    def race(source, destination):
        if destination == label:
            label.write_text("another writer")
        return original_link(source, destination)
    monkeypatch.setattr(benchmark.os, "link", race)
    with pytest.raises(FileExistsError):
        do_ingest(scene_files)
    assert label.read_text() == "another writer"
    assert not (data / "runs" / f"xv3_{fixture['scene']}").exists()


def test_reusing_another_model_ensemble_is_rejected(scene_files, monkeypatch):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    monkeypatch.setattr(subprocess, "run", fake_detector)
    scene = "xv3_" + fixture["scene"]
    benchmark.run_detectors(scene, data, methods=["xview3"], config_path=config, ensemble="r34")
    with pytest.raises(ValueError, match="ensemble disagrees"):
        benchmark.run_detectors(scene, data, methods=["xview3"], config_path=config, ensemble="full")


@pytest.mark.parametrize("shore_source", ["raster", "archive", "projected_archive", "missing"])
def test_fp_shore_distance_and_unknown_reason(scene_files, monkeypatch, shore_source):
    import io
    import subprocess
    import tarfile
    import warnings
    fixture, root, data, config = scene_files
    if shore_source != "raster":
        (root / fixture["scene"] / "distance_from_shore.tif").unlink()
    if shore_source == "projected_archive":
        for path in (root / fixture["scene"]).glob("*.tif"):
            with rasterio.open(path, "r+") as source:
                source.crs = "EPSG:32635"
                source.transform = from_origin(500000, 4700000, 10, 10)
    summary, run = do_ingest(scene_files)
    if shore_source in ("archive", "projected_archive"):
        # Nearest native row/column (3, 4) to FP (6, 8): 3-4-5 triangle,
        # 5 pixels * 10 metres = .05 km, independently of WGS84 pixel size.
        contours = np.empty(1, dtype=object)
        contours[0] = np.array([[3., 4.], [0., 0.]])
        stream = io.BytesIO()
        np.save(stream, contours)
        with tarfile.open(root / "shoreline-validation.tar.gz", "w:gz") as archive:
            member = tarfile.TarInfo(f"validation/{fixture['scene']}_shoreline.npy")
            member.size = len(stream.getvalue())
            archive.addfile(member, io.BytesIO(stream.getvalue()))
    labels_path = Path(summary["labels_file"])
    labels = json.loads(labels_path.read_text())
    labels["features"] = []
    benchmark.write_json(labels_path, labels)
    monkeypatch.setattr(subprocess, "run", fake_detector)
    scene = "xv3_" + fixture["scene"]
    benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    _, target, metadata = benchmark.method_workspace(scene, data, "cfar")
    with rasterio.open(root / fixture["scene"] / "VV_dB.tif") as source:
        position = benchmark.Transformer.from_crs(source.crs, 4326, always_xy=True).transform(
            *(source.transform @ (8.5, 6.5)))
    feature = dict(type="Feature", id="known-fp", properties=metadata,
                   geometry=dict(type="Point", coordinates=position))
    benchmark.write_json(target / "detect.geojson", dict(type="FeatureCollection", **metadata, features=[feature]))
    benchmark.write_json(target / "detect.summary.json", dict(metadata, method="cfar", count=1, thresholds={}))
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        report = benchmark.score_method(scene, data, "cfar", config)
    assert report["overall"]["fp"] == 1
    record = report["assignments"][0]
    if shore_source == "missing":
        assert report["by_shore"]["unknown"]["fp"] == 1
        assert report["shore_unknowns"][0]["detection_id"] == "known-fp"
        assert "no local xView3 shoreline" in record["shore_unknown_reason"]
    else:
        expected = 2 if shore_source == "raster" else .05
        assert record["distance_from_shore_km"] == pytest.approx(expected)
        assert report["by_shore"]["coastal" if shore_source == "raster" else "near"]["fp"] == 1
        assert report["shore_unknowns"] == []


def test_fresh_report_rescores_cached_methods_without_overwriting(scene_files, monkeypatch, tmp_path):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    calls = []
    def runner(command, **kwargs):
        calls.append(command)
        return fake_detector(command, **kwargs)
    monkeypatch.setattr(subprocess, "run", runner)
    scene = "xv3_" + fixture["scene"]
    first = tmp_path / "first.md"
    initial = benchmark.run_benchmark([scene], data, config_path=config, out=first)
    original = {p: p.read_bytes() for p in [first, first.with_suffix(".summary.json"),
                                           data / "runs" / scene / "benchmark.summary.json"]}
    # Scoring-only settings may change without invalidating inference.
    settings = yaml.safe_load(config.read_text())
    settings["benchmark"]["shore_edges_km"] = [1, 10]
    config.write_text(yaml.safe_dump(settings))
    second = tmp_path / "second.md"
    rerun = benchmark.run_benchmark([scene], data, config_path=config, out=second)
    assert len(calls) == 3
    assert initial["inference_reused_count"] == 0 and rerun["inference_reused_count"] == 3
    assert all(p.read_bytes() == content for p, content in original.items())
    assert (tmp_path / "second.scenes" / scene / "cfar/accuracy_cfar.json").is_file()
    assert rerun["shore_unknowns"] == []


@pytest.mark.parametrize("change", ["input", "config", "output", "weights"])
def test_changed_cache_requires_force(scene_files, monkeypatch, change):
    import os
    import subprocess
    fixture, _, data, config = scene_files
    _, run = do_ingest(scene_files)
    monkeypatch.setattr(subprocess, "run", fake_detector)
    scene = "xv3_" + fixture["scene"]
    method = "xview3" if change == "weights" else "cfar"
    benchmark.run_detectors(scene, data, methods=[method], config_path=config)
    _, target, _ = benchmark.method_workspace(scene, data, method)
    if change == "config":
        settings = yaml.safe_load(config.read_text())
        settings["detect"]["pfa"] *= 2
        config.write_text(yaml.safe_dump(settings))
    else:
        path = (run / "mask.tif" if change == "input" else target / "detect.geojson"
                if change == "output" else next((data / "models/xview3_trial").glob("*resnet34*")))
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
    def forbidden(*args, **kwargs):
        pytest.fail("changed cache must require explicit --force before inference")
    monkeypatch.setattr(subprocess, "run", forbidden)
    with pytest.raises(ValueError, match="changed; use --force"):
        benchmark.run_detectors(scene, data, methods=[method], config_path=config)


def test_force_reruns_and_preserves_previous_inference(scene_files, monkeypatch):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    calls = []
    def runner(command, **kwargs):
        calls.append(command)
        return fake_detector(command, **kwargs)
    monkeypatch.setattr(subprocess, "run", runner)
    scene = "xv3_" + fixture["scene"]
    benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    _, target, _ = benchmark.method_workspace(scene, data, "cfar")
    original = (target / "detect.summary.json").read_bytes()
    benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config, force=True)
    assert len(calls) == 2
    archive = next(target.parent.glob(target.name + ".previous-*"))
    assert (archive / "detect.summary.json").read_bytes() == original
    benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    assert len(calls) == 2


def test_legacy_cfar_cache_validates_thresholds_and_input_age(scene_files, monkeypatch):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    monkeypatch.setattr(subprocess, "run", fake_detector)
    scene = "xv3_" + fixture["scene"]
    benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    _, target, _ = benchmark.method_workspace(scene, data, "cfar")
    (target / "benchmark.detector-cache.json").unlink()
    def forbidden(*args, **kwargs):
        pytest.fail("validated legacy output must not invoke inference")
    monkeypatch.setattr(subprocess, "run", forbidden)
    result = benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    assert result["reports"][0]["inference_reused"]
    assert result["reports"][0]["cache_validation"].startswith("legacy")
    summary_path = target / "detect.summary.json"
    summary = json.loads(summary_path.read_text())
    summary["thresholds"]["pfa"] *= 2
    benchmark.write_json(summary_path, summary)
    with pytest.raises(ValueError, match="config changed; use --force"):
        benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)


@pytest.mark.parametrize("raises", [False, True])
def test_failed_force_restores_saved_inference(scene_files, monkeypatch, raises):
    import subprocess
    from types import SimpleNamespace
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    monkeypatch.setattr(subprocess, "run", fake_detector)
    scene = "xv3_" + fixture["scene"]
    benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    _, target, _ = benchmark.method_workspace(scene, data, "cfar")
    original = (target / "detect.geojson").read_bytes()
    def failed(*args, **kwargs):
        (target / "detect.geojson").write_text("partial replacement")
        if raises:
            raise OSError("fixture process failed")
        return SimpleNamespace(returncode=1, stderr="fixture process failed")
    monkeypatch.setattr(subprocess, "run", failed)
    with pytest.raises((OSError, RuntimeError), match="fixture process failed"):
        benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config, force=True)
    assert (target / "detect.geojson").read_bytes() == original
    assert (target / "benchmark.detector-cache.json").is_file()
    assert benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)["reports"][0]["inference_reused"]


def test_report_cites_used_checkpoint_and_unverified_validation_training(scene_files, monkeypatch, tmp_path):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    monkeypatch.setattr(subprocess, "run", fake_detector)
    out = tmp_path / "provenance.md"
    summary = benchmark.run_benchmark(["xv3_" + fixture["scene"]], data,
                                      methods=["xview3", "hybrid"], config_path=config, out=out)
    assert len(summary["checkpoint_provenance"]) == 1  # Same checkpoint, two methods.
    checkpoint = summary["checkpoint_provenance"][0]
    settings = yaml.safe_load(config.read_text())["xview3_trial"]
    assert checkpoint["name"] == settings["model"]
    assert checkpoint["sha256"] == settings["weights_sha256"]
    assert checkpoint["training_used_xview3_validation"] == "not verified"
    assert checkpoint["source_url"].endswith("/" + settings["model"])
    text = out.read_text()
    for value in (settings["model"], settings["weights_sha256"], checkpoint["local_file"],
                  checkpoint["source_url"], "docs/data-sources.md", "tasks/031-xview3-trial.md",
                  "third_party/xview3_selim/README.md", "**not verified**"):
        assert value in text
    # A changed local manifest must not attribute an unrecognised hash to the release.
    unknown = dict(weights=[dict(name=settings["model"], sha256="0" * 64)])
    assert benchmark.checkpoint_provenance(unknown, data, yaml.safe_load(config.read_text()), config)[0]["source_url"] is None


def test_legacy_learned_cache_verifies_checkpoint_bytes(scene_files, monkeypatch):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    monkeypatch.setattr(subprocess, "run", fake_detector)
    scene = "xv3_" + fixture["scene"]
    benchmark.run_detectors(scene, data, methods=["xview3"], config_path=config)
    _, target, _ = benchmark.method_workspace(scene, data, "xview3")
    (target / "benchmark.detector-cache.json").unlink()
    def forbidden(*args, **kwargs):
        pytest.fail("legacy cache validation must not execute inference")
    monkeypatch.setattr(subprocess, "run", forbidden)
    result = benchmark.run_detectors(scene, data, methods=["xview3"], config_path=config)
    assert result["reports"][0]["inference_reused"]
    model = next((data / "models/xview3_trial").glob("*resnet34*"))
    model.write_bytes(b"invalid checkpoint")
    with pytest.raises(ValueError, match="checkpoint disagrees"):
        benchmark.run_detectors(scene, data, methods=["xview3"], config_path=config)


def test_cli_force_archives_accuracy_with_previous_detections(scene_files, monkeypatch, tmp_path, capsys):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    monkeypatch.setenv("MARIS_DATA", str(data))
    calls = []
    def runner(command, **kwargs):
        calls.append(command)
        return fake_detector(command, **kwargs)
    monkeypatch.setattr(subprocess, "run", runner)
    args = ["run", "--scene", "xv3_" + fixture["scene"], "--methods", "cfar", "--config", str(config)]
    benchmark.main([*args, "--out", str(tmp_path / "original.md")])
    capsys.readouterr()
    benchmark.main([*args, "--force", "--out", str(tmp_path / "forced.md")])
    result = json.loads(capsys.readouterr().out)
    assert len(calls) == 2 and result["inference_reused_count"] == 0
    _, target, _ = benchmark.method_workspace("xv3_" + fixture["scene"], data, "cfar")
    archive = next(target.parent.glob(target.name + ".previous-*"))
    assert (archive / "accuracy_cfar.json").is_file()
    assert (archive / "detect.geojson").is_file()
    assert (target / "accuracy_cfar.json").is_file()


def test_partial_inference_requires_inspection_without_force(scene_files, monkeypatch):
    import subprocess
    fixture, _, data, config = scene_files
    do_ingest(scene_files)
    scene = "xv3_" + fixture["scene"]
    _, target, _ = benchmark.method_workspace(scene, data, "cfar")
    (target / "chips").mkdir()
    (target / "chips/previous.txt").write_text("partial fixture")
    def forbidden(*args, **kwargs):
        pytest.fail("partial inference must be inspected before a retry")
    monkeypatch.setattr(subprocess, "run", forbidden)
    with pytest.raises(FileExistsError, match="partial detector outputs"):
        benchmark.run_detectors(scene, data, methods=["cfar"], config_path=config)
    assert (target / "chips/previous.txt").read_text() == "partial fixture"
