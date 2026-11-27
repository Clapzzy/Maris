import io
import json
from pathlib import Path
import subprocess
import sys

import pytest
import numpy as np
import rasterio
from rasterio.control import GroundControlPoint
import yaml

from maris import grd


FIXTURES = Path(__file__).parent / "fixtures" / "grd"
SCENE = json.loads((FIXTURES / "scene.json").read_text())
PREFIX = SCENE["s3_path"].removeprefix("/eodata/") + "/"


class FakeS3:
    def __init__(self, objects):
        self.objects = objects
        self.gets = []
        self.lists = 0

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, **kwargs):
        self.lists += 1
        assert kwargs == {"Bucket": "eodata", "Prefix": PREFIX}
        items = [{"Key": PREFIX + k, "Size": len(v)} for k, v in self.objects.items()]
        yield {"Contents": items[:2]}
        yield {"Contents": items[2:]}

    def get_object(self, **kwargs):
        assert kwargs["Bucket"] == "eodata"
        relative = kwargs["Key"][len(PREFIX):]
        self.gets.append(relative)
        return {"Body": io.BytesIO(self.objects[relative])}


def test_scene_identity(tmp_path):
    catalogue = tmp_path / "scenes.json"
    catalogue.write_text(json.dumps([SCENE]))
    assert grd.load_scene(catalogue, SCENE["product_name"]) == (SCENE, PREFIX)
    bad = dict(SCENE, s3_path=SCENE["s3_path"].replace("/2026/", "/2025/"))
    catalogue.write_text(json.dumps([bad]))
    with pytest.raises(ValueError, match="S3Path"):
        grd.load_scene(catalogue, SCENE["product_name"])
    with pytest.raises(ValueError, match="official"):
        grd.load_scene(catalogue, "../elsewhere")


def test_download_only_required_components_and_reuse_cache(tmp_path):
    selected = {"measurement/vv.tiff": b"DN", "measurement/vh.tiff": b"DN2",
                "annotation/vv.xml": b"annotation", "annotation/calibration/vv.xml": b"LUT",
                "annotation/calibration/noise.xml": b"noise"}
    client = FakeS3(dict(selected, **{"manifest.safe": b"ignored", "preview/map.png": b"ignored",
                                    "annotation/other/skip.xml": b"ignored"}))
    files, count = grd.download_product(client, PREFIX, tmp_path, 2)
    assert set(files) == set(selected)
    assert count == sum(map(len, selected.values()))
    assert {k: p.read_bytes() for k, p in files.items()} == selected
    assert grd.download_product(client, PREFIX, tmp_path, 2)[1] == 0
    assert len(client.gets) == len(selected)
    files["measurement/vv.tiff"].write_bytes(b"incompatible")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        grd.download_product(client, PREFIX, tmp_path, 2)


def test_download_refuses_traversal_and_symlinks(tmp_path):
    with pytest.raises(ValueError, match="unsafe"):
        grd.product_objects(FakeS3({"measurement/../../outside.tiff": b"x"}), PREFIX)
    outside = tmp_path / "outside"
    outside.mkdir()
    product = tmp_path / "product"
    product.mkdir()
    (product / "measurement").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        grd.download_product(FakeS3({"measurement/vv.tiff": b"x"}), PREFIX, product, 2)
    assert not list(outside.iterdir())


def test_incomplete_download_does_not_publish(tmp_path):
    client = FakeS3({"measurement/vv.tiff": b"12345"})
    client.get_object = lambda **kwargs: {"Body": io.BytesIO(b"12")}
    with pytest.raises(ValueError, match="incomplete"):
        grd.download_product(client, PREFIX, tmp_path, 2)
    assert not list(tmp_path.rglob("*.tiff"))
    assert not list(tmp_path.rglob(".download-*"))


@pytest.fixture
def settings():
    values = yaml.safe_load((grd.ROOT / "config.yaml").read_text())["grd"]
    values["block_size"] = 64  # Multiple windows along both dimensions of the tiny fixture.
    return values


def make_measurement(path, multiplier=1):
    recipe = json.loads((FIXTURES / "image.json").read_text())
    dn = np.full((recipe["height"], recipe["width"]), recipe["default_dn"], dtype="uint16")
    for row, column, value in recipe["overrides"]:
        dn[row, column] = value
    gcps = [GroundControlPoint(row=r, col=c, x=x, y=y) for r, c, x, y in recipe["gcps"]]
    with rasterio.open(path, "w", driver="GTiff", height=200, width=300, count=1,
                       dtype="uint16", gcps=gcps, crs="EPSG:4326", nodata=0) as dst:
        dst.write(dn * multiplier, 1)
    return recipe


def test_recorded_cdse_lut_fields():
    lut = grd.Calibration(FIXTURES / "cdse-calibration-excerpt.xml")
    assert lut.polarisation == "VV"
    assert lut.lines.tolist() == [0, 668]
    assert lut.pixels[0].tolist() == [0, 40, 80]
    assert lut.interpolate([0, 334, 668], [0, 20, 80]) == pytest.approx(np.array([
        [630.0851, (630.0851 + 629.8234) / 2, 629.5621]] * 3))


def test_blockwise_calibration_hand_values_and_gcps(tmp_path, settings):
    measurement, output = tmp_path / "dn.tiff", tmp_path / "calibrated.tif"
    recipe = make_measurement(measurement)
    lut = grd.Calibration(FIXTURES / "calibration.xml")
    grd.calibrate_measurement(measurement, lut, output, settings, SCENE)
    with rasterio.open(output) as calibrated:
        values = calibrated.read(1)
        for row, column, expected in recipe["hand_sigma0"]:
            assert values[row, column] == pytest.approx(expected)
        assert np.isnan(values[199, 299])
        assert calibrated.dtypes == ("float32",)
        gcps, crs = calibrated.gcps
        assert crs.to_epsg() == 4326
        assert [(g.row, g.col, g.x, g.y) for g in gcps] == [tuple(v) for v in recipe["gcps"]]
        assert calibrated.tags()["acquisition_time"] == SCENE["start_time"]


def test_warp_corners_band_order_and_linear_units(tmp_path, settings):
    calibrated = {}
    for polarisation, multiplier in (("VH", 2), ("VV", 1)):
        source, target = tmp_path / f"{polarisation}.tiff", tmp_path / f"{polarisation}.tif"
        recipe = make_measurement(source, multiplier)
        grd.calibrate_measurement(source, grd.Calibration(FIXTURES / "calibration.xml"), target, settings, SCENE)
        calibrated[polarisation] = target
    output = tmp_path / "sigma0.tif"
    grd.warp_measurements(calibrated, output, settings, SCENE)
    with rasterio.open(output) as dst:
        assert dst.crs.to_epsg() == 4326
        assert dst.descriptions == ("VV", "VH")
        assert np.isnan(dst.nodata)
        assert list(dst.bounds) == pytest.approx(recipe["bounds"], abs=max(dst.res))
        assert dst.res[1] * 111320 == pytest.approx(10)
        assert dst.res[0] * 111320 * np.cos(np.deg2rad(42.99)) == pytest.approx(10)
        vv, vh = dst.read()
        valid = np.isfinite(vv) & np.isfinite(vh)
        assert valid.sum() > vv.size * 0.95
        assert vh[valid] == pytest.approx(4 * vv[valid])
        assert dst.tags()["units"] == "linear sigma0"


def test_reject_lut_outside_measurement_and_bad_vectors(tmp_path):
    lut = grd.Calibration(FIXTURES / "calibration.xml")
    with pytest.raises(ValueError, match="cover"):
        lut.validate_extent(201, 300)
    with pytest.raises(ValueError, match="outside"):
        lut.interpolate([0], [300])
    broken = tmp_path / "broken.xml"
    broken.write_text((FIXTURES / "calibration.xml").read_text().replace("2 5 7.98", "0 5 7.98"))
    with pytest.raises(ValueError, match="positive"):
        grd.Calibration(broken)


def fixture_product(tmp_path):
    objects = {}
    for polarisation, multiplier in (("VV", 1), ("VH", 2)):
        stem = f"s1c-iw-grd-{polarisation.lower()}-fixture"
        source = tmp_path / f"{stem}.tiff"
        make_measurement(source, multiplier)
        objects[f"measurement/{stem}.tiff"] = source.read_bytes()
        objects[f"annotation/{stem}.xml"] = (
            '<product><adsHeader><polarisation>' + polarisation + '</polarisation>'
            '<startTime>2026-11-20T03:47:29.259437</startTime></adsHeader></product>').encode()
        objects[f"annotation/calibration/calibration-{stem}.xml"] = (
            (FIXTURES / "calibration.xml").read_text().replace("VV", polarisation).encode())
    objects["annotation/calibration/noise-vv.xml"] = b"<noise/>"
    objects["preview/ignored.png"] = b"not downloaded"
    catalogue = tmp_path / "scenes.json"
    catalogue.write_text(json.dumps([SCENE]))
    return FakeS3(objects), catalogue


def test_cli_offline_outputs_memory_and_cleanup_in_fresh_process(tmp_path):
    # A fresh interpreter makes the fixture's RSS measurement independent of pytest's history.
    program = '''
import json, os, runpy, sys
from pathlib import Path
ns = runpy.run_path("tests/test_grd.py")
root = Path(sys.argv[1])
client, catalogue = ns["fixture_product"](root)
os.environ["MARIS_DATA"] = str(root / "data")
result = ns["grd"].main(["--scene", ns["SCENE"]["product_name"], "--catalogue", str(catalogue),
                          "--workdir", str(root / "raw"), "--delete-raw"], client=client)
assert result == 0
assert len(client.gets) == 7
'''
    result = subprocess.run([sys.executable, "-c", program, str(tmp_path)], cwd=grd.ROOT,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    run_dir = tmp_path / "data" / "runs" / SCENE["product_name"]
    summary = json.loads((run_dir / "grd.summary.json").read_text())
    assert summary["product_name"] == SCENE["product_name"]
    assert summary["acquisition_time"] == SCENE["start_time"]
    assert summary["bytes_downloaded"] == summary["raw_bytes"] > 240_000
    assert summary["output_size_bytes"] == (run_dir / "sigma0.tif").stat().st_size
    assert summary["counts"] == {"measurements": 2, "bands": 2, "components": 7}
    assert 0 < summary["peak_memory_mib"] < 16 * 1024
    assert "process lifetime" in summary["peak_memory_method"]
    assert summary["runtime_seconds"] > 0
    assert set(summary["outputs"]) == {p.name for p in run_dir.iterdir()}
    assert summary["grid"]["crs"] == "EPSG:4326"
    assert summary["delete_raw_requested"] is True
    assert not [p for p in (tmp_path / "raw").rglob("*") if p.is_file()]
    assert all(summary["quicklook_valid_samples"][pol] > 0 for pol in ("VV", "VH"))
    assert (run_dir / "grd.png").stat().st_size < 500_000
    with rasterio.open(run_dir / "sigma0.tif") as output:
        assert output.tags()["product_name"] == SCENE["product_name"]
        assert output.tags()["acquisition_time"] == SCENE["start_time"]
        assert output.descriptions == ("VV", "VH")
    from PIL import Image
    with Image.open(run_dir / "grd.png") as picture:
        assert picture.info["Title"] == SCENE["product_name"]
        assert SCENE["start_time"] in picture.info["Description"]


def test_failure_preserves_raw_then_cache_retry_and_no_overwrites(tmp_path, monkeypatch):
    client, catalogue = fixture_product(tmp_path)
    data_dir, workdir = tmp_path / "data", tmp_path / "raw"
    original = grd.quicklook

    def fail(*args):
        raise RuntimeError("fixture rendering failure")

    monkeypatch.setattr(grd, "quicklook", fail)
    with pytest.raises(RuntimeError, match="fixture rendering failure"):
        grd.run(SCENE["product_name"], catalogue, data_dir, workdir, grd.ROOT / "config.yaml",
                delete_raw=True, client=client)
    run_dir = data_dir / "runs" / SCENE["product_name"]
    assert not list(run_dir.iterdir())
    assert len(list(workdir.rglob("*.tiff"))) == 2
    assert not list(workdir.rglob(".grd-calibrated-*"))
    unrelated = workdir / SCENE["product_name"] / "keep.txt"
    unrelated.write_text("another step's data")
    monkeypatch.setattr(grd, "quicklook", original)
    summary = grd.run(SCENE["product_name"], catalogue, data_dir, workdir, grd.ROOT / "config.yaml",
                      delete_raw=True, client=client)
    assert summary["bytes_downloaded"] == 0
    assert len(client.gets) == 7
    assert unrelated.read_text() == "another step's data"
    snapshot = {p.name: p.read_bytes() for p in run_dir.iterdir()}
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        grd.run(SCENE["product_name"], catalogue, data_dir, workdir, grd.ROOT / "config.yaml", client=client)
    assert snapshot == {p.name: p.read_bytes() for p in run_dir.iterdir()}
    assert client.lists == 2


@pytest.mark.parametrize("problem", ["missing_vh", "wrong_time", "wrong_polarisation", "missing_gcps"])
def test_incomplete_or_mislabelled_product_does_not_publish(tmp_path, problem):
    client, catalogue = fixture_product(tmp_path)
    if problem == "missing_vh":
        client.objects = {k: v for k, v in client.objects.items() if "-vh-" not in k}
    elif problem == "wrong_time":
        key = "annotation/s1c-iw-grd-vv-fixture.xml"
        client.objects[key] = client.objects[key].replace(b"03:47:29", b"03:48:29")
    elif problem == "wrong_polarisation":
        key = "annotation/calibration/calibration-s1c-iw-grd-vh-fixture.xml"
        client.objects[key] = client.objects[key].replace(b"VH", b"VV")
    else:
        source = tmp_path / "no-gcps.tiff"
        from rasterio.transform import from_origin
        with rasterio.open(source, "w", driver="GTiff", width=300, height=200, count=1,
                           dtype="uint16", transform=from_origin(28, 43, 0.0001, 0.0001)) as dst:
            dst.write(np.ones((200, 300), dtype="uint16"), 1)
        client.objects["measurement/s1c-iw-grd-vv-fixture.tiff"] = source.read_bytes()
    with pytest.raises(ValueError):
        grd.run(SCENE["product_name"], catalogue, tmp_path / "data", tmp_path / "raw",
                grd.ROOT / "config.yaml", delete_raw=True, client=client)
    assert not list((tmp_path / "data" / "runs" / SCENE["product_name"]).iterdir())
    assert list((tmp_path / "raw").rglob("*.tiff"))


def test_existing_lock_prevents_network_and_settings_reject_invalid_block(tmp_path):
    client, catalogue = fixture_product(tmp_path)
    run_dir = tmp_path / "data" / "runs" / SCENE["product_name"]
    run_dir.mkdir(parents=True)
    (run_dir / ".grd.lock").touch()
    with pytest.raises(FileExistsError):
        grd.run(SCENE["product_name"], catalogue, tmp_path / "data", tmp_path / "raw",
                grd.ROOT / "config.yaml", client=client)
    assert client.lists == 0
    assert (run_dir / ".grd.lock").exists()
    config = yaml.safe_load((grd.ROOT / "config.yaml").read_text())
    config["grd"]["block_size"] = 63
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match="multiple of 16"):
        grd.load_settings(path)


def test_cli_help():
    result = subprocess.run([sys.executable, "-m", "maris.grd", "--help"],
                            cwd=grd.ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0
    assert "--delete-raw" in result.stdout
    assert "--scene" in result.stdout
