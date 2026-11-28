import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
import yaml

from maris import yolo_trial as trial

FIXTURE = json.loads((Path(__file__).parent / "fixtures/yolo_trial/cases.json").read_text())


def test_render():
    rgb, valid = trial.render_tile(np.array(FIXTURE["power"]), FIXTURE["db_range"])
    assert rgb.dtype == np.uint8
    assert rgb.shape == (1, 6, 3)
    for band in range(3):
        np.testing.assert_array_equal(rgb[:, :, band], FIXTURE["gray"])
    np.testing.assert_array_equal(valid, FIXTURE["valid"])
    rgb, valid = trial.render_tile(np.array([[np.nan, np.inf]]), [-40, 0])
    assert not valid.any() and not rgb.any()


def test_settings():
    settings = trial.load_settings()
    assert settings["tile_size_px"] == 640
    assert "not published" in settings["input_provenance"]


def tiny_scene(tmp_path, pixel_size=.0001):
    scene = FIXTURE["scene"]
    run = tmp_path / "runs" / scene
    run.mkdir(parents=True)
    affine = from_origin(28, 44, pixel_size, pixel_size)
    power = np.full((2, 16, 40), .001, dtype="float32")
    power[0, 6, 12] = power[0, 10, 20] = 1
    sea = np.ones((1, 16, 40), dtype="uint8")
    sea[:, :, 24:] = 0
    for name, array in (("sigma0.tif", power), ("mask.tif", sea)):
        with rasterio.open(run / name, "w", driver="GTiff", width=40, height=16,
                count=array.shape[0], dtype=array.dtype, crs="EPSG:4326", transform=affine,
                nodata=float("nan") if name == "sigma0.tif" else None) as dst:
            dst.write(array)
            dst.update_tags(**trial.scene_metadata(scene))
    config = yaml.safe_load((trial.ROOT / "config.yaml").read_text())
    config["yolo_trial"].update(tile_size_px=16, tile_overlap_px=8)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    weights = tmp_path / "fixture.pt"
    weights.write_bytes(b"fake model, not a torch checkpoint")
    return scene, run, config_path, weights


class FakeModel:
    gpu_name = "fixture; no GPU used"

    def predict(self, image, settings):
        assert image.shape[0] <= 16 and image.shape[1] <= 16
        locations = np.argwhere(image[:, :, 0] == 255)
        return ([[col - 1, row - 1, col + 2, row + 2] for row, col in locations],
                [.9] * len(locations))


def audit_reads(monkeypatch, limit=16):
    original = trial.rasterio.open
    reads = []

    class Reader:
        def __init__(self, source):
            self.source = source

        def __getattr__(self, name):
            return getattr(self.source, name)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def read(self, *args, **kwargs):
            assert kwargs.get("window") is not None, "whole-band read forbidden"
            window = kwargs["window"]
            assert window.width <= limit and window.height <= limit
            reads.append(window)
            return self.source.read(*args, **kwargs)

    monkeypatch.setattr(trial.rasterio, "open", lambda *a, **kw: Reader(original(*a, **kw)))
    return reads


def test_window_inference_geolocation_and_no_overwrite(tmp_path, monkeypatch, capsys):
    scene, run, config, weights = tiny_scene(tmp_path)
    reads = audit_reads(monkeypatch)
    monkeypatch.setattr(trial, "GPUModel", lambda weights: FakeModel())
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    trial.main(["--scene", scene, "--weights", str(weights), "--config", str(config)])
    summary = json.loads(capsys.readouterr().out)
    assert summary["tiles_total"] == 4
    assert summary["tiles_processed"] == 3
    assert summary["tiles_skipped"] == 1
    assert summary["candidates_before_nms"] == 4
    assert summary["count"] == 2
    assert len(reads) == 7  # four mask windows, three sigma0 windows; no land read.
    features = json.loads((run / "detections_yolo.geojson").read_text())["features"]
    assert features[0]["geometry"]["coordinates"] == pytest.approx([28.00125, 43.99935])
    assert features[0]["properties"]["pixel_col"] == 12
    assert features[0]["properties"]["pixel_row"] == 6
    # Three latitude pixels, each 0.0001 degree ~11.1m, dominate the bbox length.
    assert 33 < features[0]["properties"]["length_m"] < 34
    assert sum(summary["confidence_histogram"]["counts"]) == 2
    before = (run / "detections_yolo.summary.json").read_bytes()
    with pytest.raises(FileExistsError, match="overwrite"):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert (run / "detections_yolo.summary.json").read_bytes() == before


def test_nms_hand_iou():
    # Areas 100; intersection 81 => IoU 81/119 > .5; third box is separate.
    assert trial.nms([[0, 0, 10, 10], [1, 1, 11, 11], [20, 0, 30, 10]],
                     [.8, .9, .7], .5) == [1, 2]


def test_preprocess_mask_required_even_with_land_context(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    (run / "mask.tif").unlink()
    (tmp_path / "context").mkdir()
    (tmp_path / "context/land.gpkg").touch()
    # A land-only fallback would accept this scene and publish unbounded-AOI results.
    monkeypatch.setattr(trial, "read_land", lambda *args: [], raising=False)
    with pytest.raises(FileNotFoundError, match="mask.tif"):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert not list(run.glob("detections_yolo*"))


def test_mask_centres_not_model_background_control_acceptance(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    # Preprocess exclusions can be AOI/coast/land, even in mixed tiles.
    with rasterio.open(run / "mask.tif", "r+") as mask:
        mask.write(np.zeros((1, 1), dtype="uint8"), 1,
                   window=rasterio.windows.Window(12, 6, 1, 1))

    class BackgroundIgnoringModel(FakeModel):
        def predict(self, image, settings):
            # Deliberately emit boxes on excluded pixels in mixed tiles.
            return [[3, 5, 6, 8], [3, 9, 6, 12], [11, 9, 14, 12]], [.9] * 3

    reads = audit_reads(monkeypatch)
    summary = trial.infer(scene, tmp_path, weights, config, model=BackgroundIgnoringModel())
    assert summary["tiles_skipped"] == 1
    assert len(reads) == 7
    features = json.loads((run / "detections_yolo.geojson").read_text())["features"]
    centres = {(f["properties"]["pixel_col"], f["properties"]["pixel_row"]) for f in features}
    assert (12, 6) not in centres  # isolated exclusion within a mixed tile
    assert all(col < 24 for col, row in centres)
    assert len(centres) == 5


@pytest.mark.parametrize("corruption", ["grid", "scene", "values"])
def test_invalid_preprocess_mask_refused(tmp_path, corruption):
    scene, run, config, weights = tiny_scene(tmp_path)
    with rasterio.open(run / "mask.tif", "r+") as mask:
        if corruption == "grid":
            mask.transform = from_origin(27, 44, .0001, .0001)
        elif corruption == "scene":
            mask.update_tags(scene_id="S1C_IW_GRDH_1SDV_20261128T042050_20261128T042115_010532_0150E8_2931")
        else:
            mask.write(np.full((16, 40), 255, dtype="uint8"), 1)
    with pytest.raises(ValueError):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert not list(run.glob("detections_yolo*"))


def test_one_to_one_and_maximum_matching():
    # At the equator these points are at -100, 0, 100, 200 metres east.
    at = lambda metres: trial.GEOD.fwd(0, 0, 90, metres)[:2]
    # First left point can take either right point; second can only take first.
    pairs = trial.match_points([at(0), at(200)], [at(100), at(-100)], 150)
    assert len(pairs) == 2
    counts, _ = trial.compare_counts([at(0), at(10)], [at(5)],
        [{"lon": at(3)[0], "lat": 0, "length": 50},
         {"lon": at(4)[0], "lat": 0, "length": 49}], trial.load_settings())
    assert (counts["cfar_yolo_intersection"], counts["yolo_only"], counts["cfar_only"]) == (1, 1, 0)
    assert counts["ais_recall"]["overall"]["yolo_recall"] == 1
    assert counts["ais_recall"]["overall"]["cfar_recall"] == .5
    assert counts["ais_recall"]["length_ge_50m"]["eligible_ships"] == 1
    missing, pairs = trial.compare_counts([at(0)], None, None, trial.load_settings())
    assert missing["cfar_count"] is None and missing["yolo_only"] is None
    assert missing["ais_recall"] is None and pairs is None
    empty, _ = trial.compare_counts([], [], [], trial.load_settings())
    assert empty["cfar_count"] == 0
    assert empty["ais_recall"]["overall"]["yolo_recall"] is None


def test_compare_ais_coast_crops_and_cli(tmp_path, monkeypatch, capsys):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pyogrio.raw
    import shapely
    from shapely.geometry import box
    from PIL import Image

    scene, run, config, weights = tiny_scene(tmp_path, pixel_size=.001)
    trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    yolo = json.loads((run / "detections_yolo.geojson").read_text())
    # CFAR shares col12; col27 is outside the preprocess sea mask.
    # Legacy YOLO files may also contain outside-AOI and outside-raster points.
    old_yolo = dict(yolo, features=yolo["features"] + [
        dict(type="Feature", properties={}, geometry=dict(type="Point", coordinates=point))
        for point in ([28.0275, 43.9895], [29, 44])])
    (run / "detections_yolo.geojson").write_text(json.dumps(old_yolo))
    cfar = dict(yolo, features=[yolo["features"][0], dict(type="Feature", properties={},
        geometry=dict(type="Point", coordinates=[28.0275, 43.9895]))])
    (run / "detect.geojson").write_text(json.dumps(cfar))
    # Western shoreline x=28.002: col20 is ~1.48km offshore, col5 is ~0.28km.
    land = box(27.9, 43.9, 28.002, 44.1)
    (tmp_path / "context").mkdir()
    pyogrio.raw.write(str(tmp_path / "context/land.gpkg"), shapely.to_wkb([land]),
        [], [], driver="GPKG", layer="land", geometry_type="Polygon", crs="EPSG:4326")
    rows = [dict(lon=lon, lat=43.9895, length=length, scene_id=scene) for lon, length in
            [(28.0205, 55), (28.0325, 30), (28.0005, 100), (28.0055, 100), (28.1005, 100)]]
    pq.write_table(pa.Table.from_pylist(rows), run / "ais_at_scene.parquet")
    reads = audit_reads(monkeypatch, limit=1024)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    trial.main(["compare", "--scene", scene, "--config", str(config)])
    summary = json.loads(capsys.readouterr().out)
    assert (summary["yolo_count"], summary["cfar_count"], summary["cfar_yolo_intersection"],
            summary["yolo_only"], summary["cfar_only"]) == (2, 1, 1, 1, 0)
    assert summary["ais_recall"]["overall"]["eligible_ships"] == 1
    assert summary["ais_recall"]["overall"]["yolo_recall"] == 1
    assert summary["ais_recall"]["overall"]["cfar_recall"] == 0
    assert summary["ais_recall"]["length_ge_50m"]["yolo_recall"] == 1
    assert summary["examples_shown"] == 2
    assert summary["sea_mask_excluded"] == {"yolo": 2, "cfar": 1, "ais": 1}
    assert str(run / "mask.tif") in summary["input_files"]
    assert len(reads) == 10  # 5 detector-mask samples + 2 AIS masks + 1 power + 2 crops.
    with Image.open(run / "yolo_compare.png") as image:
        assert image.size == (6 * 160, 4 * (160 + 42))
        assert image.info["scene_id"] == scene
        assert image.info["examples_shown"] == "2"
    with pytest.raises(FileExistsError):
        trial.compare(scene, tmp_path, config)


def test_compare_missing_inputs_and_foreign_scene(tmp_path):
    scene, run, config, weights = tiny_scene(tmp_path)
    trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    summary = trial.compare(scene, tmp_path, config)
    assert summary["cfar_available"] is False
    assert summary["ais_available"] is False
    assert summary["cfar_yolo_intersection"] is None
    assert "unavailable" in summary["ais_unavailable_reason"]
    foreign = trial.scene_metadata("S1C_IW_GRDH_1SDV_20261128T042050_20261128T042115_010532_0150E8_2931")
    path = run / "foreign.geojson"
    path.write_text(json.dumps(dict(type="FeatureCollection", **foreign, features=[])))
    with pytest.raises(ValueError, match="disagrees"):
        trial.read_features(path, trial.scene_metadata(scene))


def test_compare_requires_preprocess_mask(tmp_path):
    scene, run, config, weights = tiny_scene(tmp_path)
    trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    (run / "mask.tif").unlink()
    with pytest.raises(FileNotFoundError, match="mask.tif"):
        trial.compare(scene, tmp_path, config)
    assert not list(run.glob("yolo_compare*"))


@pytest.mark.parametrize("band, count", [(1, 2), (2, 1)])
def test_band_and_tag_cli_preserve_existing_outputs(tmp_path, monkeypatch, capsys, band, count):
    scene, run, config, weights = tiny_scene(tmp_path)
    with rasterio.open(run / "sigma0.tif", "r+") as source:
        source.write(np.array([[10 ** (-8 / 10)]], dtype="float32"), 2,
                     window=rasterio.windows.Window(12, 6, 1, 1))
    originals = ["detections_yolo.geojson", "detections_yolo.summary.json",
                 "yolo_compare.png", "yolo_compare.summary.json"]
    for name in originals:
        (run / name).write_bytes(b"existing untagged artifact")
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    seen = []

    class BandModel(FakeModel):
        def predict(self, image, settings):
            seen.append((settings["band"], settings["db_range"], image.copy()))
            return super().predict(image, settings)

    monkeypatch.setattr(trial, "GPUModel", lambda weights: BandModel())
    tag = f"sea-band{band}"
    trial.main(["--scene", scene, "--weights", str(weights), "--config", str(config),
                "--tag", tag, "--band", str(band)])
    summary = json.loads(capsys.readouterr().out)
    expected_range = [-25, 0] if band == 1 else [-32, -8]
    assert summary["count"] == count
    assert summary["tag"] == tag
    assert summary["thresholds"]["band"] == band
    assert summary["thresholds"]["db_range"] == expected_range
    assert all((b, bounds) == (band, expected_range) for b, bounds, image in seen)
    assert seen[0][2][6, 12, 0] == 255
    if band == 2:
        assert seen[0][2][0, 0, 0] == 21  # -30dB -> (2/24)*255 -> 21
    # Comparison inherits the chosen band/range from this trial's summary.
    trial.main(["compare", "--scene", scene, "--config", str(config), "--tag", tag])
    compared = json.loads(capsys.readouterr().out)
    assert compared["yolo_count"] == count
    assert compared["thresholds"]["band"] == band
    assert compared["thresholds"]["db_range"] == expected_range
    expected = [f"detections_yolo.{tag}.geojson", f"detections_yolo.{tag}.summary.json",
                f"yolo_compare.{tag}.png", f"yolo_compare.{tag}.summary.json"]
    before = {name: (run / name).read_bytes() for name in originals + expected}
    with pytest.raises(FileExistsError):
        trial.infer(scene, tmp_path, weights, config, model=BandModel(), tag=tag, band=band)
    with pytest.raises(FileExistsError):
        trial.compare(scene, tmp_path, config, tag=tag)
    assert all((run / name).read_bytes() == content for name, content in before.items())
    assert all((run / name).read_bytes() == b"existing untagged artifact" for name in originals)


@pytest.mark.parametrize("tag", ["", "../escape", "a/b", "bad tag", "x\n"])
def test_invalid_tags_never_publish(tmp_path, tag):
    scene, run, config, weights = tiny_scene(tmp_path)
    with pytest.raises(ValueError, match="tag"):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel(), tag=tag)
    with pytest.raises(ValueError, match="tag"):
        trial.compare(scene, tmp_path, config, tag=tag)
    assert not list(run.glob("*yolo*"))


def test_vh_render_hand_values():
    settings = trial.load_settings(band=2)
    rgb, valid = trial.render_tile(np.array([[1e-4, 1e-2, 1.0]]), settings["db_range"])
    assert valid.all()
    assert rgb[0, :, 0].tolist() == [0, 128, 255]  # -40,-20,0 clipped to -32..-8
