from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from maris import preprocess as prep
from maris import landmask

from pyproj import Geod
import pyogrio.raw
import shapely
from shapely.geometry import Point


FIXTURES = Path(__file__).parent / "fixtures" / "preprocess"
SCENE = "S1A_IW_GRDH_1SDV_20261127T120000_20261127T120025_061234_079ABC_ABCD"


@pytest.fixture
def config():
    return prep.load_config()


def test_hand_calculated_channels(config):
    fixture = json.loads((FIXTURES / "channels.json").read_text())
    power = np.array([fixture["vv"], fixture["vh"]], dtype="float32")[:, None, :]
    rgb, valid = prep.sigma0_to_rgb(power, config["preprocess"])
    np.testing.assert_array_equal(rgb[:, 0, :].T, fixture["rgb"])
    assert valid.all()
    # The same power in another scene has exactly the same RGB.
    other = np.concatenate([power, np.ones_like(power)], axis=2)
    np.testing.assert_array_equal(prep.sigma0_to_rgb(other, config["preprocess"])[0][:, :, :5], rgb)


def test_invalid_pixels(config):
    power = np.array([[[0, -1, np.nan, np.inf, 1, 1]],
                      [[1, 1, 1, 1, 0, 1]]], dtype="float32")
    rgb, valid = prep.sigma0_to_rgb(power, config["preprocess"])
    assert valid.tolist() == [[False, False, False, False, False, True]]
    assert not rgb[:, :, :5].any()


@pytest.mark.parametrize("field,value", [("vv_db_range", [0, 0]),
    ("difference_db_range", [0, float("inf")]), ("tile_overlap_px", 640),
    ("tile_size_px", 0), ("min_sea_fraction", 1.1), ("coast_buffer_m", -1)])
def test_config_validation(tmp_path, config, field, value):
    import yaml
    config = deepcopy(config)
    config["preprocess"][field] = value
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError):
        prep.load_config(path)


def test_scene_metadata():
    assert prep.scene_metadata(SCENE)["acquisition_time"] == "2026-11-27T12:00:00+00:00"
    assert prep.scene_metadata(SCENE + ".SAFE") == prep.scene_metadata(SCENE)
    for name in ("../scene", "scene", SCENE.replace("20261127", "20261327")):
        with pytest.raises(ValueError):
            prep.scene_metadata(name)


@pytest.mark.parametrize("changes", [{}, {"count": 1}, {"dtype": "float64"},
    {"crs": "EPSG:3857"}, {"nodata": 0}])
def test_input_contract(tmp_path, changes):
    profile = dict(driver="GTiff", width=4, height=4, count=2, dtype="float32",
                   crs="EPSG:4326", nodata=float("nan"), transform=from_origin(28, 44, .001, .001))
    profile.update(changes)
    with rasterio.open(tmp_path / "input.tif", "w", **profile):
        pass
    with rasterio.open(tmp_path / "input.tif") as source:
        if changes:
            with pytest.raises(ValueError, match="two float32"):
                prep.validate_input(source, prep.scene_metadata(SCENE))
        else:
            prep.validate_input(source, prep.scene_metadata(SCENE))


def test_metric_buffer_and_pixel_centre_mask(config):
    polygons, metric_crs = landmask.buffered_land(
        FIXTURES / "land.geojson", (27.98, 43.98, 28.02, 44.02),
        config["preprocess"]["coast_buffer_m"])
    assert "+proj=aeqd" in metric_crs
    coast = shapely.union_all(polygons)
    # Independent ellipsoidal geodesic: points 400m and 600m east of the coast.
    for distance, excluded in [(400, True), (600, False)]:
        lon, lat, _ = Geod(ellps="WGS84").fwd(28, 44, 90, distance)
        assert coast.covers(Point(lon, lat)) == excluded
    affine = from_origin(27.98, 44.02, .005, .01)
    mask = landmask.sea_mask(polygons, (4, 8), affine)
    expected = np.array([[0, 0, 0, 0, 0, 1, 1, 1]] * 4, dtype="uint8")
    np.testing.assert_array_equal(mask, expected)
    valid = np.ones((4, 8), dtype=bool)
    valid[0, 7] = False
    expected[0, 7] = 0
    np.testing.assert_array_equal(landmask.sea_mask(polygons, (4, 8), affine, valid), expected)


def test_zero_buffer_and_empty_land():
    affine = from_origin(27.98, 44.02, .005, .01)
    polygons, _ = landmask.buffered_land(FIXTURES / "land.geojson", (27.98, 43.98, 28.02, 44.02), 0)
    expected = np.array([[0, 0, 0, 0, 1, 1, 1, 1]] * 4)
    np.testing.assert_array_equal(landmask.sea_mask(polygons, (4, 8), affine), expected)
    polygons, _ = landmask.buffered_land(FIXTURES / "land.geojson", (30, 42, 30.1, 42.1), 500)
    assert not polygons
    assert landmask.sea_mask([], (4, 8), affine).sum() == 32


@pytest.fixture
def land_zip(tmp_path):
    import zipfile
    info, _, geometry, _ = pyogrio.raw.read(FIXTURES / "land.geojson")
    directory = tmp_path / "source"
    directory.mkdir()
    pyogrio.raw.write(str(directory / "land_polygons.shp"), geometry,
                     [np.array([1])], ["id"], crs=info["crs"], driver="ESRI Shapefile",
                     geometry_type="Polygon")
    archive = tmp_path / "land.zip"
    with zipfile.ZipFile(archive, "w") as target:
        for path in directory.iterdir():
            target.write(path, arcname=f"land-polygons-split-4326/{path.name}")
    return archive


def test_download_one_request_and_cache(tmp_path, config, land_zip, monkeypatch):
    import io
    from types import SimpleNamespace
    calls = []

    def open_request(request, timeout):
        calls.append((request.full_url, timeout))
        return io.BytesIO(land_zip.read_bytes())

    monkeypatch.setattr(landmask, "build_opener", lambda *args: SimpleNamespace(open=open_request))
    directory = tmp_path / "raw"
    path = landmask.cached_archive(directory, config["preprocess"])
    assert path.read_bytes() == land_zip.read_bytes()
    assert landmask.cached_archive(directory, config["preprocess"]) == path
    assert calls == [(config["preprocess"]["land_download_url"], 120)]
    assert list(directory.iterdir()) == [path]
    settings = dict(config["preprocess"], land_download_url="https://example.com/land.zip")
    with pytest.raises(ValueError, match="only the OSM"):
        landmask.cached_archive(directory, settings)
    with pytest.raises(ValueError, match="redirects are disabled"):
        landmask.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com")


def test_archive_clip_and_download_cli(tmp_path, config, land_zip, monkeypatch, capsys):
    import yaml
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "land-polygons-split-4326.zip").write_bytes(land_zip.read_bytes())
    config["aoi"]["bbox"] = [27.99, 43.99, 28.01, 44.01]
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr(landmask, "build_opener", lambda *args: pytest.fail("network forbidden"))
    landmask.main(["--download", "--config", str(config_path)])
    summary = json.loads(capsys.readouterr().out)
    assert summary["land_polygons"] == 1
    info, _, geometry, fields = pyogrio.raw.read(tmp_path / "context" / "land.gpkg")
    clipped = shapely.from_wkb(geometry[0])
    assert info["crs"] == "EPSG:4326"
    assert clipped.bounds == pytest.approx((27.99, 43.99, 28, 44.01))
    assert clipped.area == pytest.approx(.0002)
    assert fields[0][0] == config["preprocess"]["land_download_url"]
    with pytest.raises(SystemExit) as error:
        landmask.main(["--download", "--config", str(config_path)])
    assert error.value.code == 1


def test_empty_archive_clip(tmp_path, config, land_zip):
    path = tmp_path / "empty.gpkg"
    assert landmask.clip_archive(land_zip, path, (30, 42, 30.1, 42.1),
                                 config["preprocess"]["land_download_url"]) == 0
    assert landmask.read_land(path, (30, 42, 30.1, 42.1)) == []


@pytest.fixture
def synthetic_scene(tmp_path, config):
    import yaml
    fixture = json.loads((FIXTURES / "scene.json").read_text())
    run = tmp_path / "runs" / SCENE
    run.mkdir(parents=True)
    power = np.empty((2, fixture["height"], fixture["width"]), dtype="float32")
    power[:] = np.array(fixture["background_power"])[:, None, None]
    for x, y in fixture["bright_xy"]:
        power[:, y, x] = fixture["bright_power"]
    x, y = fixture["invalid_xy"]
    power[:, y, x] = np.nan
    with rasterio.open(run / "sigma0.tif", "w", driver="GTiff", width=fixture["width"],
                       height=fixture["height"], count=2, dtype="float32", crs="EPSG:4326",
                       nodata=float("nan"), compress="deflate", transform=from_origin(
                           fixture["west"], fixture["north"],
                           fixture["pixel_degrees"], fixture["pixel_degrees"])) as target:
        target.write(power)
        target.update_tags(**prep.scene_metadata(SCENE))
    context = tmp_path / "context"
    context.mkdir()
    _, _, geometry, _ = pyogrio.raw.read(FIXTURES / "scene_land.geojson")
    pyogrio.raw.write(str(context / "land.gpkg"), geometry, [], [], layer="land",
                     driver="GPKG", crs="EPSG:4326", geometry_type="Polygon")
    config["preprocess"]["coast_buffer_m"] = fixture["coast_buffer_m"]
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    return tmp_path, run, config_path, fixture


def test_scene_cli_end_to_end(synthetic_scene):
    import csv
    import hashlib
    import os
    import subprocess
    import sys
    from PIL import Image

    data, run, config_path, fixture = synthetic_scene
    before = hashlib.sha256((run / "sigma0.tif").read_bytes()).hexdigest()
    command = [sys.executable, "-B", "-m", "maris.preprocess", "--scene", SCENE,
               "--config", str(config_path)]
    result = subprocess.run(command, env=dict(os.environ, MARIS_DATA=str(data)),
                            capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    summary = json.loads((run / "preprocess.summary.json").read_text())
    assert json.loads(result.stdout) == summary
    assert summary["scene_id"] == SCENE
    assert summary["acquisition_time"] == "2026-11-27T12:00:00+00:00"
    assert summary["counts"] == dict(total_pixels=fixture["total_pixels"],
        valid_pixels=2249999, invalid_pixels=1, land_or_coast_pixels=fixture["land_pixels"],
        aoi_pixels=2250000, outside_aoi_pixels=0,
        sea_pixels=fixture["sea_pixels"], tiles_kept=8, tiles_skipped=1, tiles_total=9)
    assert summary["aoi_covered_fraction"] == 1
    assert summary["thresholds"]["vv_db_range"] == [-25, 0]
    assert summary["thresholds"]["vh_db_range"] == [-32, -5]
    assert summary["runtime_seconds"] > 0
    assert summary["input_files"] == [str(run / "sigma0.tif"), str(data / "context" / "land.gpkg")]
    assert set(summary["output_files"]) == set(prep.OUTPUTS)
    assert hashlib.sha256((run / "sigma0.tif").read_bytes()).hexdigest() == before
    with rasterio.open(run / "prep.tif") as image, rasterio.open(run / "mask.tif") as mask:
        assert image.dtypes == ("uint8",) * 3
        assert mask.dtypes == ("uint8",)
        assert image.crs == mask.crs == rasterio.crs.CRS.from_epsg(4326)
        assert image.transform == mask.transform == from_origin(28, 44, .0001, .0001)
        for source in (image, mask):
            assert source.tags()["scene_id"] == SCENE
            assert source.tags()["acquisition_time"] == summary["acquisition_time"]
        prepared = image.read()
        keep = mask.read(1)
    assert int(keep.sum()) == fixture["sea_pixels"]
    expected = np.ones((1500, 1500), dtype="uint8")
    expected[:640, :640] = 0
    expected[1000, 1000] = 0
    np.testing.assert_array_equal(keep, expected)
    assert not prepared[:, :640, :640].any()
    assert not prepared[:, 1000, 1000].any()
    assert prepared[:, 100, 900].tolist() == fixture["background_rgb"]
    for x, y in fixture["bright_xy"]:
        assert prepared[:, y, x].tolist() == fixture["bright_rgb"]
    with (run / "tiles.csv").open() as source:
        rows = list(csv.DictReader(source))
    assert [[int(row["x_offset"]), int(row["y_offset"])] for row in rows] == fixture["kept_offsets_xy"]
    assert len(list((run / "tiles").glob("*.png"))) == 8
    assert float(rows[0]["sea_fraction"]) == .9
    assert float(rows[-1]["sea_fraction"]) == pytest.approx(348 * 348 / (640 * 640))
    for row in rows:
        x, y = int(row["x_offset"]), int(row["y_offset"])
        width, height = int(row["width_px"]), int(row["height_px"])
        assert row["scene_id"] == SCENE
        assert row["acquisition_time"] == summary["acquisition_time"]
        assert float(row["ul_lon"]) == pytest.approx(28 + x * .0001)
        assert float(row["ul_lat"]) == pytest.approx(44 - y * .0001)
        assert float(row["ur_lon"]) == pytest.approx(28 + (x + width) * .0001)
        assert float(row["ur_lat"]) == pytest.approx(44 - y * .0001)
        assert float(row["lr_lon"]) == pytest.approx(28 + (x + width) * .0001)
        assert float(row["lr_lat"]) == pytest.approx(44 - (y + height) * .0001)
        assert float(row["ll_lon"]) == pytest.approx(28 + x * .0001)
        assert float(row["ll_lat"]) == pytest.approx(44 - (y + height) * .0001)
        with Image.open(run / "tiles" / row["tile_name"]) as tile:
            assert tile.size == (640, 640)
            assert tile.info["scene_id"] == SCENE
            assert tile.info["acquisition_time"] == summary["acquisition_time"]
            pixels = np.array(tile)
            np.testing.assert_array_equal(pixels[:height, :width], prepared[:, y:y+height, x:x+width].transpose(1, 2, 0))
            assert not pixels[height:].any()
            assert not pixels[:, width:].any()
    with Image.open(run / "preprocess.png") as quicklook:
        assert quicklook.size == (1000, 1000)
        assert quicklook.info["scene_id"] == SCENE
        assert quicklook.info["acquisition_time"] == summary["acquisition_time"]
        assert np.any(np.all(np.array(quicklook)[:, :, :3] == [255, 255, 0], axis=2))
    # Existing outputs fail without altering the completion marker or pixels.
    old_summary = (run / "preprocess.summary.json").read_bytes()
    repeat = subprocess.run(command, env=dict(os.environ, MARIS_DATA=str(data)),
                            capture_output=True, text=True, timeout=10)
    assert repeat.returncode == 1
    assert "refusing to overwrite" in repeat.stderr
    assert (run / "preprocess.summary.json").read_bytes() == old_summary
    assert not list(run.glob(".preprocess-*"))


@pytest.mark.parametrize("length,expected", [(10, [0]), (640, [0]), (641, [0, 576]),
    (1216, [0, 576]), (1500, [0, 576, 1152])])
def test_tile_offsets(length, expected):
    assert list(prep.tile_offsets(length, 640, 64)) == expected


@pytest.mark.parametrize("sea_pixels,kept", [(4, 0), (5, 1)])
def test_sea_fraction_threshold_equality(tmp_path, config, sea_pixels, kept):
    settings = dict(config["preprocess"], tile_size_px=10, tile_overlap_px=2)
    mask = np.zeros((10, 10), dtype="uint8")
    mask[0, :sea_pixels] = 1
    profile = dict(driver="GTiff", width=10, height=10, dtype="uint8",
                   crs="EPSG:4326", transform=from_origin(28, 44, .001, .001))
    with rasterio.open(tmp_path / "image.tif", "w", count=3, **profile) as image:
        image.write(np.zeros((3, 10, 10), dtype="uint8"))
    with rasterio.open(tmp_path / "mask.tif", "w", count=1, **profile) as output:
        output.write(mask, 1)
    with rasterio.open(tmp_path / "image.tif") as image, rasterio.open(tmp_path / "mask.tif") as source:
        assert prep.write_tiles(tmp_path, image, source, settings, prep.scene_metadata(SCENE)) == (kept, 1-kept)


def test_mismatched_provenance_fails_without_outputs(synthetic_scene):
    data, run, config_path, _ = synthetic_scene
    with rasterio.open(run / "sigma0.tif", "r+") as source:
        source.update_tags(scene_id=SCENE.replace("S1A", "S1B"))
    with pytest.raises(ValueError, match="disagrees"):
        prep.preprocess(SCENE, data, config_path)
    assert sorted(path.name for path in run.iterdir()) == ["sigma0.tif"]


@pytest.fixture
def partial_aoi_scene(tmp_path, config):
    import yaml

    fixture = json.loads((FIXTURES / "partial_aoi.json").read_text())
    run = tmp_path / "runs" / SCENE
    run.mkdir(parents=True)
    power = np.empty((2, fixture["height"], fixture["width"]), dtype="float32")
    power[:] = np.array([.01, .001])[:, None, None]
    for x, y in fixture["invalid_xy"]:
        power[:, y, x] = np.nan
    with rasterio.open(run / "sigma0.tif", "w", driver="GTiff", width=fixture["width"],
                       height=fixture["height"], count=2, dtype="float32", crs="EPSG:4326",
                       nodata=float("nan"), transform=from_origin(fixture["west"],
                           fixture["north"], fixture["pixel_degrees"], fixture["pixel_degrees"])) as target:
        target.write(power)
        target.update_tags(**prep.scene_metadata(SCENE))
    context = tmp_path / "context"
    context.mkdir()
    _, _, geometry, _ = pyogrio.raw.read(FIXTURES / "land.geojson")
    pyogrio.raw.write(str(context / "land.gpkg"), geometry, [], [], layer="land",
                     driver="GPKG", crs="EPSG:4326", geometry_type="Polygon")
    config["aoi"]["bbox"] = fixture["aoi_bbox"]
    config["preprocess"].update(coast_buffer_m=0, tile_size_px=4, tile_overlap_px=0,
                                quicklook_max_px=6)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    return tmp_path, run, config_path, fixture


def test_partial_aoi_masks_native_grid_and_reports_coverage(partial_aoi_scene):
    import csv
    from PIL import Image

    data, run, config_path, fixture = partial_aoi_scene
    summary = prep.preprocess(SCENE, data, config_path)
    assert summary["aoi_covered_fraction"] == .5
    assert summary["aoi_bbox"] == fixture["aoi_bbox"]
    assert summary["intersection_bbox"] == pytest.approx([27.98, 43.96, 28.04, 44.04])
    assert summary["counts"] == dict(total_pixels=96, valid_pixels=94, invalid_pixels=2,
        aoi_pixels=48, outside_aoi_pixels=48, land_or_coast_pixels=8, sea_pixels=39,
        tiles_kept=4, tiles_skipped=2, tiles_total=6)
    assert json.loads((run / "preprocess.summary.json").read_text()) == summary
    expected = np.zeros((8, 12), dtype="uint8")
    expected[:, 6:] = 1
    expected[2:6, 6:8] = 0
    expected[6, 10] = 0
    with rasterio.open(run / "mask.tif") as mask, rasterio.open(run / "prep.tif") as image:
        assert mask.shape == image.shape == (8, 12)
        assert mask.transform == image.transform == from_origin(27.92, 44.04, .01, .01)
        np.testing.assert_array_equal(mask.read(1), expected)
        rgb = image.read()
    assert not rgb[:, expected == 0].any()
    np.testing.assert_array_equal(rgb[:, expected == 1], np.tile([[51], [19], [85]], (1, 39)))
    with (run / "tiles.csv").open() as source:
        rows = list(csv.DictReader(source))
    assert [[int(row["x_offset"]), int(row["y_offset"])] for row in rows] == fixture["kept_offsets_xy"]
    assert [float(row["sea_fraction"]) for row in rows] == [.25, 1, .25, 15 / 16]
    for row in rows:
        x, y = int(row["x_offset"]), int(row["y_offset"])
        with Image.open(run / "tiles" / row["tile_name"]) as tile:
            np.testing.assert_array_equal(np.array(tile), rgb[:, y:y+4, x:x+4].transpose(1, 2, 0))


@pytest.mark.parametrize("aoi", [[30, 41, 31, 42], [27.92 + 12 * .01, 43.9, 28.1, 44.1]])
def test_empty_aoi_intersection_refuses_without_outputs(partial_aoi_scene, aoi):
    import yaml

    data, run, config_path, _ = partial_aoi_scene
    config = prep.load_config(config_path)
    config["aoi"]["bbox"] = aoi
    config_path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match="no intersection with the configured AOI"):
        prep.preprocess(SCENE, data, config_path)
    assert [path.name for path in run.iterdir()] == ["sigma0.tif"]


@pytest.mark.parametrize("max_px,expected_rows", [
    (6, ["000YSS", "000YYS", "0000YS", "000YSS"]),
    (5, ["00YSS", "00YYS", "00YSY"]),
    (2, ["0Y"]),
])
def test_all_reads_windowed_and_quicklook_samples_aligned(partial_aoi_scene, monkeypatch,
                                                       max_px, expected_rows):
    from matplotlib.axes import Axes
    import yaml

    data, _, config_path, _ = partial_aoi_scene
    config = prep.load_config(config_path)
    config["preprocess"]["quicklook_max_px"] = max_px
    config_path.write_text(yaml.safe_dump(config))
    original_open = rasterio.open
    original_imshow = Axes.imshow
    reads, previews = [], []

    class WindowedRaster:
        def __init__(self, *args, **kwargs):
            self.source = original_open(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(self.source, name)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def read(self, *args, **kwargs):
            window = kwargs.get("window")
            assert window is not None, "all reads, including previews, must specify a bounded window"
            assert 0 < window.width <= 4 and 0 < window.height <= 4
            reads.append(Path(self.source.name).name)
            return self.source.read(*args, **kwargs)

    def capture_preview(axes, pixels, *args, **kwargs):
        previews.append(np.array(pixels))
        return original_imshow(axes, pixels, *args, **kwargs)

    monkeypatch.setattr(rasterio, "open", WindowedRaster)
    monkeypatch.setattr(Axes, "imshow", capture_preview)
    prep.preprocess(SCENE, data, config_path)
    assert set(reads) == {"sigma0.tif", "prep.tif", "mask.tif"}
    # 6x4 samples: rows 1,3,5,7; columns 1,3,5,7,9,11.
    # 5x3 samples: rows 1,4,6; columns 1,3,6,8,10. 2x1: row 4, columns 3,9.
    # Yellow outlines the sampled AOI/land boundaries (including vertical changes).
    palette = {"0": [0, 0, 0], "Y": [255, 255, 0], "S": [51, 19, 85]}
    expected = np.array([[palette[pixel] for pixel in row]
                         for row in expected_rows], dtype="uint8")
    assert len(previews) == 1
    np.testing.assert_array_equal(previews[0], expected)
