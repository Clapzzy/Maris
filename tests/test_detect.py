import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from maris import cfar
from maris import detect
from maris.preprocess import scene_metadata, sigma0_to_rgb


FIXTURES = Path(__file__).parent / "fixtures" / "detect"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config():
    settings = yaml.safe_load((ROOT / "config.yaml").read_text())
    # Existing VV-only fixtures isolate VV math; dual-pol fixtures test agreement.
    settings["detect"]["require_vh_cfar"] = False
    return settings


@pytest.fixture
def planted_scene():
    fixture = json.loads((FIXTURES / "scene.json").read_text())
    rng = np.random.default_rng(fixture["seed"])
    power = rng.gamma(fixture["gamma_shape"], fixture["mean_power"] / fixture["gamma_shape"],
                      fixture["shape"]).astype("float32")
    sea = np.ones(power.shape, dtype=bool)
    sea[:, fixture["land_start_col"]:] = False
    for ship in fixture["ships"]:
        row, col, half = ship["row"], ship["col"], ship["length_px"] // 2
        if ship["axis"] == "horizontal":
            power[row, col-half:col+half+1] = fixture["ship_power"]
        else:
            power[row-half:row+half+1, col] = fixture["ship_power"]
    return power, sea, fixture


def test_hand_calculated_ring():
    fixture = json.loads((FIXTURES / "ring.json").read_text())
    power = np.array(fixture["power"], dtype=float)
    mean, std, count = cfar.ring_statistics(power, np.ones(power.shape, dtype=bool),
        fixture["guard_radius"], fixture["background_radius"])
    for index, key in [((1, 1), "centre"), ((0, 0), "corner")]:
        expected = fixture[key]
        assert count[index] == expected["count"]
        assert mean[index] == pytest.approx(expected["mean"])
        assert std[index] ** 2 == pytest.approx(expected["variance"])


def test_seeded_gamma_ships(planted_scene, config):
    power, sea, fixture = planted_scene
    actual = cfar.candidates(power, sea, config["detect"])
    expected = [ship for ship in fixture["ships"] if ship["sea"]]
    assert len(actual) == fixture["expected_count"]
    for result, ship in zip(actual, expected):
        assert result["pixel_row"] == pytest.approx(ship["row"], abs=1)
        assert result["pixel_col"] == pytest.approx(ship["col"], abs=1)
        assert result["length_m"] == pytest.approx(ship["length_px"] * 10, abs=10)
        assert result["pixel_count"] == ship["length_px"]


def test_guard_mask_threshold_confidence_and_small_blobs(config):
    power = np.ones((64, 64))
    sea = np.ones_like(power, dtype=bool)
    power[20, 20:23] = 100
    power[40, 40:42] = 100  # Two pixels are below minimum area.
    power[30:33, 50] = 100
    sea[:, 50:] = False
    power[3, 3:7] = [np.nan, np.inf, 0, -1]
    result = cfar.candidates(power, sea, config["detect"])
    assert len(result) == 1
    assert result[0]["pixel_row"] == 20
    assert result[0]["pixel_col"] == 21
    assert result[0]["length_m"] == 30
    assert result[0]["confidence"] == pytest.approx(20)  # 10 log10(100/1)
    # Land clutter must not inflate the sea background ring.
    power[:, 50:] = 1e6
    assert cfar.candidates(power, sea, config["detect"]) == result


def test_diagonal_connectivity_and_pixel_footprint_length(config):
    power = np.ones((64, 64))
    power[20, 20] = power[21, 21] = power[22, 22] = 100
    result = cfar.candidates(power, np.ones_like(power, dtype=bool), config["detect"])
    assert len(result) == 1
    assert result[0]["pixel_count"] == 3
    assert result[0]["length_m"] == pytest.approx(30 * np.sqrt(2))


def test_no_valid_background_or_shape_mismatch(config):
    power = np.ones((4, 4))
    assert cfar.candidates(power, power.astype(bool), config["detect"]) == []
    assert cfar.candidates(power, np.zeros_like(power, dtype=bool), config["detect"]) == []
    with pytest.raises(ValueError, match="matching two-dimensional"):
        cfar.candidates(power, np.ones((3, 3)), config["detect"])


@pytest.fixture
def scene_files(tmp_path, planted_scene, config):
    import rasterio
    from rasterio.transform import from_origin

    power, sea, fixture = planted_scene
    scene = fixture["scene_id"]
    run = tmp_path / "runs" / scene
    run.mkdir(parents=True)
    profile = dict(driver="GTiff", width=power.shape[1], height=power.shape[0],
                   crs="EPSG:4326", transform=from_origin(fixture["west"], fixture["north"],
                   fixture["pixel_degrees"], fixture["pixel_degrees"]))
    sigma = np.stack([power, power / 10])
    rgb, _ = sigma0_to_rgb(sigma, config["preprocess"])
    rgb[:, ~sea] = 0
    for name, values, nodata in [("sigma0.tif", sigma, float("nan")),
                                 ("prep.tif", rgb, None),
                                 ("mask.tif", sea[None].astype("uint8"), None)]:
        with rasterio.open(run / name, "w", **profile, count=values.shape[0],
                           dtype=str(values.dtype), nodata=nodata) as target:
            target.write(values)
            target.update_tags(**scene_metadata(scene))
    config["detect"]["tile_size_px"] = 64  # Exercise real CLI seams as well as pure CFAR.
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    return tmp_path, run, config_path, fixture, rgb


@pytest.mark.parametrize("field,value", [("tile_size_px", 0), ("tile_size_px", 1.5),
    ("gdal_cache_mb", 0), ("gdal_cache_mb", True), ("guard_radius_px", -1),
    ("background_radius_px", 5), ("pfa", 0), ("pfa", 1), ("pfa", float("nan")),
    ("min_looks", 0), ("max_looks", float("inf")), ("min_looks", 101),
    ("min_peak_contrast_db", -1), ("min_peak_contrast_db", float("nan")),
    ("min_blob_pixels", 0), ("min_background_pixels", 10000),
    ("pixel_size_m", -10), ("chip_size_px", 0), ("chip_size_px", 2.5),
    ("quicklook_max_px", 0), ("circle_radius_px", 0),
    ("quicklook_db_range", [0, -25]), ("quicklook_db_range", [0, float("inf")]),
    ("quicklook_db_range", [-25]),
    ("length_histogram_edges_m", [0, 50, 50])])
def test_detect_config_validation(tmp_path, config, field, value):
    config["detect"][field] = value
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError):
        detect.load_config(path)


def test_cli_outputs_and_preserves_inputs(scene_files):
    import hashlib
    import os
    import subprocess
    import sys
    from PIL import Image

    data, run, config_path, fixture, rgb = scene_files
    inputs = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in run.iterdir()}
    command = [sys.executable, "-B", "-m", "maris.detect", "--scene", fixture["scene_id"],
               "--method", "cfar", "--config", str(config_path)]
    result = subprocess.run(command, env=dict(os.environ, MARIS_DATA=str(data)),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    summary = json.loads((run / "detect.summary.json").read_text())
    assert json.loads(result.stdout) == summary
    assert summary["count"] == fixture["expected_count"]
    assert summary["length_histogram"]["counts"] == fixture["expected_length_histogram"]
    assert summary["length_histogram"]["underflow"] == summary["length_histogram"]["overflow"] == 0
    assert summary["thresholds"] == detect.load_config(config_path)["detect"]
    assert summary["sea_pixels"] == summary["valid_sea_pixels"] == 192 * 160
    assert summary["tile_halo_px"] == 15
    assert summary["memory_mode"] == "halo windows; live boundary components; bounded GDAL cache"
    assert summary["pixel_size_m"] == 10
    assert summary["runtime_seconds"] > 0
    assert 0 < summary["peak_memory_mib"] < 3 * 1024
    assert "process lifetime" in summary["peak_memory_method"]
    assert summary["input_files"] == [str(run / name) for name in ("sigma0.tif", "prep.tif", "mask.tif")]
    assert summary["output_files"] == list(detect.OUTPUTS)
    assert summary["scene_id"] == fixture["scene_id"]
    assert summary["acquisition_time"] == "2026-11-27T12:00:00+00:00"
    geojson = json.loads((run / "detect.geojson").read_text())
    assert geojson["type"] == "FeatureCollection"
    assert geojson["scene_id"] == fixture["scene_id"]
    assert len(geojson["features"]) == fixture["expected_count"]
    ships = [ship for ship in fixture["ships"] if ship["sea"]]
    for feature, ship in zip(geojson["features"], ships):
        props = feature["properties"]
        assert feature["geometry"]["type"] == "Point"
        lon = fixture["west"] + (ship["col"] + .5) * fixture["pixel_degrees"]
        lat = fixture["north"] - (ship["row"] + .5) * fixture["pixel_degrees"]
        assert feature["geometry"]["coordinates"] == pytest.approx([lon, lat])
        assert [props["lon"], props["lat"]] == pytest.approx([lon, lat])
        assert props["pixel_row"] == ship["row"]
        assert props["pixel_col"] == ship["col"]
        assert props["length_m"] == pytest.approx(ship["length_px"] * 10)
        assert props["method"] == "cfar"
        assert props["confidence_unit"] == "dB"
        assert props["scene_id"] == fixture["scene_id"]
        assert props["acquisition_time"] == summary["acquisition_time"]
        # Independent direct ring enumeration verifies linear-power confidence.
        power, sea, _ = _read_fixture_power(data, fixture)
        ratios = []
        for offset in range(-ship["length_px"] // 2 + 1, ship["length_px"] // 2 + 1):
            row = ship["row"] + (offset if ship["axis"] == "vertical" else 0)
            col = ship["col"] + (offset if ship["axis"] == "horizontal" else 0)
            ring = [float(power[y, x]) for y in range(max(0, row-15), min(power.shape[0], row+16))
                    for x in range(max(0, col-15), min(power.shape[1], col+16))
                    if sea[y, x] and (abs(y-row) > 5 or abs(x-col) > 5)]
            ratios.append(float(power[row, col]) / (sum(ring) / len(ring)))
        assert props["confidence"] == pytest.approx(10 * np.log10(max(ratios)), abs=1e-8)
        with Image.open(run / props["chip_path"]) as chip:
            assert chip.size == (64, 64)
            assert chip.info["scene_id"] == fixture["scene_id"]
            assert chip.info["acquisition_time"] == summary["acquisition_time"]
            expected = np.zeros((64, 64, 3), dtype="uint8")
            top, left = ship["row"] - 32, ship["col"] - 32
            y0, x0, y1, x1 = max(top, 0), max(left, 0), min(top+64, 192), min(left+64, 192)
            expected[y0-top:y1-top, x0-left:x1-left] = rgb[:, y0:y1, x0:x1].transpose(1, 2, 0)
            np.testing.assert_array_equal(np.array(chip), expected)
    assert len(list((run / "chips").glob("*.png"))) == fixture["expected_count"]
    with Image.open(run / "detect.png") as quicklook:
        assert quicklook.size == (192, 192)
        assert quicklook.info["scene_id"] == fixture["scene_id"]
        assert quicklook.info["acquisition_time"] == summary["acquisition_time"]
        image = np.array(quicklook)
        for ship in ships:
            region = image[max(0, ship["row"]-7):ship["row"]+8,
                           max(0, ship["col"]-7):ship["col"]+8]
            assert np.any(np.all(region == [255, 0, 0], axis=2))
    for name, digest in inputs.items():
        assert hashlib.sha256((run / name).read_bytes()).hexdigest() == digest
    before = {str(path.relative_to(run)): path.read_bytes() for path in run.rglob("*") if path.is_file()}
    repeat = subprocess.run(command, env=dict(os.environ, MARIS_DATA=str(data)),
                            capture_output=True, text=True, timeout=15)
    assert repeat.returncode == 1
    assert "refusing to overwrite" in repeat.stderr
    assert {str(path.relative_to(run)): path.read_bytes() for path in run.rglob("*") if path.is_file()} == before
    assert not list(run.glob(".detect-*"))


def _read_fixture_power(data, fixture):
    import rasterio
    run = data / "runs" / fixture["scene_id"]
    with rasterio.open(run / "sigma0.tif") as source, rasterio.open(run / "mask.tif") as mask:
        return source.read(1), mask.read(1).astype(bool), fixture


def test_empty_scene_and_downsampled_quicklook(scene_files, config):
    import rasterio
    from PIL import Image
    data, run, config_path, fixture, _ = scene_files
    with rasterio.open(run / "mask.tif", "r+") as mask:
        mask.write(np.zeros((192, 192), dtype="uint8"), 1)
    config["detect"]["quicklook_max_px"] = 96
    config_path.write_text(yaml.safe_dump(config))
    summary = detect.detect(fixture["scene_id"], data, config_path)
    assert summary["count"] == summary["sea_pixels"] == 0
    assert summary["length_histogram"]["counts"] == [0] * 6
    assert json.loads((run / "detect.geojson").read_text())["features"] == []
    assert list((run / "chips").iterdir()) == []
    with Image.open(run / "detect.png") as image:
        assert image.size == (96, 96)


@pytest.mark.parametrize("name,change", [("sigma0.tif", "scene"),
    ("prep.tif", "scene"), ("mask.tif", "scene"),
    ("prep.tif", "time"), ("mask.tif", "grid"), ("prep.tif", "grid"),
    ("mask.tif", "values")])
def test_bad_input_fails_before_outputs(scene_files, name, change):
    import rasterio
    from rasterio.transform import Affine
    data, run, config_path, fixture, _ = scene_files
    with rasterio.open(run / name, "r+") as source:
        if change == "scene":
            source.update_tags(scene_id=fixture["scene_id"].replace("S1A", "S1B"))
        elif change == "time":
            source.update_tags(acquisition_time="2026-11-28T12:00:00+00:00")
        elif change == "grid":
            source.transform = source.transform @ Affine.translation(1, 0)
        else:
            source.write(np.full(source.shape, 255, dtype="uint8"), 1)
    with pytest.raises(ValueError):
        detect.detect(fixture["scene_id"], data, config_path)
    assert sorted(path.name for path in run.iterdir()) == ["mask.tif", "prep.tif", "sigma0.tif"]


@pytest.mark.parametrize("name", detect.OUTPUTS)
def test_existing_output_refused(scene_files, name):
    data, run, config_path, fixture, _ = scene_files
    # Broken symlinks are also existing output names and must be preserved.
    (run / name).symlink_to("missing-target")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        detect.detect(fixture["scene_id"], data, config_path)
    assert (run / name).is_symlink()


def test_cli_defaults_data_dir(monkeypatch, capsys, tmp_path):
    from maris import scene_id

    monkeypatch.delenv("MARIS_DATA", raising=False)
    monkeypatch.setattr(scene_id, "ROOT", tmp_path)
    calls = []
    monkeypatch.setattr(detect, "detect", lambda *args: calls.append(args) or {})
    detect.main(["--scene", json.loads((FIXTURES / "scene.json").read_text())["scene_id"]])
    assert calls[0][1] == tmp_path / "data"
    assert f"MARIS_DATA={tmp_path / 'data'}" in capsys.readouterr().err


def test_publish_failure_removes_only_own_files(tmp_path, monkeypatch):
    stage, run = tmp_path / "stage", tmp_path / "run"
    stage.mkdir()
    run.mkdir()
    (stage / "chips").mkdir()
    (stage / "chips" / "ship.png").write_bytes(b"staged")
    (stage / "detect.geojson").write_text("staged")
    (stage / "detect.png").write_bytes(b"staged")
    # Simulate another publisher creating an output after the initial checks.
    (run / "detect.png").write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        detect.publish(stage, run)
    assert [path.name for path in run.iterdir()] == ["detect.png"]
    assert (run / "detect.png").read_bytes() == b"existing"


class ArrayRaster:
    """Small fixture reader with the same window convention as rasterio."""

    def __init__(self, values):
        self.values = values
        self.height, self.width = values.shape
        self.reads = []

    def read(self, band, *, window):
        assert band == 1
        self.reads.append(window)
        return self.values[window.toslices()]


@pytest.mark.parametrize("tile_size", [17, 32, 64])
def test_tiled_cfar_equals_whole_array(planted_scene, config, tile_size):
    power, sea, _ = planted_scene
    settings = dict(config["detect"], tile_size_px=tile_size)
    expected = cfar.candidates(power, sea, settings)
    actual, counts = cfar.tiled_candidates(ArrayRaster(power), ArrayRaster(sea), settings)
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected):
        assert got == pytest.approx(want, abs=1e-8)
    assert counts == dict(sea_pixels=int(sea.sum()), valid_sea_pixels=int(sea.sum()),
                          candidate_guards=dict(before=4, removed_by_vv_peak_floor=0,
                                                removed_by_vh_cfar=0, after=4))


@pytest.mark.parametrize("tile_size", [16, 32])
def test_tiled_blobs_merge_across_edges_corners_and_many_tiles(config, tile_size):
    fixture = json.loads((FIXTURES / "seams.json").read_text())
    power = np.full(fixture["shape"], fixture["background_power"], dtype="float32")
    for y0, x0, y1, x1 in fixture["segments"]:
        n = max(y1-y0, x1-x0) + 1
        power[np.linspace(y0, y1, n, dtype=int), np.linspace(x0, x1, n, dtype=int)] = fixture["ship_power"]
    sea = np.ones(power.shape, dtype="uint8")
    sea[80:, 100:] = 0
    power[90, 2:6] = [np.nan, np.inf, 0, -1]
    settings = dict(config["detect"], tile_size_px=tile_size, guard_radius_px=2,
                    background_radius_px=6, merge_distance_m=0,
                    merge_length_factor=0, merge_blob_dilation_m=0)
    # This fixture isolates 8-connectivity; close independent blobs must stay separate.
    expected = cfar.candidates(power, sea, settings)
    assert [v["pixel_count"] for v in expected] == fixture["expected_counts"]
    np.testing.assert_allclose([[v["pixel_row"], v["pixel_col"]] for v in expected],
                               fixture["expected_centres"])
    actual, counts = cfar.tiled_candidates(ArrayRaster(power), ArrayRaster(sea), settings)
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected):
        assert got == pytest.approx(want, abs=1e-8)
    assert counts["sea_pixels"] == int(sea.sum())
    assert counts["valid_sea_pixels"] == int(sea.sum()) - 4


def test_large_scene_never_reads_a_whole_band(scene_files, config, monkeypatch):
    import rasterio
    from rasterio.env import get_gdal_config

    data, run, config_path, fixture, _ = scene_files
    config["detect"].update(tile_size_px=64, gdal_cache_mb=128)
    config_path.write_text(yaml.safe_dump(config))
    original_open = rasterio.open
    reads = []

    class EnoughWindows(Exception):
        pass

    class LargeRaster:
        width, height, shape = 40000, 30000, (30000, 40000)

        def __init__(self, path):
            self.source = original_open(path)
            self.name = Path(path).name

        def __getattr__(self, key):
            return getattr(self.source, key)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def read(self, band, *, window=None, **kwargs):
            assert window is not None, f"whole-band read: {self.name}"
            assert window.width <= 94 and window.height <= 94  # 64 + two 15px halos.
            assert get_gdal_config("GDAL_CACHEMAX") == 128 * 1024**2
            reads.append((self.name, window))
            if len(reads) == 7:
                raise EnoughWindows
            return np.ones((int(window.height), int(window.width)),
                           dtype="float32" if self.name == "sigma0.tif" else "uint8")

    monkeypatch.setattr(rasterio, "open", LargeRaster)
    with pytest.raises(EnoughWindows):
        detect.detect(fixture["scene_id"], data, config_path)
    assert [name for name, _ in reads[:6]] == ["sigma0.tif", "mask.tif"] * 3
    assert reads[2][1].col_off > 0  # We traversed successive windows.
    assert sorted(p.name for p in run.iterdir()) == ["mask.tif", "prep.tif", "sigma0.tif"]


def test_bad_mask_in_later_tile_leaves_no_outputs(scene_files, config):
    import rasterio
    from rasterio.windows import Window

    data, run, config_path, fixture, _ = scene_files
    config["detect"]["tile_size_px"] = 64
    config_path.write_text(yaml.safe_dump(config))
    with rasterio.open(run / "mask.tif", "r+") as mask:
        mask.write(np.array([[255]], dtype="uint8"), 1, window=Window(191, 191, 1, 1))
    with pytest.raises(ValueError, match="1=valid sea"):
        detect.detect(fixture["scene_id"], data, config_path)
    assert sorted(p.name for p in run.iterdir()) == ["mask.tif", "prep.tif", "sigma0.tif"]


def test_preprocess_reads_are_bounded_and_cache_is_capped(scene_files, config, monkeypatch):
    import rasterio
    from rasterio.env import get_gdal_config
    from maris import preprocess, landmask

    data, run, config_path, fixture, _ = scene_files
    (run / "prep.tif").unlink()
    (run / "mask.tif").unlink()
    monkeypatch.setattr(landmask, "buffered_land", lambda *args: ([], "fixture"))
    original_open = rasterio.open
    reads = []

    class RecordingRaster:
        def __init__(self, path, *args, **kwargs):
            self.source = original_open(path, *args, **kwargs)

        def __getattr__(self, key):
            return getattr(self.source, key)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def read(self, *args, **kwargs):
            assert get_gdal_config("GDAL_CACHEMAX") == config["grd"]["gdal_cache_mb"] * 1024**2
            if "out_shape" in kwargs:
                assert max(kwargs["out_shape"][-2:]) <= config["preprocess"]["quicklook_max_px"]
            else:
                assert "window" in kwargs
                window = kwargs["window"]
                assert max(window.height, window.width) <= config["preprocess"]["tile_size_px"]
            reads.append(kwargs)
            return self.source.read(*args, **kwargs)

    monkeypatch.setattr(rasterio, "open", RecordingRaster)
    summary = preprocess.preprocess(fixture["scene_id"], data, config_path)
    assert summary["counts"]["sea_pixels"] == 192 * 192
    assert sum("out_shape" in call for call in reads) == 2  # RGB and sea outline previews.


def test_tiled_memory_in_fresh_process():
    import os
    import subprocess
    import sys

    probe = (FIXTURES / "memory_probe.py").read_text()
    result = subprocess.run([sys.executable, "-B", "-c", probe], cwd=ROOT,
                            env=dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["count"] == 3
    assert report["windows"] == 35
    assert report["largest_read_px"] == 542
    assert 0 < report["peak_memory_mib"] < 3 * 1024


def test_gamma_threshold_matches_hand_derived_intensity_tails(config):
    fixture = json.loads((FIXTURES / "gamma_tail.json").read_text())
    for case in fixture["cases"]:
        settings = dict(config["detect"], pfa=case["pfa"])
        threshold = cfar.gamma_threshold(np.array([case["mean"]]),
                                         np.array([case["std"]]), settings)
        assert threshold[0] == pytest.approx(case["threshold"], rel=1e-12)


def test_gamma_threshold_obeys_probability_and_intensity_scale(config):
    settings = dict(config["detect"], pfa=1e-6)
    mean, std = np.array([1., 10.]), np.array([1., 10.])
    threshold = cfar.gamma_threshold(mean, std, settings)
    np.testing.assert_allclose(threshold, -np.log(settings["pfa"]) * mean)
    stricter = cfar.gamma_threshold(mean, std, dict(settings, pfa=1e-9))
    assert np.all(stricter > threshold)
    # Constant rings still need finite, conservative thresholds, not mean+0.
    assert np.isfinite(cfar.gamma_threshold(mean, np.zeros(2), settings)).all()
    assert np.all(cfar.gamma_threshold(mean, np.zeros(2), settings) > mean)


@pytest.mark.parametrize("tiled", [False, True])
def test_peak_contrast_rejects_weak_clusters_without_losing_small_strong_ship(config, tiled):
    # Hand-set sea=1. At max_looks=100, a power-3 cluster passes Gamma PFA=1e-6,
    # but its 4.77 dB peak must fail the separate 12 dB blob requirement.
    power = np.ones((96, 96))
    power[20, 20:25] = 3
    power[63, 62:65] = 100  # Three-pixel strong ship across tile row/column seams.
    power[40, 40:42] = 100  # Strong but only two pixels.
    sea = np.ones_like(power, dtype=bool)
    settings = dict(config["detect"], tile_size_px=32)
    if tiled:
        result, _ = cfar.tiled_candidates(ArrayRaster(power), ArrayRaster(sea), settings)
    else:
        result = cfar.candidates(power, sea, settings)
    assert len(result) == 1
    assert result[0]["pixel_row"] == 63
    assert result[0]["pixel_col"] == 63
    assert result[0]["pixel_count"] == 3
    assert result[0]["confidence"] == pytest.approx(20)


def test_db_quicklook_remains_visible_when_prep_is_black(scene_files):
    import rasterio
    from PIL import Image
    data, run, config_path, fixture, _ = scene_files
    with rasterio.open(run / "prep.tif", "r+") as prep:
        prep.write(np.zeros((3, 192, 192), dtype="uint8"))
    detect.detect(fixture["scene_id"], data, config_path)
    with Image.open(run / "detect.png") as image:
        # Gamma sea has mean 0.01 (-20 dB): visible on the [-25,0] dB scale.
        values = np.array(image)[20:40, 20:40]
        assert np.median(values) > 30
        assert image.info["display_source"] == "sigma0.tif band 1: VV dB"


def test_db_quicklook_averages_linear_power_before_log(tmp_path, config):
    import rasterio
    from rasterio.transform import from_origin
    from PIL import Image
    # Two-by-two box averages are exactly .01 and .1, i.e. -20 and -10 dB.
    values = np.array([[.005, .015, .05, .15], [.005, .015, .05, .15]], dtype="float32")
    path = tmp_path / "power.tif"
    with rasterio.open(path, "w", driver="GTiff", width=4, height=2, count=1,
                       dtype="float32", transform=from_origin(28, 44, .0001, .0001)) as dst:
        dst.write(values, 1)
    settings = dict(config["detect"], quicklook_max_px=2, quicklook_db_range=[-30, 0])
    with rasterio.open(path) as src:
        detect.write_quicklook(tmp_path, src, [], settings, {})
    with Image.open(tmp_path / "detect.png") as image:
        assert image.size == (2, 1)
        np.testing.assert_allclose(np.array(image)[0, :, 0], [85, 170], atol=1)


def test_db_quicklook_reads_only_bounded_preview_and_handles_invalid(tmp_path, config):
    from PIL import Image
    from rasterio.enums import Resampling

    class LargePower:
        width, height = 40000, 20000

        def read(self, band, *, out_shape, resampling):
            assert band == 1
            assert out_shape == (8, 16)
            assert resampling == Resampling.average
            values = np.full(out_shape, .01)
            values[0, :4] = [np.nan, np.inf, 0, -1]
            return values

    settings = dict(config["detect"], quicklook_max_px=16)
    detect.write_quicklook(tmp_path, LargePower(), [], settings, {})
    with Image.open(tmp_path / "detect.png") as image:
        assert image.size == (16, 8)
        values = np.array(image)
        np.testing.assert_array_equal(values[0, :4], np.zeros((4, 3)))
        np.testing.assert_array_equal(values[1, :], np.full((16, 3), 51))


@pytest.mark.parametrize("tiled", [False, True])
def test_gamma_pfa_rejects_blob_that_passed_five_sigma(config, tiled):
    # Alternating 2/6 background gives exact mean=4, std=2 in each full ring.
    # Old threshold=4+5*2=14; a power-16 blob passed it. Gamma(shape=4,
    # scale=1) at PFA=1e-6 exceeds 16 (its survival there is ~9.31e-5).
    rows, cols = np.indices((96, 96))
    power = np.where((rows+cols) % 2, 2., 6.)
    power[32, 31:34] = 16
    power[72, 71:74] = 100
    sea = np.ones_like(power, dtype=bool)
    settings = dict(config["detect"], min_peak_contrast_db=0, tile_size_px=32)
    if tiled:
        result, _ = cfar.tiled_candidates(ArrayRaster(power), ArrayRaster(sea), settings)
    else:
        result = cfar.candidates(power, sea, settings)
    assert len(result) == 1
    assert (result[0]["pixel_row"], result[0]["pixel_col"]) == (72, 72)


@pytest.mark.parametrize("tile_size", [None, 16, 32, 64])
def test_split_target_clusters_use_brightest_peak_and_union_extent(config, tile_size):
    fixture = json.loads((FIXTURES / "split_targets.json").read_text())
    power = np.full(fixture["shape"], fixture["background_power"], dtype="float64")
    for y0, x0, y1, x1, value in fixture["segments"]:
        power[y0:y1+1, x0:x1+1] = value
    for row, col, value in fixture["peaks"]:
        power[row, col] = value
    sea = np.ones_like(power, dtype=bool)
    settings = dict(config["detect"], **fixture["settings"])
    if tile_size is None:
        result = cfar.candidates(power, sea, settings)
    else:
        settings["tile_size_px"] = tile_size
        result, _ = cfar.tiled_candidates(ArrayRaster(power), ArrayRaster(sea), settings)
    # Three separated 3-pixel responses: centres 120 m apart form one
    # transitive group. Extent is columns 29..55 inclusive = 27 px = 270 m.
    assert len(result) == 2
    for actual, expected in zip(result, fixture["expected"]):
        for key, value in expected.items():
            assert actual[key] == pytest.approx(value)


@pytest.mark.parametrize("field,value", [
    ("merge_distance_m", -1), ("merge_distance_m", float("nan")),
    ("merge_distance_m", True), ("merge_length_factor", -0.75),
    ("merge_length_factor", float("inf")), ("merge_blob_dilation_m", -1),
    ("merge_blob_dilation_m", "75")])
def test_merge_config_rejects_invalid_values(tmp_path, config, field, value):
    config["detect"][field] = value
    path = tmp_path / "bad-merge.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match=field):
        detect.load_config(path)


def test_cli_publishes_merged_count_position_chips_and_rules(scene_files):
    import rasterio
    from PIL import Image
    data, run, config_path, scene, _ = scene_files
    fixture = json.loads((FIXTURES / "split_targets.json").read_text())
    power = np.ones((192, 192), dtype="float32")
    for y0, x0, y1, x1, value in fixture["segments"]:
        power[y0:y1+1, x0:x1+1] = value
    for row, col, value in fixture["peaks"]:
        power[row, col] = value
    with rasterio.open(run / "sigma0.tif", "r+") as target:
        target.write(np.stack([power, power / 10]))
    summary = detect.detect(scene["scene_id"], data, config_path)
    assert summary["count"] == 2
    assert summary["thresholds"]["merge_distance_m"] == 150
    assert summary["thresholds"]["merge_length_factor"] == 0.75
    assert summary["thresholds"]["merge_blob_dilation_m"] == 75
    assert "brightest VV" in summary["position_rule"]
    assert "transitive" in summary["cluster_rule"]
    assert "union" in summary["length_rule"]
    assert "nominal" in summary["merge_rule"]
    assert summary["length_histogram"]["counts"] == [0, 1, 0, 0, 1, 0]
    features = json.loads((run / "detect.geojson").read_text())["features"]
    assert len(features) == len(list((run / "chips").glob("*.png"))) == 2
    for feature, expected in zip(features, fixture["expected"]):
        for key, value in expected.items():
            assert feature["properties"][key] == pytest.approx(value)
        lon = scene["west"] + (expected["pixel_col"]+.5)*scene["pixel_degrees"]
        lat = scene["north"] - (expected["pixel_row"]+.5)*scene["pixel_degrees"]
        assert feature["geometry"]["coordinates"] == pytest.approx([lon, lat])
        with Image.open(run / feature["properties"]["chip_path"]) as chip:
            assert float(chip.info["pixel_row"]) == expected["pixel_row"]
            assert float(chip.info["pixel_col"]) == expected["pixel_col"]


@pytest.mark.parametrize("case", json.loads((FIXTURES / "merge_rules.json").read_text())["cases"],
                         ids=lambda case: case["name"])
def test_merge_rules_independent_hand_geometry(config, case):
    from shapely.geometry import box
    items = []
    for index, bounds in enumerate(case["bounds"]):
        polygon = box(*bounds)
        length = max(bounds[2]-bounds[0], bounds[3]-bounds[1])
        items.append(dict(pixel_row=polygon.centroid.y-.5, pixel_col=polygon.centroid.x-.5,
                          pixel_count=round(polygon.area), length_px=length,
                          length_m=length*case["pixel_size_m"], confidence=20+index,
                          _geometry=polygon,
                          _brightest=(100+index, -float(bounds[1]), -float(bounds[0]))))
    settings = dict(config["detect"], merge_distance_m=case["distance_m"],
                    merge_length_factor=case["factor"], merge_blob_dilation_m=case["dilation_m"],
                    pixel_size_m=case["pixel_size_m"])
    result = cfar.merge_candidates(items, settings)
    assert len(result) == case["count"]
    assert cfar.merge_candidates(list(reversed(items)), settings) == result
    if case["count"] == 1:
        assert result[0]["pixel_row"] == case["bounds"][1][1]
        assert result[0]["pixel_col"] == case["bounds"][1][0]
        assert result[0]["confidence"] == 21
        assert result[0]["pixel_count"] == sum(v["pixel_count"] for v in items)


def test_dilation_uses_true_footprint_not_convex_hull(config):
    from shapely.geometry import box
    # A U-shaped ship surrounds a distant response in its empty interior.
    # Its convex hull would fill that interior and spuriously merge it.
    footprint = box(0, 0, 1, 40).union(box(0, 39, 40, 40)).union(box(39, 0, 40, 40))
    separate = box(19, 19, 22, 20)
    items = []
    for polygon in (footprint, separate):
        items.append(dict(pixel_row=polygon.centroid.y-.5, pixel_col=polygon.centroid.x-.5,
                          pixel_count=round(polygon.area), length_px=40, length_m=400,
                          confidence=20, _geometry=polygon, _brightest=(100, -39., -1.)))
    settings = dict(config["detect"], merge_distance_m=0, merge_length_factor=0,
                    merge_blob_dilation_m=75)
    assert len(cfar.merge_candidates(items, settings)) == 2


@pytest.mark.parametrize("tile_size", [16, 32, 64])
def test_absolute_vv_floor_rejects_noise_after_complete_blob(config, tile_size):
    fixture = json.loads((FIXTURES / "noise_floor.json").read_text())
    power = np.full(fixture["shape"], fixture["background_power"])
    for target in fixture["targets"]:
        power[target["row"], target["col"]-1:target["col"]+2] = target["powers"]
    sea = np.ones_like(power, dtype=bool)
    settings = dict(config["detect"], tile_size_px=tile_size,
                    min_peak_vv_db=fixture["floor_db"])
    expected = [t for t in fixture["targets"] if t["keep"]]
    for result in (cfar.candidates(power, sea, settings),
                   cfar.tiled_candidates(ArrayRaster(power), ArrayRaster(sea), settings)[0]):
        assert len(result) == fixture["expected_count"]
        assert result[0]["pixel_row"] == expected[0]["row"]
        assert result[0]["pixel_col"] == expected[0]["col"]
        assert result[0]["pixel_count"] == 3
        assert result[0]["length_m"] == pytest.approx(30)
    # Disabling the absolute guard restores both contrast-qualified candidates.
    assert len(cfar.candidates(power, sea, dict(settings, min_peak_vv_db=None))) == 2


@pytest.fixture
def dual_pol_scene():
    fixture = json.loads((FIXTURES / "dual_pol.json").read_text())
    vv = np.full(fixture["shape"], fixture["vv_background"])
    vh = np.full(fixture["shape"], fixture["vh_background"])
    for target in fixture["targets"]:
        row, col = target["row"], target["col"]
        vv[row, col-1:col+2] = target["vv_power"]
        if target["vh_peak_row"] is not None:
            vh[target["vh_peak_row"], target["vh_peak_col"]] = fixture["vh_peak_power"]
    return vv, vh, fixture


@pytest.mark.parametrize("tile_size", [16, 32, 64])
def test_vh_agreement_and_sequential_guard_counts(config, dual_pol_scene, tile_size):
    vv, vh, fixture = dual_pol_scene
    settings = dict(config["detect"], require_vh_cfar=True, tile_size_px=tile_size)
    sea = np.ones_like(vv, dtype=bool)

    class DualRaster(ArrayRaster):
        def read(self, band, *, window):
            assert band in (1, 2)
            assert window.width <= tile_size + 30 and window.height <= tile_size + 30
            self.reads.append((band, window))
            return (vv if band == 1 else vh)[window.toslices()]

    power = DualRaster(vv)
    result, counts = cfar.tiled_candidates(power, ArrayRaster(sea), settings)
    assert len(result) == fixture["expected_count"]
    assert (result[0]["pixel_row"], result[0]["pixel_col"]) == (32, 127)
    assert result[0]["pixel_count"] == 3
    assert counts["candidate_guards"] == dict(before=4, removed_by_vv_peak_floor=1,
                                               removed_by_vh_cfar=2, after=1)
    assert {band for band, _ in power.reads} == {1, 2}
    reference = cfar.candidates(vv, sea, settings, vh=vh)
    assert len(reference) == 1
    assert result[0] == pytest.approx(reference[0], abs=1e-8)
    assert result[0]["confidence"] == pytest.approx(40, abs=1e-8)
    disabled = dict(settings, require_vh_cfar=False)
    assert len(cfar.candidates(vv, sea, disabled)) == 3


@pytest.mark.parametrize("field,value", [("require_vh_cfar", 1), ("require_vh_cfar", "yes"),
    ("min_peak_vv_db", True), ("min_peak_vv_db", "-15"),
    ("min_peak_vv_db", float("nan")), ("min_peak_vv_db", float("inf"))])
def test_absolute_guard_config_validation(config, tmp_path, field, value):
    config["detect"][field] = value
    path = tmp_path / "bad-guard.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match=field):
        detect.load_config(path)


def test_cli_reports_guard_counts(scene_files, dual_pol_scene):
    import rasterio

    data, run, config_path, fixture, _ = scene_files
    vv, vh, expected = dual_pol_scene
    config = yaml.safe_load(config_path.read_text())
    config["detect"]["require_vh_cfar"] = True
    config_path.write_text(yaml.safe_dump(config))
    with rasterio.open(run / "sigma0.tif", "r+") as target:
        values = np.stack([np.full(target.shape, expected["vv_background"]),
                           np.full(target.shape, expected["vh_background"])])
        values[:, :vv.shape[0], :vv.shape[1]] = [vv, vh]
        target.write(values.astype("float32"))
    with rasterio.open(run / "mask.tif", "r+") as target:
        target.write(np.ones((1, *target.shape), dtype="uint8"))
    summary = detect.detect(fixture["scene_id"], data, config_path)
    assert summary["count"] == 1
    assert summary["candidate_guards"] == dict(before=4, removed_by_vv_peak_floor=1,
                                               removed_by_vh_cfar=2, after=1)
    assert "before spatial clustering" in summary["candidate_guard_rule"]
    assert "VH" in summary["candidate_guard_rule"]
    assert json.loads((run / "detect.summary.json").read_text()) == summary
    assert len(list((run / "chips").glob("*.png"))) == 1


def test_cli_names_native_vh_source(scene_files):
    data, _, config_path, fixture, _ = scene_files
    config = yaml.safe_load(config_path.read_text())
    config["detect"]["require_vh_cfar"] = True
    config_path.write_text(yaml.safe_dump(config))
    summary = detect.detect(fixture["scene_id"], data, config_path)
    assert summary["vh_power_source"] == "sigma0.tif band 2: native linear VH"
    assert summary["thresholds"]["require_vh_cfar"] is True
    assert summary["count"] == fixture["expected_count"]


@pytest.mark.parametrize("floor,expected_cols", [(-20, [127]), (None, [31, 79, 127]),
                                                 (-1e300, [31, 79, 127]), (1e300, [])])
def test_vv_floor_strict_boundary_and_disabled(config, floor, expected_cols):
    # Hand values: 0.01 = -20 dB, with one triplet below and one above it.
    vv = np.full((64, 160), 0.00001)
    for col, power in [(31, 0.009), (79, 0.01), (127, 0.011)]:
        vv[32, col-1:col+2] = power
    sea = np.ones_like(vv, dtype=bool)
    settings = dict(config["detect"], min_peak_vv_db=floor, tile_size_px=32)
    for result in (cfar.candidates(vv, sea, settings),
                   cfar.tiled_candidates(ArrayRaster(vv), ArrayRaster(sea), settings)[0]):
        assert [p["pixel_col"] for p in result] == expected_cols


@pytest.mark.parametrize("confirmation_col", [126, 128])
@pytest.mark.parametrize("tile_size", [16, 32, 64])
def test_vh_confirmation_survives_either_side_of_tile_seam(config, confirmation_col, tile_size):
    vv = np.full((64, 160), 0.00001)
    vh = np.full_like(vv, 0.000001)
    vv[32, 126:129] = 0.1
    vh[32, confirmation_col] = 0.01
    sea = np.ones_like(vv, dtype=bool)
    settings = dict(config["detect"], require_vh_cfar=True, tile_size_px=tile_size)

    class DualRaster(ArrayRaster):
        def read(self, band, *, window):
            return (vv if band == 1 else vh)[window.toslices()]

    result, counts = cfar.tiled_candidates(DualRaster(vv), ArrayRaster(sea), settings)
    assert len(result) == 1
    assert result[0]["pixel_count"] == 3
    assert (result[0]["pixel_row"], result[0]["pixel_col"]) == (32, 127)
    assert counts["candidate_guards"] == dict(before=1, removed_by_vv_peak_floor=0,
                                               removed_by_vh_cfar=0, after=1)


@pytest.mark.parametrize("vh_value", [0, -1, float("nan"), float("inf"), 0.01])
def test_vh_uses_own_valid_positive_background(config, dual_pol_scene, vh_value):
    vv, _, _ = dual_pol_scene
    vh = np.full_like(vv, vh_value)
    sea = np.ones_like(vv, dtype=bool)
    settings = dict(config["detect"], require_vh_cfar=True)
    # Invalid VH cannot confirm; constant positive VH has no Gamma exceedance,
    # even though 0.01 would strongly exceed the VV-background threshold.
    assert cfar.candidates(vv, sea, settings, vh=vh) == []


@pytest.mark.parametrize("vh", [None, np.ones((2, 3))])
def test_enabled_vh_requires_matching_samples(config, vh):
    vv = np.ones((32, 32))
    settings = dict(config["detect"], require_vh_cfar=True)
    with pytest.raises(ValueError, match="VH"):
        cfar.candidates(vv, np.ones_like(vv, dtype=bool), settings, vh=vh)


def test_guard_defaults_and_nullable_floor(config, tmp_path):
    defaults = detect.load_config()["detect"]
    assert defaults["min_peak_vv_db"] == -15
    assert defaults["require_vh_cfar"] is True
    config["detect"].update(min_peak_vv_db=None, require_vh_cfar=False)
    path = tmp_path / "disabled-guards.yaml"
    path.write_text(yaml.safe_dump(config))
    assert detect.load_config(path)["detect"]["min_peak_vv_db"] is None
