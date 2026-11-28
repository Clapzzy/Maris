import io
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest
import numpy as np
import rasterio
from rasterio.control import GroundControlPoint
import yaml

from maris import grd


FIXTURES = Path(__file__).parent / "fixtures" / "grd"
SCENE = json.loads((FIXTURES / "scene.json").read_text())
SCENE["product_name"] = SCENE["product_name"].removesuffix(".SAFE")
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
    assert grd.load_scene(catalogue, SCENE["product_name"] + ".SAFE") == (SCENE, PREFIX)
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
    values["noise_max_nesz_db"] = 20  # Arithmetic fixture A≈2 is deliberately outside physical NESZ units.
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
        # The offline CLI needs physically plausible noise/A². Hand-value tests
        # above continue using the original A; scaling here does not change noise/DN².
        calibration = ET.fromstring((FIXTURES / "calibration.xml").read_text().replace("VV", polarisation))
        for node in calibration.findall(".//sigmaNought"):
            node.text = " ".join(str(float(value) * 1000) for value in node.text.split())
        objects[f"annotation/calibration/calibration-{stem}.xml"] = ET.tostring(calibration)

        objects[f"annotation/calibration/noise-{stem}.xml"] = (
            (FIXTURES / "noise.xml").read_text().replace("VV", polarisation).encode())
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
assert len(client.gets) == 8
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
    assert summary["counts"] == {"measurements": 2, "bands": 2, "components": 8}
    assert 0 < summary["peak_memory_mib"] < 16 * 1024
    assert "process lifetime" in summary["peak_memory_method"]
    assert summary["runtime_seconds"] > 0
    assert set(summary["outputs"]) == {p.name for p in run_dir.iterdir()}
    assert summary["thermal_noise_removal"] == "applied"
    assert summary["grid"]["crs"] == "EPSG:4326"
    assert summary["delete_raw_requested"] is True
    assert not [p for p in (tmp_path / "raw").rglob("*") if p.is_file()]
    assert all(summary["quicklook_valid_samples"][pol] > 0 for pol in ("VV", "VH"))
    assert (run_dir / "grd.png").stat().st_size < 500_000
    with rasterio.open(run_dir / "sigma0.tif") as output:
        assert output.tags()["product_name"] == SCENE["product_name"]
        assert output.tags()["acquisition_time"] == SCENE["start_time"]
        assert output.descriptions == ("VV", "VH")
        assert output.tags()["thermal_noise_removal"] == "applied"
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
    unrelated = workdir / (SCENE["product_name"] + ".SAFE") / "keep.txt"
    unrelated.write_text("another step's data")
    monkeypatch.setattr(grd, "quicklook", original)
    summary = grd.run(SCENE["product_name"], catalogue, data_dir, workdir, grd.ROOT / "config.yaml",
                      delete_raw=True, client=client)
    assert summary["bytes_downloaded"] == 0
    assert len(client.gets) == 8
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


def test_noise_range_times_azimuth_and_power_subtraction(tmp_path, settings):
    noise = grd.Noise(FIXTURES / "noise.xml")
    # R=4+r/100+c/50; Z=1+r/100 left of c=150, 2+r/100 right.
    assert noise.interpolate([50, 150], [75, 225]) == pytest.approx(
        np.array([[9, 22.5], [17.5, 35]]))
    measurement, output = tmp_path / "dn.tiff", tmp_path / "sigma.tif"
    make_measurement(measurement)
    with rasterio.open(measurement, "r+") as dst:
        dst.write(np.array([[1]], dtype="uint16"), 1, window=rasterio.windows.Window(1, 0, 1, 1))
    grd.calibrate_measurement(measurement, grd.Calibration(FIXTURES / "calibration.xml"),
                              output, settings, SCENE, noise=noise)
    with rasterio.open(output) as dst:
        values = dst.read(1)
        assert values[0, 0] == pytest.approx(24)  # (100-4)/4
        assert values[50, 75] == pytest.approx(8.4375)  # (144-9)/16
        assert values[150, 225] == pytest.approx(541/64)  # (576-35)/64
        assert np.isnan(values[0, 1])  # Below-noise measurements carry a reason, never silent zero.
        assert np.isnan(values[199, 299])
        assert dst.tags()["thermal_noise_removal"] == "applied"


def test_legacy_range_only_noise_and_invalid_azimuth(tmp_path):
    xml = (FIXTURES / "noise.xml").read_text()
    legacy = tmp_path / "legacy.xml"
    legacy.write_text(xml[:xml.index('  <noiseAzimuthVectorList')] + '</noise>')
    legacy.write_text(legacy.read_text().replace('noiseRangeVector', 'noiseVector').replace('noiseRangeLut', 'noiseLut'))
    assert grd.Noise(legacy).interpolate([50], [75])[0, 0] == pytest.approx(6)
    bad = tmp_path / "bad.xml"
    bad.write_text(xml.replace('<firstRangeSample>150', '<firstRangeSample>149'))
    with pytest.raises(ValueError, match="overlap"):
        grd.Noise(bad).interpolate([50], [149, 150])
    bad.write_text(xml.replace('1 2.99', '-1 2.99'))
    with pytest.raises(ValueError, match="nonnegative"):
        grd.Noise(bad)


@pytest.mark.parametrize("problem", ["missing_noise", "noise_time", "noise_polarisation", "already_corrected"])
def test_noise_component_guards(tmp_path, problem):
    client, catalogue = fixture_product(tmp_path)
    stem = 's1c-iw-grd-vv-fixture'
    key = f'annotation/calibration/noise-{stem}.xml'
    if problem == "missing_noise":
        client.objects.pop(key, None)
    elif problem == "noise_time":
        client.objects[key] = client.objects[key].replace(b'03:47:29', b'03:48:29')
    elif problem == "noise_polarisation":
        client.objects[key] = client.objects[key].replace(b'VV', b'VH')
    else:
        key = f'annotation/{stem}.xml'
        client.objects[key] = client.objects[key].replace(b'</product>', b'<imageAnnotation><processingInformation><thermalNoiseCorrectionPerformed>true</thermalNoiseCorrectionPerformed></processingInformation></imageAnnotation></product>')
    with pytest.raises(ValueError):
        grd.run(SCENE["product_name"], catalogue, tmp_path / "data", tmp_path / "raw",
                grd.ROOT / "config.yaml", client=client)
    assert not list((tmp_path / "data" / "runs" / SCENE["product_name"]).iterdir())


def test_recorded_cdse_noise_fields():
    noise = grd.Noise(FIXTURES / "cdse-noise-excerpt.xml")
    assert noise.polarisation == "VV"
    # Bilinear range at r=10,c=20, times the exact azimuth factor at line 10.
    top = (1919.451 + 1885.182) / 2
    bottom = (1908.902 + 1874.865) / 2
    expected = (top + (bottom - top) * 10 / 668) * 1.106065
    assert noise.interpolate([10], [20])[0, 0] == pytest.approx(expected)


@pytest.mark.parametrize("block_size", [32, 64, 128])
def test_vv_column_continuity_and_exact_block_coverage(tmp_path, settings, block_size, monkeypatch):
    settings["block_size"] = block_size
    measurement, output = tmp_path / "dn.tiff", tmp_path / "sigma.tif"
    make_measurement(measurement)
    lut = grd.Calibration(FIXTURES / "calibration.xml")
    noise = grd.Noise(FIXTURES / "noise.xml")
    visits = np.zeros((200, 300), dtype=int)
    ranges = []
    open_raster = rasterio.open

    class TracedWriter:
        def __init__(self, writer):
            self.writer = writer

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.writer.__exit__(*args)

        def __getattr__(self, name):
            return getattr(self.writer, name)

        def write(self, values, band, *, window):
            self.writer.write(values, band, window=window)
            row, column = int(window.row_off), int(window.col_off)
            stop = row + int(window.height)
            visits[row:stop, column:column + int(window.width)] += 1
            ranges.append([row, stop])

    def traced_open(path, *args, **kwargs):
        dataset = open_raster(path, *args, **kwargs)
        return TracedWriter(dataset) if Path(path) == output and args == ("w",) else dataset

    # Count writes, not LUT probes: the plausibility check also interpolates
    # sparse annotation knots before any image blocks are processed.
    monkeypatch.setattr(grd.rasterio, "open", traced_open)
    processed = grd.calibrate_measurement(measurement, lut, output, settings, SCENE, noise=noise)
    assert processed == ranges  # One half-open row range per written 2-D block.
    assert np.all(visits == 1)  # Including partial last blocks in both dimensions.
    assert processed[-1] == [192 if block_size < 128 else 128, 200]
    with rasterio.open(output) as src:
        column = src.read(1)[:, 75]
    # Along this VV column, no DN overrides: A=3.5+r/100, R=5.5+r/100,
    # Z=1+r/100. Independent analytic curve crosses every block edge and r=100 LUT line.
    rows = np.arange(200)
    expected = (144 - (5.5 + rows / 100) * (1 + rows / 100)) / (3.5 + rows / 100)**2
    np.testing.assert_allclose(column, expected, rtol=1e-7)
    np.testing.assert_allclose(np.diff(column), np.diff(expected), atol=1e-6)


def test_summary_reports_actual_block_row_ranges(tmp_path):
    client, catalogue = fixture_product(tmp_path)
    config = yaml.safe_load((grd.ROOT / "config.yaml").read_text())
    config["grd"]["block_size"] = 64
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    summary = grd.run(SCENE["product_name"], catalogue, tmp_path / "data", tmp_path / "raw",
                      config_path, client=client)
    # 300 columns => five windows per row strip, 200 rows => four strips.
    expected = [[0, 64]] * 5 + [[64, 128]] * 5 + [[128, 192]] * 5 + [[192, 200]] * 5
    assert summary["block_row_ranges"] == {"VV": expected, "VH": expected}
    assert summary["block_row_ranges_convention"] == "zero-based [start, stop), one entry per written block in row-major order"
    path = tmp_path / "data" / "runs" / SCENE["product_name"] / "grd.summary.json"
    assert json.loads(path.read_text())["block_row_ranges"] == summary["block_row_ranges"]


def test_nonpositive_noise_residual_is_nan_with_reason_and_counts(tmp_path, settings):
    measurement, output = tmp_path / "dn.tiff", tmp_path / "sigma.tif"
    make_measurement(measurement)
    with rasterio.open(measurement, "r+") as dst:
        # Noise at (0,0)=4: 2²-4=0. At (0,1), 1²-4.02<0.
        dst.write(np.array([[2, 1]], dtype="uint16"), 1,
                  window=rasterio.windows.Window(0, 0, 2, 1))
    quality = {}
    grd.calibrate_measurement(measurement, grd.Calibration(FIXTURES / "calibration.xml"),
                              output, settings, SCENE, noise=grd.Noise(FIXTURES / "noise.xml"),
                              quality_counts=quality)
    with rasterio.open(output) as dst:
        values = dst.read(1)
        assert np.isnan(values[0, :2]).all()
        assert np.isnan(values[199, 299])  # Source nodata is counted separately.
        assert np.count_nonzero(values == 0) == 0
        assert values[50, 75] == pytest.approx(8.4375)
        assert dst.tags()["nonpositive_noise_residual"] == "NaN: DN^2 <= annotated noise power"
        assert int(dst.tags()["nonpositive_noise_residual_pixels"]) == 2
    assert quality == {"source_nodata_pixels": 1, "nonpositive_noise_residual_pixels": 2}


def test_nonpositive_policy_survives_warp_and_summary(tmp_path):
    client, catalogue = fixture_product(tmp_path)
    summary = grd.run(SCENE["product_name"], catalogue, tmp_path / "data", tmp_path / "raw",
                      grd.ROOT / "config.yaml", client=client)
    assert summary["nonpositive_noise_residual"] == "NaN: DN^2 <= annotated noise power"
    assert summary["calibration_quality"] == {
        pol: {"source_nodata_pixels": 1, "nonpositive_noise_residual_pixels": 0}
        for pol in ("VV", "VH")}
    path = tmp_path / "data/runs" / SCENE["product_name"] / "sigma0.tif"
    with rasterio.open(path) as dst:
        assert dst.tags()["nonpositive_noise_residual"] == summary["nonpositive_noise_residual"]
        assert "max(" not in dst.tags()["calibration"]


def test_noise_range_interpolation_isolated_at_swath_joins():
    noise = grd.Noise(FIXTURES / "swath-step-noise.xml")
    # IW1 R=100+c+r, Z=1+r/3; IW2 R=1e6; IW3 R=200.
    # Join values use only their own swath's samples, extrapolated one pixel.
    expected = np.array([[100, 109, 1e6, 1e6, 200, 200],
                         [206, 224, 1e6, 1e6, 200, 200]])
    assert noise.interpolate([0, 3], [0, 9, 10, 19, 20, 29]) == pytest.approx(expected)
    # An independent block restricted to one side must give the same values.
    assert noise.interpolate([3], [9])[0, 0] == pytest.approx(224)
    assert noise.interpolate([0], [20])[0, 0] == pytest.approx(200)


def implausible_noise_product(tmp_path):
    client, catalogue = fixture_product(tmp_path)
    for pol in ("VV", "VH"):
        stem = f"s1c-iw-grd-{pol.lower()}-fixture"
        measurement = tmp_path / f"{stem}.tiff"
        with rasterio.open(measurement, "r+") as dst:
            dn = np.full((200, 300), 100, dtype="uint16")
            dn[0, 1] = 1  # Valid measurement below the accepted IW1 noise.
            dn[-1, -1] = 0  # Source nodata.
            dst.write(dn, 1)
        client.objects[f"measurement/{stem}.tiff"] = measurement.read_bytes()
        # A=1000 => A²=1e6. Independent values: accepted noise 1000/1e6=-30dB;
        # anomalous IW2/IW3 noise = -10/0dB. Raw sigma0=100²/1e6=0.01.
        calibration = (FIXTURES / "calibration.xml").read_text().replace("VV", pol)
        root = ET.fromstring(calibration)
        for node in root.findall(".//sigmaNought"):
            node.text = "1000 1000 1000"
        client.objects[f"annotation/calibration/calibration-{stem}.xml"] = ET.tostring(root)
        noise = (FIXTURES / "implausible-noise.xml").read_text().replace("VV", pol)
        if pol == "VH":
            noise = noise.replace("1000000", "1000").replace("100000", "1000")
        client.objects[f"annotation/calibration/noise-{stem}.xml"] = noise.encode()
    return client, catalogue


def test_implausible_noise_retains_signal_and_reports_per_polarisation(tmp_path):
    client, catalogue = implausible_noise_product(tmp_path)
    summary = grd.run(SCENE["product_name"], catalogue, tmp_path / "data", tmp_path / "raw",
                      grd.ROOT / "config.yaml", client=client)
    assert summary["thermal_noise_removal"] == "partial"
    vv, vh = summary["noise_assessment"]["VV"], summary["noise_assessment"]["VH"]
    assert [x["swath"] for x in vv] == ["IW1", "IW2", "IW3"]
    assert [x["status"] for x in vv] == ["applied", "skipped", "skipped"]
    assert [x["max_noise_sigma0_db"] for x in vv] == pytest.approx([-30, -10, 0])
    assert [x["status"] for x in vh] == ["applied"] * 3
    assert vv[1]["bounds"] == [0, 199, 100, 199]
    assert vv[1]["reason"] == "annotated noise exceeds configured NESZ plausibility limit; retained DN^2/A^2"
    assert summary["settings"]["noise_max_nesz_db"] == -20
    for pol in ("VV", "VH"):
        assert summary["calibration_quality"][pol] == {
            "source_nodata_pixels": 1, "nonpositive_noise_residual_pixels": 1}
    path = tmp_path / "data/runs" / SCENE["product_name"] / "sigma0.tif"
    with rasterio.open(path) as dst:
        assert dst.tags()["thermal_noise_removal"] == "partial"
        assert dst.tags(1)["thermal_noise_removal"] == "partial"
        assert dst.tags(2)["thermal_noise_removal"] == "applied"
        assert json.loads(dst.tags(1)["noise_assessment"]) == vv
        assert np.count_nonzero(dst.read() == 0) == 0
    # Test measurement-space values independently of warp resampling.
    files = {k: tmp_path / "raw" / (SCENE["product_name"] + ".SAFE") / k for k in client.objects
             if not k.startswith("preview/")}
    measurement, lut, _, noise = grd.components(files)["VV"]
    output = tmp_path / "unwarped.tif"
    grd.calibrate_measurement(measurement, lut, output,
                              grd.load_settings(grd.ROOT / "config.yaml"), SCENE, noise=noise)
    with rasterio.open(output) as dst:
        values = dst.read(1)
        assert values[50, 50] == pytest.approx(0.009)
        assert values[50, 150] == pytest.approx(0.01)
        assert values[50, 250] == pytest.approx(0.01)
        assert np.isnan(values[0, 1])
        assert np.isnan(values[-1, -1])


def test_noise_limit_must_be_finite(tmp_path):
    config = yaml.safe_load((grd.ROOT / "config.yaml").read_text())
    config["grd"]["noise_max_nesz_db"] = float("inf")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match="noise_max_nesz_db"):
        grd.load_settings(path)
