import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
import yaml

from maris import xview3_trial as trial

FIXTURE = json.loads((Path(__file__).parent / "fixtures/xview3_trial/cases.json").read_text())


def test_normalization_hand_values():
    settings = yaml.safe_load((trial.ROOT / "config.yaml").read_text())["xview3_trial"]
    image, valid = trial.normalize(FIXTURE["power"], settings)
    np.testing.assert_allclose(image, FIXTURE["normalized"], atol=1e-6)
    np.testing.assert_array_equal(valid, FIXTURE["valid"])
    image, valid = trial.normalize(np.full((2, 1, 2), np.nan), settings)
    assert not image.any() and not valid.any()
    image, valid = trial.normalize(np.full((2, 1, 2), np.inf), settings)
    assert not image.any() and not valid.any()


def tiny_scene(tmp_path, pixel_size=.0001):
    scene = FIXTURE["scene"]
    run = tmp_path / "runs" / scene
    run.mkdir(parents=True)
    height, width = FIXTURE["raster_shape"]
    power = np.full((2, height, width), .001, dtype="float32")
    for row, col in FIXTURE["bright_vv_pixels"]:
        power[0, row, col] = 1
    sea = np.ones((1, height, width), dtype="uint8")
    sea[:, :, FIXTURE["sea_end_col"]:] = 0
    for name, array in (("sigma0.tif", power), ("mask.tif", sea)):
        with rasterio.open(run / name, "w", driver="GTiff", width=80, height=32,
                count=array.shape[0], dtype=array.dtype, crs="EPSG:4326",
                transform=from_origin(28, 44, pixel_size, pixel_size),
                nodata=float("nan") if name == "sigma0.tif" else None) as dst:
            dst.write(array)
            dst.update_tags(**trial.scene_metadata(scene))
    config = yaml.safe_load((trial.ROOT / "config.yaml").read_text())
    config["xview3_trial"].update(tile_size_px=32, tile_overlap_px=16)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    weights = tmp_path / "fake.weights"
    weights.write_bytes(b"fake model fixture, not a torch checkpoint")
    return scene, run, path, weights


class FakeModel:
    gpu_name = "fixture; no GPU used"

    def predict(self, image, settings):
        assert image.shape == (2, 32, 32)
        return dict(center_mask=np.where(np.isclose(image[0], 8/3), 200., 0.),
            vessel_mask=np.full((32, 32), .9), fishing_mask=np.full((32, 32), .2),
            length_mask=np.full((32, 32), 55.))


def audit_reads(monkeypatch):
    """Guard both readers after grid setup: no unwindowed read can pass."""
    reads = []

    class Guard:
        def __init__(self, source, name):
            self.source, self.name = source, name

        def __getattr__(self, name):
            return getattr(self.source, name)

        def read(self, *args, **kwargs):
            window = kwargs.get("window")
            assert window is not None, "whole-band reads forbidden"
            assert 0 < window.width <= 32 and 0 < window.height <= 32
            reads.append((self.name, window))
            return self.source.read(*args, **kwargs)

    monkeypatch.setattr(trial, "model_grid", lambda stack, source, mask, settings:
        (Guard(source, "sigma0"), Guard(mask, "mask")))
    return reads


def test_windowed_inference_geo_sea_dedup_and_no_overwrite(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    reads = audit_reads(monkeypatch)
    summary = trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert (summary["count"], summary["candidates_before_dedup"]) == (2, 4)
    assert (summary["tiles_total"], summary["tiles_processed"], summary["tiles_skipped"]) == (4, 3, 1)
    assert [name for name, _ in reads].count("sigma0") == 3
    assert [name for name, _ in reads].count("mask") == 4
    collection = json.loads((run / "detections_xview3.geojson").read_text())
    assert collection["scene_id"] == scene
    first = collection["features"][0]
    assert first["geometry"]["coordinates"] == pytest.approx([28.00205, 43.99875])
    props = first["properties"]
    assert props["method"].startswith("xview3:")
    assert props["is_vessel"] is True and props["is_fishing"] is False
    assert props["length_m"] == 55
    assert props["score"] == pytest.approx(200/255)
    before = (run / "detections_xview3.geojson").read_bytes()
    with pytest.raises(FileExistsError, match="overwrite"):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert (run / "detections_xview3.geojson").read_bytes() == before


def test_grid_is_aligned_10m_and_real_warp_is_windowed(tmp_path, monkeypatch):
    from contextlib import ExitStack
    from rasterio.windows import Window
    scene, run, config, weights = tiny_scene(tmp_path)
    settings = trial.load_settings(config)
    with ExitStack() as stack:
        original = stack.enter_context(rasterio.open(run / "sigma0.tif"))
        mask = stack.enter_context(rasterio.open(run / "mask.tif"))
        source, sea = trial.model_grid(stack, original, mask, settings)
        assert source.crs.to_epsg() == 32635  # longitude 28E is UTM zone 35N
        assert source.res == (10, 10)
        assert (source.shape, source.transform) == (sea.shape, sea.transform)
        image, valid = trial.normalize(source.read([1, 2], window=Window(0, 0, 16, 16)), settings)
        assert image.shape == (2, 16, 16) and valid.any()
    # Exercise the genuine warp (the previous test audits every tile read).
    summary = trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert summary["model_grid"]["spacing_m"] == 10


def test_excluded_invalid_centres_and_padding(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    audit_reads(monkeypatch)
    with rasterio.open(run / "mask.tif", "r+") as mask:
        mask.write(np.array([[0]], dtype="uint8"), 1, window=rasterio.windows.Window(20, 12, 1, 1))
    with rasterio.open(run / "sigma0.tif", "r+") as source:
        source.write(np.array([[np.nan]], dtype="float32"), 2,
                     window=rasterio.windows.Window(36, 20, 1, 1))
    # Fake model sees VV peaks even when excluded by land or missing VH.
    summary = trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert summary["count"] == 0
    settings = trial.load_settings(config)
    with rasterio.open(run / "sigma0.tif") as source, rasterio.open(run / "mask.tif") as mask:
        # Clip source dimensions to force a trailing tile narrower than 32.
        class Narrow:
            width, height = 50, 23

            def read(self, *args, **kwargs):
                return source.read(*args, **kwargs)

        detections, counts = trial.infer_windows(Narrow(), mask, FakeModel(), settings)
        assert counts["tiles_total"] == 3
        assert detections == []


@pytest.mark.parametrize("corruption", ["missing", "grid", "scene", "values"])
def test_mask_validation_refuses_publication(tmp_path, corruption):
    scene, run, config, weights = tiny_scene(tmp_path)
    if corruption == "missing":
        (run / "mask.tif").unlink()
    else:
        with rasterio.open(run / "mask.tif", "r+") as mask:
            if corruption == "grid":
                mask.transform = from_origin(27, 44, .0001, .0001)
            elif corruption == "scene":
                mask.update_tags(scene_id="S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7")
            else:
                mask.write(np.full((32, 80), 255, dtype="uint8"), 1)
    with pytest.raises((ValueError, FileNotFoundError)):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert not list(run.glob("detections_xview3*"))


def test_comparison_reuses_helpers_ais_offshore_grid_and_tags(tmp_path, monkeypatch, capsys):
    import hashlib
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pyogrio.raw
    import shapely
    from shapely.geometry import box
    from PIL import Image

    scene, run, config, weights = tiny_scene(tmp_path, pixel_size=.001)
    audit_reads(monkeypatch)
    values = yaml.safe_load(config.read_text())
    values["xview3_trial"]["weights_sha256"] = hashlib.sha256(weights.read_bytes()).hexdigest()
    config.write_text(yaml.safe_dump(values))
    monkeypatch.setattr(trial, "GPUModel", lambda weights, settings: FakeModel())
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    originals = ["detections_xview3.geojson", "detections_xview3.summary.json",
                 "xview3_compare.png", "xview3_compare.summary.json"]
    for name in originals:
        (run / name).write_bytes(b"original artifact")
    trial.main(["--scene", scene, "--weights", str(weights), "--config", str(config), "--tag", "fixture"])
    inferred = json.loads(capsys.readouterr().out)
    assert inferred["count"] == 2 and inferred["tag"] == "fixture"
    path = run / "detections_xview3.fixture.geojson"
    collection = json.loads(path.read_text())
    excluded = dict(collection["features"][0], geometry=dict(type="Point", coordinates=[28.0605, 43.9795]))
    (run / "detect.geojson").write_text(json.dumps(dict(collection,
        features=[collection["features"][0], excluded])))
    path.write_text(json.dumps(dict(collection, features=collection["features"] + [excluded])))
    (tmp_path / "context").mkdir()
    pyogrio.raw.write(str(tmp_path / "context/land.gpkg"),
        shapely.to_wkb([box(27.9, 43.9, 28.002, 44.1)]), [], [],
        driver="GPKG", layer="land", geometry_type="Polygon", crs="EPSG:4326")
    rows = [dict(row, scene_id=scene) for row in FIXTURE["ais_rows"]]
    pq.write_table(pa.Table.from_pylist(rows), run / "ais_at_scene.parquet")
    calls = []
    for name in ("compare_counts", "crop_grid", "example_points"):
        original = getattr(trial.shared, name)

        def spy(*args, _name=name, _original=original, **kwargs):
            calls.append(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(trial.shared, name, spy)
    trial.main(["compare", "--scene", scene, "--config", str(config), "--tag", "fixture"])
    summary = json.loads(capsys.readouterr().out)
    assert calls == ["compare_counts", "example_points", "crop_grid"]
    assert (summary["xview3_count"], summary["cfar_count"], summary["cfar_xview3_intersection"],
            summary["xview3_only"], summary["cfar_only"]) == (2, 1, 1, 1, 0)
    overall = summary["ais_recall"]["overall"]
    assert overall["eligible_ships"] == 3
    assert overall["xview3_recall"] == pytest.approx(2/3)
    assert overall["cfar_recall"] == pytest.approx(1/3)
    assert summary["ais_recall"]["length_ge_50m"]["xview3_recall"] == .5
    assert summary["sea_mask_excluded"] == dict(xview3=1, cfar=1, ais=1)
    assert summary["examples_shown"] == 3
    assert "xView3" in summary["crop_legend"] and "YOLO" not in json.dumps(summary)
    with Image.open(run / "xview3_compare.fixture.png") as image:
        assert image.size == (6*160, 4*(160+42))
        assert image.info["scene_id"] == scene
        assert "red=xView3" in image.info["legend"]
        assert image.info["examples_shown"] == "3"
    before = (run / "xview3_compare.fixture.summary.json").read_bytes()
    with pytest.raises(FileExistsError):
        trial.compare(scene, tmp_path, config, tag="fixture")
    assert (run / "xview3_compare.fixture.summary.json").read_bytes() == before
    assert all((run / name).read_bytes() == b"original artifact" for name in originals)


def test_missing_references_are_unavailable_and_foreign_scene_refused(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    audit_reads(monkeypatch)
    trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    summary = trial.compare(scene, tmp_path, config)
    assert summary["cfar_available"] is False and summary["ais_available"] is False
    assert summary["cfar_count"] is None and summary["cfar_xview3_intersection"] is None
    assert summary["ais_recall"] is None
    assert "unavailable" in summary["ais_unavailable_reason"]
    path = run / "detections_xview3.foreign.geojson"
    collection = json.loads((run / "detections_xview3.geojson").read_text())
    collection["scene_id"] = "S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7"
    path.write_text(json.dumps(collection))
    with pytest.raises(ValueError, match="disagrees"):
        trial.compare(scene, tmp_path, config, tag="foreign")
    assert not list(run.glob("xview3_compare.foreign*"))


@pytest.mark.parametrize("tag", ["", "../escape", "a/b", "bad tag"])
def test_invalid_tags_never_publish(tmp_path, tag):
    scene, run, config, weights = tiny_scene(tmp_path)
    with pytest.raises(ValueError, match="tag"):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel(), tag=tag)
    with pytest.raises(ValueError, match="tag"):
        trial.compare(scene, tmp_path, config, tag=tag)
    assert not list(run.glob("*xview3*"))


def test_checksum_and_cli_errors_publish_nothing(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    with pytest.raises(ValueError, match="checksum"):
        trial.infer(scene, tmp_path, weights, config)
    with pytest.raises(SystemExit) as error:
        trial.main(["--scene", scene, "--weights", str(weights), "--config", str(config)])
    assert error.value.code == 1
    assert not list(run.glob("detections_xview3*"))


def test_projected_pixel_centre_to_geographic_point():
    from types import SimpleNamespace
    # UTM35N central meridian 27E, equator: false easting 500000m, northing0m.
    # Pixel (0,0)'s centre is (499995+5, 5-5) = (500000,0).
    source = SimpleNamespace(crs="EPSG:32635", transform=from_origin(499995, 5, 10, 10))
    features = trial.detection_features([dict(row=0, col=0, score=.8)], source,
        trial.scene_metadata(FIXTURE["scene"]), "fixture")
    assert features[0]["geometry"]["coordinates"] == pytest.approx([27, 0], abs=1e-10)


def test_import_does_not_load_torch():
    import subprocess
    import sys
    subprocess.run([sys.executable, "-c",
        "import sys; import maris.xview3_trial; assert 'torch' not in sys.modules"], check=True)


def test_candidate_cap_invalid_model_and_rss_never_publish(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    audit_reads(monkeypatch)
    values = yaml.safe_load(config.read_text())
    values["xview3_trial"]["max_candidates"] = 1
    config.write_text(yaml.safe_dump(values))
    with pytest.raises(RuntimeError, match="candidate"):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    values["xview3_trial"]["max_candidates"] = 200
    config.write_text(yaml.safe_dump(values))

    class Bad(FakeModel):
        def predict(self, image, settings):
            result = super().predict(image, settings)
            result["length_mask"][0, 0] = np.nan
            return result

    with pytest.raises(ValueError, match="length_mask"):
        trial.infer(scene, tmp_path, weights, config, model=Bad())
    values["xview3_trial"]["peak_rss_limit_mb"] = .001
    config.write_text(yaml.safe_dump(values))
    with pytest.raises(RuntimeError, match="RSS"):
        trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert not list(run.glob("detections_xview3*"))
