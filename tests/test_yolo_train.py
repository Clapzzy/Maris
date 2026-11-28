import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image
import pytest

from maris import yolo_train as train

FIXTURE = json.loads((Path(__file__).parent / "fixtures/yolo_train/cases.json").read_text())


def tiny_source(tmp_path):
    source = tmp_path / "train/source"
    for split, names in FIXTURE["splits"].items():
        for name in names:
            image = source / split / "images" / (name + ".png")
            label = source / split / "labels" / (name + ".txt")
            image.parent.mkdir(parents=True, exist_ok=True)
            label.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(np.array(FIXTURE["image"], dtype="uint8")).save(image)
            label.write_text(FIXTURE["label"])
    return source


def test_inventory_preserves_splits_and_selects_only_vv(tmp_path):
    source = tiny_source(tmp_path)
    result = train.inspect_source(source, tmp_path)
    assert result["images"] == dict(train=1, val=1, test=1)
    assert result["shared_train_val_scenes"] == []
    assert result["parent_scenes"] == dict(train=["01"], val=["11"], test=["15"])


def test_heldout_and_symlink_refused(tmp_path):
    source = tiny_source(tmp_path)
    with pytest.raises(ValueError, match="beneath"):
        train.inspect_source(tmp_path / "labels", tmp_path)
    label = source / "train/labels/01_1_1_VV.txt"
    label.unlink()
    heldout = tmp_path / "labels/heldout.txt"
    heldout.parent.mkdir()
    heldout.write_text(FIXTURE["label"])
    label.symlink_to(heldout)
    with pytest.raises(ValueError, match="beneath"):
        train.inventory(source, tmp_path)


def test_unpack_only_images_and_labels_no_overwrite(tmp_path):
    source = tiny_source(tmp_path)
    archive = tmp_path / "train/tiny.zip"
    with ZipFile(archive, "w") as z:
        for item in source.rglob("*"):
            if item.is_file():
                z.write(item, item.relative_to(source))
        z.writestr("download.txt", "excluded helper")
        z.writestr("train/labels.cache", "excluded pickle")
        z.writestr("../outside.txt", "excluded traversal")
    output = tmp_path / "train/unpacked"
    train.unpack_source(archive, output, tmp_path)
    assert train.inspect_source(output, tmp_path)["images"] == dict(train=1, val=1, test=1)
    assert not (output / "download.txt").exists()
    assert not (output / "train/labels.cache").exists()
    with pytest.raises(FileExistsError):
        train.unpack_source(archive, output, tmp_path)


def test_missing_labels_and_duplicate_chip_refused(tmp_path):
    source = tiny_source(tmp_path)
    label = source / "train/labels/01_1_1_VV.txt"
    label.unlink()
    with pytest.raises(ValueError, match="missing label"):
        train.inventory(source, tmp_path)
    label.write_text("")
    image = source / "valid/images/01_1_1_VV.png"
    Image.fromarray(np.zeros((2, 4), dtype="uint8")).save(image)
    (source / "valid/labels/01_1_1_VV.txt").write_text("")
    with pytest.raises(ValueError, match="multiple splits"):
        train.inventory(source, tmp_path)


def fixture_config(tmp_path, size=2):
    import yaml
    config = yaml.safe_load((Path(train.__file__).resolve().parents[1] / "config.yaml").read_text())
    config["yolo_train"]["tile_size_px"] = size
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    return path


def test_prepare_tile_boxes_rgb_split_and_no_overwrite(tmp_path):
    source = tiny_source(tmp_path)
    output = tmp_path / "train/prepared"
    result = train.prepare(source, output, tmp_path, fixture_config(tmp_path))
    assert result["counts"]["train"] == 2
    assert result["counts"]["val_boxes"] == 2
    labels = sorted((output / "labels/train").glob("*.txt"))
    assert [p.read_text().strip() for p in labels] == FIXTURE["tile_labels"]
    manifest = json.loads((output / "manifest.json").read_text())
    assert len(manifest) == 6
    for entry in manifest:
        image = np.array(Image.open(output / entry["image"]))
        assert image.shape == (2, 2, 3)
        for band in range(3):
            np.testing.assert_array_equal(image[:, :, band], np.array(FIXTURE["image"])[:, entry["window_xywh"][0]:][:, :2])
        assert '/'+train.SPLITS[entry['split']]+'/' in entry['source_image']
    before = (output / "prepare.summary.json").read_bytes()
    with pytest.raises(FileExistsError):
        train.prepare(source, output, tmp_path)
    assert (output / "prepare.summary.json").read_bytes() == before


def test_sigma0_uses_exact_trial_rendering_and_nodata(tmp_path):
    import rasterio
    from rasterio.transform import from_origin
    settings = train.load_settings()
    path = tmp_path / "VV.tif"
    with rasterio.open(path, "w", driver="GTiff", height=1, width=4, count=1,
                       dtype="float64", transform=from_origin(28, 44, 10, 10)) as dst:
        dst.write(np.array(FIXTURE["power"], dtype="float64"), 1)
    np.testing.assert_array_equal(train.read_gray(path, "sigma0", settings), FIXTURE["gray"])
    with rasterio.open(path, "r+") as dst:
        dst.nodata = 1.0
    assert train.read_gray(path, "sigma0", settings)[0, -1] == 0
    with pytest.raises(ValueError, match="uint8"):
        train.read_gray(path, "uint8", settings)


def test_histogram_matching_hand_cdf_and_prepare_provenance(tmp_path):
    counts = np.bincount(FIXTURE["hist_target"], minlength=256)
    actual = train.match_histogram(np.array(FIXTURE["hist_source"], dtype="uint8"), counts)
    np.testing.assert_array_equal(actual, FIXTURE["hist_expected"])
    source = tiny_source(tmp_path)
    reference = tmp_path / "train/reference.json"
    reference.write_text(json.dumps(dict(counts=counts.tolist())))
    result = train.prepare(source, tmp_path / "train/matched", tmp_path,
                           fixture_config(tmp_path), histogram_reference=reference)
    assert result["histogram_reference"]["file"] == str(reference)
    assert len(result["histogram_reference"]["sha256"]) == 64
    for invalid in ([0]*256, [1, 2], [float('nan')]*256):
        with pytest.raises(ValueError, match="histogram reference"):
            train.match_histogram(np.zeros((2, 2), dtype="uint8"), invalid)
    test_reference = source / "test/reference.json"
    test_reference.write_text(reference.read_text())
    with pytest.raises(ValueError, match="validation/test"):
        train.prepare(source, tmp_path / "train/bad", tmp_path, histogram_reference=test_reference)


def test_empty_background_edge_padding_and_rounding(tmp_path):
    source = tiny_source(tmp_path)
    (source / "train/labels/01_1_1_VV.txt").write_text("")
    (source / "valid/labels/11_1_1_VV.txt").write_text("0 0.99 0.5 0.02001 1\n")
    output = tmp_path / "train/padded"
    result = train.prepare(source, output, tmp_path, fixture_config(tmp_path, size=3))
    assert result["counts"]["train_backgrounds"] == 2
    assert result["rounded_source_boxes_clipped"] == 1
    image = np.array(Image.open(output / "images/train/01_1_1_VV_0_3.png"))
    np.testing.assert_array_equal(image[:2, 0, 0], [255, 255])
    assert not image[2].any() and not image[:, 1:].any()
    (source / "valid/labels/11_1_1_VV.txt").write_text("0 0.99 0.5 0.2 1\n")
    with pytest.raises(ValueError, match="rounding tolerance"):
        train.prepare(source, tmp_path / "train/invalid", tmp_path, fixture_config(tmp_path))


def test_prepare_cli_and_config_rendering_agreement(tmp_path, monkeypatch, capsys):
    source = tiny_source(tmp_path)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    train.main(["prepare", "--source", str(source), "--config", str(fixture_config(tmp_path))])
    assert json.loads(capsys.readouterr().out)["status"] == "complete"
    import yaml
    path = fixture_config(tmp_path)
    config = yaml.safe_load(path.read_text())
    config["yolo_train"]["vv_db_range"] = [-20, 0]
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match="match yolo_trial"):
        train.load_settings(path)


def test_prepare_drops_degenerate_boxes_and_records_each_source_file(tmp_path):
    source = tiny_source(tmp_path)
    bad = source / "train/labels/01_1_1_VV.txt"
    bad.write_text(FIXTURE["degenerate_labels"])
    output = tmp_path / "train/prepared"
    result = train.prepare(source, output, tmp_path, fixture_config(tmp_path, size=4))
    assert result["dropped_source_boxes"] == 6
    assert result["dropped_source_boxes_by_file"] == {"train/labels/01_1_1_VV.txt": 6}
    assert result["dropped_tile_boxes"] == 0
    assert result["dropped_tile_boxes_by_file"] == {}
    assert result["rounded_source_boxes_clipped"] == 1
    assert result["counts"]["train_boxes"] == 2  # Includes the exactly 1x1 px box.
    assert (output / "labels/train/01_1_1_VV_0_0.txt").read_text() == (
        "0 0.5 0.25 0.5 0.5\n0 0.125 0.125 0.25 0.25\n")
    assert json.loads((output / "prepare.summary.json").read_text()) == result
    assert bad.read_text() == FIXTURE["degenerate_labels"]


def test_prepare_drops_subpixel_tile_fragments_and_records_file(tmp_path):
    source = tiny_source(tmp_path)
    (source / "train/labels/01_1_1_VV.txt").write_text(FIXTURE["tile_sliver_label"])
    output = tmp_path / "train/prepared"
    result = train.prepare(source, output, tmp_path, fixture_config(tmp_path))
    assert result["dropped_source_boxes"] == 0
    assert result["dropped_tile_boxes"] == 1
    assert result["dropped_tile_boxes_by_file"] == {"train/labels/01_1_1_VV.txt": 1}
    assert result["counts"]["train_boxes"] == 1
    assert result["counts"]["train_backgrounds"] == 1
    labels = sorted((output / "labels/train").glob("*.txt"))
    assert [p.read_text() for p in labels] == ["", FIXTURE["tile_sliver_expected"]]


@pytest.mark.parametrize("row", [
    "0 0.5 0.5 0", "ship 0.5 0.5 0 0", "1 0.5 0.5 0 0",
    "0 nan 0.5 0 0", "0 0.5 0.5 inf 0", "0 -0.1 0.5 0 0",
    "0 0.5 0.5 -0.1 0", "0 0.5 0.5 1.1 0", "0 0.99 0.5 0.2 0",
])
def test_prepare_still_aborts_on_malformed_rows(tmp_path, row):
    source = tiny_source(tmp_path)
    (source / "train/labels/01_1_1_VV.txt").write_text(row + "\n")
    output = tmp_path / "train/prepared"
    with pytest.raises(ValueError):
        train.prepare(source, output, tmp_path, fixture_config(tmp_path))
    assert not (output / "prepare.summary.json").exists()


class FakeTrainer:
    def __init__(self, metric=.625):
        self.metric = metric
        self.calls = []

    def run(self, model, dataset, run, settings):
        self.calls.append((model, dataset, run, settings.copy()))
        # These fixture expectations come from config/task, not GPU code.
        assert settings['batch'] == 2
        assert settings['tile_size_px'] == 2
        assert settings['amp'] is False and settings['cache'] is False
        checkpoint = run / 'fit/weights/best.pt'
        checkpoint.parent.mkdir(parents=True)
        checkpoint.write_bytes(b'fake best checkpoint; never a real torch model')
        return dict(checkpoint=checkpoint, map50=self.metric, epochs_completed=3,
                    training_seconds=120, gpu='fixture GPU; no CUDA used')


def ready_for_training(tmp_path):
    source = tiny_source(tmp_path)
    output = tmp_path / 'train/prepared'
    config = fixture_config(tmp_path)
    train.prepare(source, output, tmp_path, config)
    weights = tmp_path / 'fake.pt'
    weights.write_bytes(b'fixture model')
    return weights, output / 'dataset.yaml', config


def test_fake_training_best_validation_summary_and_no_torch(tmp_path, monkeypatch):
    import builtins
    weights, dataset, config = ready_for_training(tmp_path)
    original_import = builtins.__import__

    def no_torch(name, *args, **kwargs):
        assert name.split('.')[0] not in ('torch', 'ultralytics'), 'torch must stay outside main suite'
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', no_torch)
    fake = FakeTrainer()
    result = train.train_run(weights, dataset, tmp_path, 'fixture', config,
                             epochs=100, minutes=30, device='1', trainer=fake)
    assert result['map50'] == .625
    assert result['epochs'] == 3 and result['epochs_requested'] == 100
    assert result['minutes'] == 2 and result['minutes_requested'] == 30
    assert result['validation_split'] == 'val (mirror valid/)'
    assert result['validation_manifest_filter'] == dict(split='val')
    assert result['gpu'] == 'fixture GPU; no CUDA used'
    assert fake.calls[0][3]['device'] == '1'
    best = tmp_path / 'models/yolo_ft/fixture/best.pt'
    assert best.read_bytes() == b'fake best checkpoint; never a real torch model'
    summary_file = best.parent / 'train.summary.json'
    assert json.loads(summary_file.read_text()) == result
    before = best.read_bytes(), summary_file.read_bytes()
    with pytest.raises(FileExistsError):
        train.train_run(weights, dataset, tmp_path, 'fixture', config, trainer=fake)
    assert (best.read_bytes(), summary_file.read_bytes()) == before
    assert len(fake.calls) == 1


def test_training_bad_yaml_and_heldout_additions_rejected(tmp_path):
    import yaml
    weights, dataset, config = ready_for_training(tmp_path)
    document = yaml.safe_load(dataset.read_text())
    document['train'] = 'images/test'
    dataset.write_text(yaml.safe_dump(document))
    fake = FakeTrainer()
    with pytest.raises(ValueError, match='layout'):
        train.train_run(weights, dataset, tmp_path, 'bad-yaml', config, trainer=fake)
    document['train'] = 'images/train'
    dataset.write_text(yaml.safe_dump(document))
    (dataset.parent / 'images/train/extra.png').write_bytes(b'untracked test image')
    with pytest.raises(ValueError, match='differ from manifest'):
        train.train_run(weights, dataset, tmp_path, 'bad-image', config, trainer=fake)
    assert not fake.calls
    assert not (tmp_path / 'models/yolo_ft').exists()


def test_training_failure_honest_and_real_adapter_requires_isolation(tmp_path, monkeypatch):
    weights, dataset, config = ready_for_training(tmp_path)
    with pytest.raises(ValueError, match='invalid metrics'):
        train.train_run(weights, dataset, tmp_path, 'invalid', config, trainer=FakeTrainer(float('nan')))
    output = tmp_path / 'models/yolo_ft/invalid'
    assert not (output / 'best.pt').exists()
    assert not (output / 'train.summary.json').exists()
    assert json.loads((output / 'train.failure.json').read_text())['status'] == 'failed'
    import sys
    monkeypatch.setattr(sys, 'prefix', str(tmp_path / '.venv'))
    with pytest.raises(RuntimeError, match='requires .venv-yolo'):
        train.train_run(weights, dataset, tmp_path, 'main-env', config)
    assert not (tmp_path / 'models/yolo_ft/main-env/best.pt').exists()


@pytest.mark.parametrize('overrides', [dict(epochs=0), dict(batch=-1), dict(minutes=float('nan')),
    dict(minutes=0), dict(device='cpu'), dict(device='0,1')])
def test_invalid_training_controls_fail_before_trainer(tmp_path, overrides):
    weights, dataset, config = ready_for_training(tmp_path)
    fake = FakeTrainer()
    with pytest.raises(ValueError):
        train.train_run(weights, dataset, tmp_path, 'bad-controls', config, trainer=fake, **overrides)
    assert not fake.calls


def test_train_cli_passes_requested_model_epochs_and_device(tmp_path, monkeypatch, capsys):
    weights, dataset, config = ready_for_training(tmp_path)
    fake = FakeTrainer()
    monkeypatch.setenv('MARIS_DATA', str(tmp_path))
    monkeypatch.setattr(train, 'GPUTrainer', lambda: fake)
    train.main(['train', '--model', str(weights), '--dataset', str(dataset), '--config', str(config),
                '--epochs', '50', '--minutes', '30', '--device', '1', '--run', 'cli'])
    result = json.loads(capsys.readouterr().out)
    assert result['epochs_requested'] == 50
    assert fake.calls[0][0] == weights
    assert result['settings']['device'] == '1'


def test_real_adapter_with_fake_cuda_and_ultralytics(tmp_path, monkeypatch):
    # Exercise adapter argument names/metric source without importing real torch.
    import sys
    from types import SimpleNamespace
    weights, dataset, config = ready_for_training(tmp_path)
    for name in ('YOLO_OFFLINE', 'YOLO_AUTOINSTALL', 'YOLO_CONFIG_DIR'):
        monkeypatch.setenv(name, '')  # Restore adapter environment changes after test.
    calls = []
    memory_caps = []
    fake_cuda = SimpleNamespace(is_available=lambda: True, device_count=lambda: 2,
        set_device=lambda d: calls.append(('device', d)),
        get_device_properties=lambda d: SimpleNamespace(total_memory=8*1024**3),
        set_per_process_memory_fraction=lambda fraction, d: memory_caps.append((fraction, d)),
        reset_peak_memory_stats=lambda d: None, get_device_name=lambda d: 'fake RTX 3060 Ti',
        max_memory_reserved=lambda d: 6*1024**3)

    class FakeYOLO:
        def __init__(self, path, task):
            self.path = path
            assert task == 'detect'

        def add_callback(self, event, callback):
            assert event == 'on_train_epoch_end'
            before_limit = SimpleNamespace(epoch=98, stop=False)
            at_limit = SimpleNamespace(epoch=99, stop=False)
            callback(before_limit)
            callback(at_limit)
            assert before_limit.stop is False and at_limit.stop is True

        def train(self, **kwargs):
            calls.append(('train', self.path, kwargs))
            run = Path(kwargs['project'])
            checkpoint = run / 'fit/weights/best.pt'
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_bytes(b'fake saved BEST')
            (run / 'fit/results.csv').write_text('epoch,metrics/mAP50(B)\n1,0.1\n2,0.2\n3,0.3\n')

        def val(self, **kwargs):
            calls.append(('val', self.path, kwargs))
            assert Path(self.path).name == 'best.pt'
            assert kwargs['split'] == 'val' and kwargs['save_json'] is False
            return SimpleNamespace(box=SimpleNamespace(map50=.625))

    monkeypatch.setattr(sys, 'prefix', str(tmp_path / '.venv-yolo'))
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(cuda=fake_cuda))
    integrations = {'sync': True, 'wandb': True}
    monkeypatch.setitem(sys.modules, 'ultralytics', SimpleNamespace(YOLO=FakeYOLO, settings=integrations))
    result = train.train_run(weights, dataset, tmp_path, 'adapter', config, device='1')
    training_call = next(item for item in calls if item[0] == 'train')
    assert training_call[2]['time'] == .5
    assert training_call[2]['batch'] == 2
    assert training_call[2]['amp'] is False
    assert training_call[2]['save'] is True and training_call[2]['resume'] is False
    assert memory_caps == [(7/8, 1)]
    assert result['map50'] == .625 and result['epochs'] == 3
    assert result['peak_vram_reserved_gib'] == 6
    assert result['gpu'] == 'fake RTX 3060 Ti'
    assert integrations == {'sync': False, 'wandb': False}
