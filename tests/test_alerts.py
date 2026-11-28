from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image
import pytest
import rasterio
from rasterio.transform import from_origin
import yaml

from maris import alerts

FIXTURE = Path(__file__).parent / "fixtures" / "alerts"
SCENE = "S1A_IW_GRDH_1SDV_20261127T120000_20261127T120025_061234_079ABC_ABCD"


def risk_document():
    return json.loads((FIXTURE / "risk.geojson").read_text())


def test_ranking_and_verbatim_evidence():
    document = risk_document()
    original = deepcopy(document)
    records = alerts.build_records(document, SCENE)
    assert [r["id"] for r in records] == ["matched-1", "dark-1", "spoof-1", "dark-unknown"]
    assert [r["rank"] for r in records] == [1, 2, 3, 4]
    assert [r["length_m"] for r in records] == [80, 120, 90, None]
    assert [r["mmsi"] for r in records] == [111111111, None, 222222222, None]
    for record in records:
        props = next(f["properties"] for f in document["features"] if f["id"] == record["id"])
        assert record["reasons"] == props["reasons"]
        assert record["scene_id"] == SCENE
        assert record["acquisition_time"] == "2026-11-27T12:00:00+00:00"
        assert record["chip"] == f"alerts/chip_{record['rank']}.png"
        assert len(record["text"].splitlines()) <= 8
        assert "candidate for review" in record["text"]
    assert document == original


@pytest.mark.parametrize("level,expected", [("HIGH", 2), ("medium", 4), ("LOW", 5)])
def test_minimum_level(level, expected):
    assert len(alerts.build_records(risk_document(), SCENE, level)) == expected


def test_golden_dark_alert():
    record = alerts.build_records(risk_document(), SCENE)[1]
    assert record["text"] == (FIXTURE / "dark.md").read_text()


@pytest.mark.parametrize("value,latitude,expected", [
    (28.25, False, "028°15.00′E"), (-28.25, False, "028°15.00′W"),
    (43.5, True, "43°30.00′N"), (-43.5, True, "43°30.00′S"),
    (28.9999999, False, "029°00.00′E"), (0, True, "00°00.00′N"),
    (180, False, "180°00.00′E"), (-90, True, "90°00.00′S"),
])
def test_degrees_minutes(value, latitude, expected):
    assert alerts.degrees_minutes(value, latitude) == expected


@pytest.mark.parametrize("value,latitude", [(181, False), (91, True), (float("nan"), False), (True, True)])
def test_invalid_coordinates(value, latitude):
    with pytest.raises(ValueError, match="coordinate"):
        alerts.degrees_minutes(value, latitude)


def test_sofia_summer_and_unknown_provenance():
    record = alerts.build_records(risk_document(), SCENE)[-1]
    record["acquisition_time"] = "2026-06-27T12:00:00Z"
    text = alerts.draft_text(record, 3500)
    assert "2026-06-27 15:00:00 EEST (Sofia)" in text
    assert "No AIS within 3.5 km" in text
    assert "length unknown" in text
    assert "infrastructure distance unavailable" in text
    assert "detector not recorded; AIS source: not recorded" in text


def test_ais_position_is_not_claimed_as_radar():
    record = alerts.build_records(risk_document(), SCENE)[2]
    assert "Position (AIS; radar unconfirmed)" in record["text"]
    assert "no radar match at AIS position" in record["text"]
    assert "AIS/radar position disagreement" in record["text"]
    assert "fixture AIS" in alerts.build_records(risk_document(), SCENE)[0]["text"]


def test_ties_use_id_and_radar_length_precedes_ais():
    document = risk_document()
    other = deepcopy(document["features"][2])
    other["id"] = "aaa"
    other["properties"]["length_m"] = 60
    document["features"].append(other)
    records = alerts.build_records(document, SCENE)
    assert records[0]["id"] == "aaa"
    assert records[0]["length_m"] == 60


@pytest.mark.parametrize("change", ["scene", "time", "duplicate", "level", "points", "reasons", "category"])
def test_reject_invalid_risk(change):
    document = risk_document()
    props = document["features"][0]["properties"]
    if change == "scene":
        document["scene_id"] = SCENE.replace("S1A", "S1B")
    elif change == "time":
        props["acquisition_time"] = "2026-11-27T13:00:00Z"
    elif change == "duplicate":
        document["features"].append(deepcopy(document["features"][0]))
    else:
        props[change] = {"level": "urgent", "points": -1, "reasons": "two\nlines", "category": "ignored"}[change]
    with pytest.raises(ValueError):
        alerts.build_records(document, SCENE)


def test_empty_records_and_invalid_minimum():
    document = risk_document()
    document["features"] = []
    assert alerts.build_records(document, SCENE) == []
    with pytest.raises(ValueError, match="min-level"):
        alerts.build_records(document, SCENE, "URGENT")


@pytest.fixture
def raster_file(tmp_path):
    fixture = json.loads((FIXTURE / "raster.json").read_text())
    lon, lat = fixture["centre"]
    dx = fixture["pixel_size_m"] / (fixture["equatorial_metres_per_degree"] * math.cos(math.radians(lat)))
    dy = fixture["pixel_size_m"] / fixture["latitude_metres_per_degree"]
    width, height = fixture["width"], fixture["height"]
    transform = from_origin(lon - width / 2 * dx, lat + height / 2 * dy, dx, dy)
    path = tmp_path / "sigma0.tif"
    with rasterio.open(path, "w", driver="GTiff", width=width, height=height, count=2,
                       dtype="float32", crs="EPSG:4326", transform=transform, nodata=float("nan")) as target:
        target.write(np.full((height, width), fixture["vv_linear"], dtype="float32"), 1)
        target.write(np.full((height, width), fixture["vh_linear"], dtype="float32"), 2)
        target.update_tags(**alerts.scene_metadata(SCENE), units="linear sigma0")
    return path


def test_chip_ground_bounds_pixels_annotations_and_provenance(raster_file, tmp_path):
    record = alerts.build_records(risk_document(), SCENE)[1]
    path = tmp_path / "chip.png"
    settings = alerts.load_config()["alerts"]
    with rasterio.open(raster_file) as source:
        details = alerts.write_chip(path, source, record, settings)
    west, south, east, north = details["bounds_wgs84"]
    # WGS84 local distances around 43 N: longitude ~81.54 km/degree,
    # latitude ~111.09 km/degree. Independent rounded hand calculations.
    assert (east - west) * 81540 == pytest.approx(1000, abs=1)
    assert (north - south) * 111090 == pytest.approx(1000, abs=1)
    assert (west + east) / 2 == pytest.approx(28, abs=1e-8)
    assert (south + north) / 2 == pytest.approx(43, abs=1e-8)
    assert details["source_window"]["width"] == pytest.approx(100, abs=1)
    assert details["source_window"]["height"] == pytest.approx(100, abs=1)
    assert details["valid_fraction"] == 1
    x0, y0, x1, y1 = details["scale_bar_pixels"]
    assert (x1 - x0) / settings["chip_size_px"] * 1000 == pytest.approx(200, abs=.1)
    assert y0 == y1
    with Image.open(path) as image:
        assert image.size == (384, 384)
        assert image.getpixel((100, 180)) == (51, 51, 51)  # -20 dB VV, not VH.
        left, top, right, bottom = details["marker_box_pixels"]
        assert image.getpixel((int(left), int(top))) == (255, 204, 0)
        assert (right - left) / 384 * 1000 == pytest.approx(100, abs=.1)
        assert image.getpixel((int((x0 + x1) / 2), int(y0))) == (255, 255, 255)
        assert image.info["scene_id"] == SCENE
        assert image.info["product_name"] == SCENE
        assert image.info["acquisition_time"] == "2026-11-27T12:00:00+00:00"
        assert json.loads(image.info["chip"]) == details


@pytest.mark.parametrize("position,coverage", [("edge", .5), ("outside", 0)])
def test_chip_edge_padding_and_outside_data(raster_file, tmp_path, position, coverage):
    record = alerts.build_records(risk_document(), SCENE)[1]
    with rasterio.open(raster_file) as source:
        record["lon"] = source.bounds.left if position == "edge" else source.bounds.left - .1
        details = alerts.write_chip(tmp_path / "chip.png", source, record, alerts.load_config()["alerts"])
    assert details["valid_fraction"] == pytest.approx(coverage, abs=.01)
    with Image.open(tmp_path / "chip.png") as image:
        assert image.getpixel((20, 180)) == (0, 0, 0)
        if position == "edge":
            assert image.getpixel((300, 180)) == (51, 51, 51)


def test_chip_only_reads_bounded_vv_window(raster_file, tmp_path):
    calls = []
    with rasterio.open(raster_file) as source:
        class Guarded:
            def __getattr__(self, key):
                return getattr(source, key)

            def read(self, *args, **kwargs):
                assert args == (1,)
                assert kwargs["window"].width < 101
                assert kwargs["window"].height < 101
                assert kwargs["out_shape"] == (384, 384)
                calls.append(kwargs)
                return source.read(*args, **kwargs)

        alerts.write_chip(tmp_path / "chip.png", Guarded(), alerts.build_records(risk_document(), SCENE)[1],
                          alerts.load_config()["alerts"])
    assert len(calls) == 1


@pytest.mark.parametrize("key,value", [("chip_size_px", 0), ("chip_size_px", 10000),
    ("scale_bar_m", 1001), ("marker_box_m", -1), ("gdal_cache_mb", 1.5),
    ("vv_db_range", [-10, -20]), ("chip_size_m", float("nan"))])
def test_chip_settings_validation(tmp_path, key, value):
    config = alerts.load_config()
    config["alerts"][key] = value
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError):
        alerts.load_config(path)


@pytest.fixture
def scene_files(tmp_path, raster_file):
    run = tmp_path / "runs" / SCENE
    run.mkdir(parents=True)
    shutil.copyfile(FIXTURE / "risk.geojson", run / "risk.geojson")
    shutil.copyfile(raster_file, run / "sigma0.tif")
    return tmp_path, run


def cli(data, *extra):
    return subprocess.run([sys.executable, "-B", "-m", "maris.alerts", "--scene", SCENE, *extra],
                          env=dict(os.environ, MARIS_DATA=str(data)), capture_output=True, text=True)


def hashes(run):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in run.iterdir() if p.is_file()}


def test_cli_all_artifacts_summary_and_unchanged_inputs(scene_files):
    data, run = scene_files
    before = hashes(run)
    result = cli(data)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary == json.loads((run / "alerts.summary.json").read_text())
    assert summary == json.loads((run / "alerts/alerts.summary.json").read_text())
    assert summary["count"] == 4
    assert summary["input_count"] == 5
    assert summary["counts_by_level"] == {"low": 0, "medium": 2, "high": 2}
    assert summary["input_counts_by_level"] == {"low": 1, "medium": 2, "high": 2}
    assert summary["thresholds"]["min_level"] == "MEDIUM"
    assert summary["thresholds"]["chip_size_m"] == 1000
    assert summary["runtime_seconds"] >= 0
    assert [Path(p).name for p in summary["input_files"]] == ["risk.geojson", "sigma0.tif"]
    assert summary["scene_id"] == summary["product_name"] == SCENE
    assert set(summary["output_files"]) == {str(p.relative_to(run)) for p in run.rglob("*")
                                            if p.is_file() and p.name not in before}
    assert len(summary["output_files"]) == 11
    records = json.loads((run / "alerts/alerts.json").read_text())
    assert [r["id"] for r in records] == ["matched-1", "dark-1", "spoof-1", "dark-unknown"]
    for record in records:
        assert (run / record["alert"]).read_text() == record["text"]
        with Image.open(run / record["chip"]) as image:
            assert image.info["ship_id"] == record["id"]
            assert image.info["scene_id"] == SCENE
            assert image.info["acquisition_time"] == record["acquisition_time"]
            assert json.loads(image.info["chip"]) == record["chip_details"]
    assert (run / "alerts/alert_2.md").read_text() == (FIXTURE / "dark.md").read_text()
    assert {name: hashes(run)[name] for name in before} == before
    assert not list(run.glob(".alerts-*"))


def test_existing_app_displays_generated_draft(scene_files):
    from maris.app_data import load_scene, ship_details

    data, run = scene_files
    alerts.alerts(SCENE, data)
    loaded = load_scene(data, SCENE)
    assert loaded["summaries"]["alerts"]["count"] == 4
    detail = ship_details(data, SCENE, risk_document()["features"][0])
    assert detail["alerts"] == [(FIXTURE / "dark.md").read_text()]


def test_cli_minimum_level(scene_files):
    data, run = scene_files
    result = cli(data, "--min-level", "HIGH")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["count"] == 2
    assert len(list((run / "alerts").glob("chip_*.png"))) == 2


@pytest.mark.parametrize("empty_input", [True, False])
def test_empty_cli_needs_no_raster(scene_files, empty_input):
    data, run = scene_files
    document = risk_document()
    document["features"] = [] if empty_input else [document["features"][3]]
    (run / "risk.geojson").write_text(json.dumps(document))
    (run / "sigma0.tif").unlink()
    result = cli(data)
    assert result.returncode == 0, result.stderr
    assert "No ships at or above MEDIUM; wrote empty alerts.json." in result.stdout
    summary = json.loads(result.stdout)
    assert summary["count"] == 0
    assert summary["counts_by_level"] == {"low": 0, "medium": 0, "high": 0}
    assert json.loads((run / "alerts/alerts.json").read_text()) == []
    assert set(p.name for p in (run / "alerts").iterdir()) == {"alerts.json", "alerts.summary.json"}


@pytest.mark.parametrize("existing", ["directory", "file", "symlink", "broken_symlink", "summary"])
def test_refuses_existing_outputs_without_touching_them(scene_files, existing):
    data, run = scene_files
    target = run / "alerts"
    if existing == "directory":
        target.mkdir()
    elif existing == "file":
        target.write_text("keep")
    elif existing in {"symlink", "broken_symlink"}:
        target.symlink_to(run / ("risk.geojson" if existing == "symlink" else "absent"))
    else:
        (run / "alerts.summary.json").write_text("keep")
    before = {p: (p.lstat().st_ino, p.lstat().st_size) for p in run.iterdir()}
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        alerts.alerts(SCENE, data)
    assert before == {p: (p.lstat().st_ino, p.lstat().st_size) for p in run.iterdir()}


@pytest.mark.parametrize("problem", ["missing_risk", "wrong_scene", "wrong_time", "missing_raster",
                                      "raster_scene", "raster_time", "raster_units", "raster_tags"])
def test_invalid_inputs_publish_nothing(scene_files, problem):
    data, run = scene_files
    if problem == "missing_risk":
        (run / "risk.geojson").unlink()
    elif problem in {"wrong_scene", "wrong_time"}:
        document = risk_document()
        if problem == "wrong_scene":
            document["scene_id"] = SCENE.replace("S1A", "S1B")
        else:
            document["features"][1]["properties"]["acquisition_time"] = "2026-11-28T12:00:00Z"
        (run / "risk.geojson").write_text(json.dumps(document))
    elif problem == "missing_raster":
        (run / "sigma0.tif").unlink()
    else:
        with rasterio.open(run / "sigma0.tif", "r+") as source:
            if problem == "raster_scene":
                source.update_tags(scene_id=SCENE.replace("S1A", "S1B"))
            elif problem == "raster_time":
                source.update_tags(acquisition_time="2026-11-28T12:00:00Z")
            elif problem == "raster_units":
                source.update_tags(units="dB")
            else:
                source.update_tags(scene_id="", acquisition_time="")
    with pytest.raises((ValueError, OSError, rasterio.errors.RasterioError)):
        alerts.alerts(SCENE, data)
    assert not (run / "alerts").exists()
    assert not (run / "alerts.summary.json").exists()
    assert not list(run.glob(".alerts-*"))


def test_chip_failure_rolls_back(scene_files, monkeypatch):
    data, run = scene_files
    original = alerts.write_chip
    calls = []

    def fail_second(*args):
        calls.append(args)
        if len(calls) == 2:
            raise OSError("fixture write failure")
        return original(*args)

    monkeypatch.setattr(alerts, "write_chip", fail_second)
    with pytest.raises(OSError, match="fixture write failure"):
        alerts.alerts(SCENE, data)
    assert not (run / "alerts").exists()
    assert not list(run.glob(".alerts-*"))


@pytest.mark.parametrize("race", ["directory", "root_summary", "link_failure"])
def test_publication_failure_preserves_concurrent_files(scene_files, monkeypatch, race):
    data, run = scene_files
    original_link, original_publish = alerts.os.link, alerts.publish
    calls = []

    def race_publish(stage, directory):
        if race == "directory":
            (run / "alerts").mkdir()
            (run / "alerts/keep").write_text("concurrent")
        elif race == "root_summary":
            (run / "alerts.summary.json").write_text("concurrent")
        return original_publish(stage, directory)

    def fail_link(*args):
        calls.append(args)
        if race == "link_failure" and len(calls) == 2:
            raise OSError("fixture link failure")
        return original_link(*args)

    monkeypatch.setattr(alerts, "publish", race_publish)
    monkeypatch.setattr(alerts.os, "link", fail_link)
    with pytest.raises(OSError):
        alerts.alerts(SCENE, data)
    if race == "directory":
        assert (run / "alerts/keep").read_text() == "concurrent"
        assert len(list((run / "alerts").iterdir())) == 1
    else:
        assert not (run / "alerts").exists()
    if race == "root_summary":
        assert (run / "alerts.summary.json").read_text() == "concurrent"
    else:
        assert not (run / "alerts.summary.json").exists()
    assert not list(run.glob(".alerts-*"))


def test_cli_missing_environment_and_bad_scene(tmp_path):
    environment = dict(os.environ)
    environment.pop("MARIS_DATA", None)
    result = subprocess.run([sys.executable, "-B", "-m", "maris.alerts", "--scene", SCENE],
                            env=environment, capture_output=True, text=True)
    assert result.returncode == 1
    assert "set MARIS_DATA" in result.stderr
    assert "Traceback" not in result.stderr
    with pytest.raises(ValueError, match="official"):
        alerts.alerts("../../bad", tmp_path)


def test_configured_radius_and_cache_used(scene_files, monkeypatch, tmp_path):
    data, run = scene_files
    config = alerts.load_config()
    config["match"]["max_distance_m"] = 3000
    config["alerts"]["gdal_cache_mb"] = 16
    config_path = tmp_path / "custom.yaml"
    config_path.write_text(yaml.safe_dump(config))
    original_chip = alerts.write_chip
    caches = []

    def observe_cache(*args):
        from rasterio.env import get_gdal_config

        caches.append(get_gdal_config("GDAL_CACHEMAX"))
        return original_chip(*args)

    monkeypatch.setattr(alerts, "write_chip", observe_cache)
    summary = alerts.alerts(SCENE, data, config_path=config_path)
    assert caches == [16 * 1024**2] * 4
    assert "No AIS within 3 km" in (run / "alerts/alert_2.md").read_text()
    assert summary["thresholds"]["ais_match_radius_m"] == 3000
