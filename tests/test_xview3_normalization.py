import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
import yaml

from maris import xview3_trial as trial
from test_xview3_trial import tiny_scene, FakeModel, audit_reads

FIXTURE = json.loads((Path(__file__).parent / "fixtures/xview3_trial/normalization.json").read_text())


def test_quality_mask_and_optional_clip_hand_values():
    settings = trial.load_settings()
    excluded = np.array(FIXTURE["excluded"])
    image, valid = trial.normalize(FIXTURE["power"], settings, excluded=excluded)
    np.testing.assert_allclose(image, FIXTURE["normalized"], atol=1e-6)
    np.testing.assert_array_equal(valid, FIXTURE["valid"])
    image, valid = trial.normalize(FIXTURE["power"], dict(settings, db_clip_range=FIXTURE["clip_range"]),
                                   excluded=excluded)
    np.testing.assert_allclose(image, FIXTURE["clipped"], atol=1e-6)
    np.testing.assert_array_equal(valid, FIXTURE["valid"])


def test_masked_band_cannot_leak_hidden_power():
    power = np.ma.array(FIXTURE["power"], mask=[[[False, True, False]], [[False, False, False]]])
    image, valid = trial.normalize(power, trial.load_settings())
    assert image[0, 0, 1] == 0 and image[1, 0, 1] == pytest.approx(8/3)
    assert not valid[0, 1]


@pytest.mark.parametrize("excluded", [[[0, 1, 0]], [[True]], [True, False, True]])
def test_quality_exclusion_requires_aligned_boolean_mask(excluded):
    with pytest.raises(ValueError, match="quality exclusion"):
        trial.normalize(FIXTURE["power"], trial.load_settings(), excluded=excluded)


@pytest.mark.parametrize("clip", [[0, -40], [-40, -40], [float("nan"), 0], [False, 0], [-40], "auto"])
def test_reject_bad_clip_settings(tmp_path, clip):
    config = yaml.safe_load((trial.ROOT / "config.yaml").read_text())
    config["xview3_trial"]["db_clip_range"] = clip
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match="db_clip_range"):
        trial.load_settings(path)


QUALITY = json.loads((Path(__file__).parent / "fixtures/xview3_trial/noise_quality.json").read_text())


@pytest.mark.parametrize("tags,band_tags", [
    (QUALITY["partial"], {}),
    ({"thermal_noise_removal": "not applied"}, {}),
    ({}, {"thermal_noise_removal": "partial"}),
    ({"thermal_noise_removal": "applied"}, {"noise_assessment": json.dumps(QUALITY["skipped"])}),
])
def test_known_uncorrected_input_rejected_before_model_load(tmp_path, monkeypatch, tags, band_tags):
    scene, run, config, weights = tiny_scene(tmp_path)
    with rasterio.open(run / "sigma0.tif", "r+") as source:
        source.update_tags(**tags)
        source.update_tags(1, **band_tags)
    def forbidden(*args, **kwargs):
        pytest.fail("unsafe raster reached model loading")
    monkeypatch.setattr(trial, "load_models", forbidden)
    with pytest.raises(ValueError, match="use CFAR"):
        trial.infer(scene, tmp_path, weights, config)
    assert not list(run.glob("*xview3*"))


def test_isolated_quality_override_is_recorded_and_does_not_edit_input(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    audit_reads(monkeypatch)
    with rasterio.open(run / "sigma0.tif", "r+") as source:
        source.update_tags(**QUALITY["partial"])
        source.update_tags(1, noise_assessment=json.dumps(QUALITY["skipped"]))
    before = (run / "sigma0.tif").read_bytes()
    values = yaml.safe_load(config.read_text())
    values["xview3_trial"]["reject_uncorrected_noise"] = False
    config.write_text(yaml.safe_dump(values))
    result = trial.infer(scene, tmp_path, weights, config, model=FakeModel())
    assert result["count"] == 2
    assert result["input_noise_quality"]["known_uncorrected"] is True
    assert result["input_noise_quality"]["rejection_enabled"] is False
    assert result["input_noise_quality"]["bands"]["VV"]["skipped_swaths"] == ["IW2"]
    assert (run / "sigma0.tif").read_bytes() == before


def test_applied_or_unknown_quality_is_reported(tmp_path):
    _, run, _, _ = tiny_scene(tmp_path)
    with rasterio.open(run / "sigma0.tif", "r+") as source:
        quality = trial.noise_quality(source, trial.load_settings())
        assert quality["thermal_noise_removal"] == "unknown"
        source.update_tags(thermal_noise_removal="applied")
        source.update_tags(1, thermal_noise_removal="applied", noise_assessment=json.dumps(QUALITY["applied"]))
        quality = trial.noise_quality(source, trial.load_settings())
        assert quality["thermal_noise_removal"] == "applied"
        assert quality["known_uncorrected"] is False


@pytest.mark.parametrize("value", [None, 0, "false"])
def test_quality_policy_requires_boolean(tmp_path, value):
    config = yaml.safe_load((trial.ROOT / "config.yaml").read_text())
    config["xview3_trial"]["reject_uncorrected_noise"] = value
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match="reject_uncorrected_noise"):
        trial.load_settings(path)


@pytest.mark.parametrize("method", ["xview3", "hybrid"])
def test_pipeline_quality_rejection_publishes_nothing(tmp_path, method):
    from maris import detect
    scene, run, config, _ = tiny_scene(tmp_path)
    with rasterio.open(run / "sigma0.tif", "r+") as source:
        source.update_tags(**QUALITY["partial"])
    with pytest.raises(ValueError, match="use CFAR"):
        detect.detect(scene, tmp_path, config, method=method)
    assert all(not (run / name).exists() for name in detect.OUTPUTS)


@pytest.mark.parametrize("assessment", ["null", "{}", "[3]", "invalid JSON"])
def test_malformed_quality_metadata_cannot_hide_skipped_regions(tmp_path, assessment):
    _, run, _, _ = tiny_scene(tmp_path)
    with rasterio.open(run / "sigma0.tif", "r+") as source:
        source.update_tags(1, noise_assessment=assessment)
        with pytest.raises(ValueError):
            trial.noise_quality(source, trial.load_settings())
