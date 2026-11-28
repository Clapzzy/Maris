import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from maris import classify as c

FIX = json.loads((Path(__file__).parent / 'fixtures/classify/cases.json').read_text())


def tiny_source(tmp_path, scenes=1):
    source = tmp_path / 'train/source'
    source.mkdir(parents=True)
    for index in range(scenes):
        scene = FIX['scene'][:-4] + f'{index:04X}'
        ships = []
        with ZipFile(source / (scene + '.zip'), 'w') as z:
            for k, code in enumerate(FIX['ais_types']):
                ships.append(f'<ship><SARShipInformation><Center_x>{k}</Center_x><Center_y>0</Center_y>'
                             f'</SARShipInformation><AISShipInformation><Ship_Type>{code}</Ship_Type>'
                             '</AISShipInformation></ship>')
                with rasterio.MemoryFile() as mem:
                    with mem.open(driver='GTiff', width=2, height=2, count=2, dtype='float32',
                                  transform=from_origin(0, 10, 10, 10)) as ds:
                        ds.write(np.array(FIX['power_vh_vv'], dtype='float32'))
                    z.writestr(f'Patch_Cal/Type_x{k}_y0.tif', mem.read())
            z.writestr('Ship.xml', '<ShipList>' + ''.join(ships) + '</ShipList>')
            z.writestr('Metedata.xml', '<Metadata><attrib name="mds1_tx_rx_polar" value="VH"/>'
                       '<attrib name="mds2_tx_rx_polar" value="VV"/></Metadata>')
    return source


def test_inventory_and_class_merging(tmp_path):
    records, skipped = c.inventory(tiny_source(tmp_path), tmp_path)
    assert [row['label'] for row in records] == FIX['merged']
    assert all(row['band_order'] == FIX['source_band_order'] for row in records)
    assert all(row['acquisition_time'] == '2015-09-02T10:25:05+00:00' for row in records)
    assert skipped == {}
    for code in (0, 10, 38, 100):
        with pytest.raises(ValueError, match='unknown AIS'):
            c.merged_class(code)


def test_inventory_refuses_heldout_and_duplicates(tmp_path):
    source = tiny_source(tmp_path)
    with pytest.raises(ValueError, match='beneath'):
        c.inventory(tmp_path / 'labels', tmp_path)
    first = next(source.glob('*.zip'))
    with ZipFile(source / 'nested.zip', 'w') as z:
        z.writestr(first.name, first.read_bytes())
    with pytest.raises(ValueError, match='duplicate source scene'):
        c.inventory(source, tmp_path)


def fixture_config(tmp_path, **overrides):
    import yaml
    document = yaml.safe_load((c.ROOT / 'config.yaml').read_text())
    document['classify'].update(overrides)
    path = tmp_path / 'config.yaml'
    path.write_text(yaml.safe_dump(document))
    return path


def prepare_tiny(tmp_path):
    source = tiny_source(tmp_path, scenes=6)
    prepared = tmp_path / 'train/prepared'
    cfg = fixture_config(tmp_path)
    summary = c.prepare(source, prepared, tmp_path, cfg)
    return prepared, cfg, summary


def test_preparation_scene_splits_pixels_counts_and_immutability(tmp_path):
    from PIL import Image
    prepared, config, summary = prepare_tiny(tmp_path)
    assert summary['counts'] == {'train': dict(cargo=8, tanker=8, fishing=4, other=4),
                                 'val': dict(cargo=2, tanker=2, fishing=1, other=1),
                                 'test': dict(cargo=2, tanker=2, fishing=1, other=1)}
    sets = [set(summary['scenes'][s]) for s in ('train', 'val', 'test')]
    assert not (sets[0] & sets[1] or sets[1] & sets[2] or sets[0] & sets[2])
    _, splits = c.load_prepared(prepared, tmp_path)
    first = splits['train'][0]
    with Image.open(prepared / first['image']) as image:
        assert image.size == (64, 64)
        assert image.info['scene_id'] == first['scene_id']
        pixels = np.array(image)
    np.testing.assert_array_equal(pixels[31:33, 31:33], np.tile(FIX['expected_rgb'], (2, 2, 1)))
    assert pixels.sum() == 4 * sum(FIX['expected_rgb'])
    with pytest.raises(FileExistsError):
        c.prepare(tmp_path / 'train/source', prepared, tmp_path, config)
    assert summary['thresholds']['render'] == c.settings(config)['render']


def test_preparation_rejects_insufficient_scene_coverage(tmp_path):
    with pytest.raises(ValueError, match='three independent'):
        c.prepare(tiny_source(tmp_path), tmp_path / 'train/prepared', tmp_path, fixture_config(tmp_path))
    records = [dict(scene_id=str(i), label='cargo') for i in range(3)]
    with pytest.raises(ValueError, match='cover all four'):
        c.split_scenes(records, c.settings())


def test_hand_counted_metrics():
    result = c.classification_metrics(FIX['truth'], FIX['predicted'])
    assert result['confusion_matrix'] == FIX['confusion']
    assert result['test_accuracy'] == FIX['accuracy']
    assert result['per_class']['cargo'] == dict(precision=0.5, recall=0.5, support=2)
    assert result['per_class']['tanker'] == dict(precision=0.5, recall=1, support=1)
    assert result['per_class']['fishing'] == dict(precision=0, recall=0, support=1)


def test_fake_training_sees_test_only_after_selection(tmp_path):
    prepared, config, _ = prepare_tiny(tmp_path)
    output = tmp_path / 'models/classify/fixture'
    events = []

    class FakeTrainer:
        def __init__(self, path, cfg):
            assert path == prepared

        def fit(self, train, val, out):
            assert {r['split'] for r in train} == {'train'}
            assert {r['split'] for r in val} == {'val'}
            events.append('fit')
            (out / 'model.pt').write_bytes(b'fake checkpoint')
            return dict(best_val_accuracy=0.5)

        def predict(self, test):
            assert events == ['fit']
            assert {r['split'] for r in test} == {'test'}
            events.append('test')
            return [0, 0, 1, 1, 0, 3]  # 5/6; fishing misclassified as cargo.

    result = c.train(prepared, output, tmp_path, config, FakeTrainer)
    assert events == ['fit', 'test']
    assert result['test_accuracy'] == 5/6
    assert result['test_set_file'] == str((prepared / 'test.json').resolve())
    assert result['test_set_sha256'] == c.sha256(prepared / 'test.json')
    assert result['model_sha256'] == c.sha256(output / 'model.pt')
    with pytest.raises(FileExistsError):
        c.train(prepared, output, tmp_path, config, FakeTrainer)


def test_training_rechecks_scene_and_image_integrity(tmp_path):
    prepared, config, _ = prepare_tiny(tmp_path)
    test_file = prepared / 'test.json'
    test = json.loads(test_file.read_text())
    train = json.loads((prepared / 'train.json').read_text())
    test[0]['scene_id'] = train[0]['scene_id']
    test_file.write_text(json.dumps(test))
    with pytest.raises(ValueError, match='multiple splits'):
        c.train(prepared, tmp_path / 'models/classify/bad', tmp_path, config)
    test[0]['scene_id'] = test[1]['scene_id']
    test_file.write_text(json.dumps(test))
    (prepared / test[0]['image']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='checksum'):
        c.load_prepared(prepared, tmp_path)


def test_training_failure_never_publishes_metrics(tmp_path):
    prepared, config, _ = prepare_tiny(tmp_path)
    output = tmp_path / 'models/classify/failure'

    def fail(*args):
        raise RuntimeError('synthetic training failure')

    with pytest.raises(RuntimeError, match='synthetic'):
        c.train(prepared, output, tmp_path, config, fail)
    assert not (output / 'metrics.json').exists()
    assert 'synthetic' in (output / 'train.failure.json').read_text()


def test_prepare_cli(tmp_path, capsys):
    source = tiny_source(tmp_path, scenes=3)
    assert c.main(['prepare', '--source', str(source), '--output', str(tmp_path / 'train/out'),
                   '--data', str(tmp_path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert len(result['scenes']['test']) == 1


def test_fetch_is_bounded_cached_and_exclusive(tmp_path, monkeypatch):
    import io
    import urllib.request
    import yaml
    stream = io.BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr('scene.txt', 'fixture')
    content = stream.getvalue()
    config = fixture_config(tmp_path, source_bytes=len(content))
    requests = []

    class Response(io.BytesIO):
        status = 200

    def open_url(url, timeout):
        requests.append(url)
        return Response(content)

    monkeypatch.setattr(urllib.request, 'urlopen', open_url)
    target = tmp_path / 'train/source.zip'
    c.fetch_source(target, tmp_path, config)
    c.fetch_source(target, tmp_path, config)
    assert len(requests) == 1
    assert target.read_bytes() == content
    cfg = yaml.safe_load(config.read_text())
    cfg['classify']['source_bytes'] = len(content) - 1
    config.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError, match='exceeds probed'):
        c.fetch_source(tmp_path / 'train/oversize.zip', tmp_path, config)
    assert not (tmp_path / 'train/oversize.zip').exists()


def scene_and_model(tmp_path):
    from PIL import Image
    cfg_path = fixture_config(tmp_path)
    cfg = c.settings(cfg_path)
    scene = FIX['scene']
    meta = c.scene_metadata(scene)
    run = tmp_path / 'runs' / scene
    (run / 'chips').mkdir(parents=True)
    features = []
    for k in range(2):
        name = f'chips/ship-{k}.png'
        Image.fromarray(np.zeros((64, 64, 3), dtype='uint8')).save(
            run / name, pnginfo=c.png_metadata(meta))
        features.append(dict(type='Feature', id=f'ship-{k}', geometry=dict(type='Point', coordinates=[29, 44]),
                             properties=dict(meta, chip_path=name, original='preserved')))
    c.write_json(run / 'detect.geojson', dict(meta, type='FeatureCollection', features=features))
    c.write_json(run / 'detect.summary.json', dict(meta, count=2,
                 render_thresholds=dict(preprocess=cfg['render'])))
    model = tmp_path / 'models/classify/fixture'
    model.mkdir(parents=True)
    (model / 'model.pt').write_bytes(b'fake model')
    metrics = c.classification_metrics(FIX['truth'], FIX['predicted'])
    metrics.update(model_sha256=c.sha256(model / 'model.pt'), thresholds=cfg,
                   test_set_file='/fixture/held-out/test.json', test_set_sha256='f'*64)
    c.write_json(model / 'metrics.json', metrics)
    return scene, run, model, cfg_path


def fake_predictor(model_dir, cfg):
    return lambda paths: [[0.1, 0.7, 0.1, 0.1], [0.2, 0.1, 0.6, 0.1]]


def test_apply_fake_model_preserves_input_and_provenance(tmp_path):
    scene, run, model, cfg = scene_and_model(tmp_path)
    original = (run / 'detect.geojson').read_bytes()
    summary = c.apply(scene, model, tmp_path, cfg, fake_predictor)
    result = json.loads((run / 'classify.geojson').read_text())
    assert [f['properties']['type_model'] for f in result['features']] == ['tanker', 'fishing']
    assert [f['properties']['type_model_score'] for f in result['features']] == [0.7, 0.6]
    assert all(f['properties']['original'] == 'preserved' for f in result['features'])
    assert result['scene_id'] == scene
    assert summary['model']['test_accuracy'] == 0.6
    assert summary['model']['test_set_file'] == '/fixture/held-out/test.json'
    assert (run / 'detect.geojson').read_bytes() == original
    with pytest.raises(FileExistsError):
        c.apply(scene, model, tmp_path, cfg, fake_predictor)


@pytest.mark.parametrize('damage', ['stretch', 'scene', 'model', 'chip', 'path', 'scores'])
def test_apply_refuses_mismatched_inputs_before_publication(tmp_path, damage):
    scene, run, model, config = scene_and_model(tmp_path)
    predictor = fake_predictor
    if damage in ('stretch', 'scene'):
        p = run / 'detect.summary.json'
        doc = json.loads(p.read_text())
        if damage == 'stretch':
            doc['render_thresholds']['preprocess']['vv_db_range'] = [-99, 0]
        else:
            doc['scene_id'] = 'wrong'
        p.write_text(json.dumps(doc))
    elif damage == 'model':
        (model / 'model.pt').write_bytes(b'changed')
    elif damage == 'chip':
        from PIL import Image
        Image.fromarray(np.zeros((64, 64, 3), dtype='uint8')).save(run / 'chips/ship-0.png')
    elif damage == 'path':
        p = run / 'detect.geojson'
        doc = json.loads(p.read_text())
        doc['features'][0]['properties']['chip_path'] = '../outside.png'
        p.write_text(json.dumps(doc))
    else:
        predictor = lambda *args: lambda paths: [[float('nan')]*4]*len(paths)
    with pytest.raises(ValueError):
        c.apply(scene, model, tmp_path, config, predictor)
    assert not (run / 'classify.geojson').exists()
    assert not (run / 'classify.summary.json').exists()


def test_apply_collision_during_publish_preserves_other_writer(tmp_path, monkeypatch):
    import os
    scene, run, model, config = scene_and_model(tmp_path)
    original_link = os.link

    def racing_link(source, destination):
        if Path(destination).name == 'classify.summary.json':
            Path(destination).write_text('other writer')
        return original_link(source, destination)

    monkeypatch.setattr(os, 'link', racing_link)
    with pytest.raises(FileExistsError):
        c.apply(scene, model, tmp_path, config, fake_predictor)
    assert not (run / 'classify.geojson').exists()
    assert (run / 'classify.summary.json').read_text() == 'other writer'


def test_apply_empty_scene_does_not_load_predictor(tmp_path):
    scene, run, model, config = scene_and_model(tmp_path)
    p = run / 'detect.geojson'
    document = json.loads(p.read_text())
    document['features'] = []
    p.write_text(json.dumps(document))
    summary = c.apply(scene, model, tmp_path, config, lambda *args: pytest.fail('empty scene model load'))
    assert summary['count'] == 0 and summary['counts'] == {}


def a5000_wrapper(monkeypatch):
    import sys
    monkeypatch.setattr(sys, 'argv', ['a5000_classify', str(c.ROOT)])
    source = (c.ROOT / 'scripts/a5000_classify.sh').read_text().split("<<'PY'\n", 1)[1]
    namespace = dict(__name__='fixture')
    exec(compile(source.rsplit('\nPY', 1)[0], 'a5000_classify.sh', 'exec'), namespace)
    return namespace


@pytest.mark.parametrize('corrupt', [False, True])
def test_a5000_round_trip_and_existing_output_preflight(tmp_path, monkeypatch, capsys, corrupt):
    import os
    import shlex
    import shutil
    import subprocess
    import sys
    prepared, config, summary = prepare_tiny(tmp_path)
    remote_home = tmp_path / 'remote'
    remote_home.mkdir()
    wrapper = a5000_wrapper(monkeypatch)
    calls, remote_work = [], []
    real_run = subprocess.run
    payload = b'fake remotely trained model'

    def remote_run(argv, **kwargs):
        calls.append(argv)
        if argv[0] == 'ssh':
            tokens = shlex.split(argv[-1])
            if tokens[0] == 'python3':
                if tokens[2] == wrapper['ACQUIRE']:
                    remote_work.append(remote_home / tokens[3])
                result = real_run([sys.executable, *tokens[1:]],
                                  env=dict(os.environ, HOME=str(remote_home)), capture_output=True, text=True)
                assert result.returncode == 0, result.stderr
            elif '-m maris.classify train' in argv[-1]:
                model = remote_work[0] / 'data/models/classify/fixture'
                model.mkdir(parents=True)
                (model / 'model.pt').write_bytes(payload)
                test = json.loads((prepared / 'test.json').read_text())
                metrics = c.classification_metrics([c.CLASSES.index(r['label']) for r in test], [0]*len(test))
                metrics.update(model_sha256=c.sha256(model / 'model.pt'),
                               test_set_sha256=c.sha256(prepared / 'test.json'),
                               test_set_file=str(remote_work[0] / 'data/train/prepared/test.json'),
                               thresholds=c.settings(config), source_scenes=summary['scenes'])
                if corrupt:
                    metrics['model_sha256'] = '0'*64
                c.write_json(model / 'metrics.json', metrics)
                c.write_json(model / 'train.summary.json', metrics)
            else:
                assert tokens[2] == wrapper['BOOTSTRAP']
        else:
            assert argv[0] == 'rsync'
            sources = argv[argv.index('--')+1:-1]
            destination = argv[-1]
            if destination.startswith('a5000:'):
                target = remote_home / destination.removeprefix('a5000:')
                target.mkdir(parents=True, exist_ok=True)
                for source in sources:
                    path = Path(source)
                    if path.is_dir():
                        out = target if source.endswith('/') else target / path.name
                        shutil.copytree(path, out, dirs_exist_ok=True)
                    else:
                        shutil.copy2(path, target)
            else:
                for source in sources:
                    shutil.copy2(remote_home / source.removeprefix('a5000:'), destination)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, 'run', remote_run)
    args = ['--data', str(tmp_path), '--prepared', str(prepared), '--config', str(config), '--run', 'fixture']
    if corrupt:
        with pytest.raises(ValueError, match='provenance differs'):
            wrapper['main'](args)
        assert not (tmp_path / 'models/classify/fixture').exists()
        assert remote_work[0].exists()
        assert (remote_home / 'maris/.a5000.lock').exists()
        return
    assert wrapper['main'](args) == 0
    result = json.loads(capsys.readouterr().out)
    assert Path(result['model']).read_bytes() == payload
    returned_metrics = json.loads(Path(result['metrics']).read_text())
    assert returned_metrics['test_set_file'] == str((prepared / 'test.json').resolve())
    assert returned_metrics['remote_test_set_file'].startswith(str(remote_work[0]))
    compute = next(call[-1] for call in calls if '-m maris.classify train' in call[-1])
    assert 'CUDA_VISIBLE_DEVICES=1 ' in compute
    assert 'maris/venv/bin/python' in compute
    assert '--prepared data/train/prepared' in compute
    assert not remote_work[0].exists()
    assert not (remote_home / 'maris/.a5000.lock').exists()
    before = len(calls)
    with pytest.raises(FileExistsError):
        wrapper['main'](args)
    assert len(calls) == before


def test_a5000_bootstrap_never_installs_or_replaces_torch(tmp_path, monkeypatch):
    import importlib
    import subprocess
    import sys
    import types
    wrapper = a5000_wrapper(monkeypatch)
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'requirements-classify.txt').write_text('torch==2.9.1\ntorchvision==0.24.1\n')
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setattr(sys, 'argv', ['bootstrap', 'work'])
    torch = types.SimpleNamespace(__version__='2.9.1+cu128', cuda=types.SimpleNamespace(is_available=lambda: True))
    installs = []

    def imported(name):
        if name == 'torch':
            return torch
        if name == 'torchvision' and not installs:
            raise ModuleNotFoundError('torchvision')
        return types.SimpleNamespace()

    monkeypatch.setattr(importlib, 'import_module', imported)
    monkeypatch.setattr(subprocess, 'run', lambda argv, **kwargs: installs.append(argv))
    exec(wrapper['BOOTSTRAP'], {})
    assert len(installs) == 1
    assert '--no-deps' in installs[0]
    assert installs[0][-1] == 'torchvision==0.24.1'
    assert 'torch==2.9.1' not in installs[0]
    assert installs[0][0] == str(tmp_path / 'maris/bin/uv')
    installs.clear()
    torch.__version__ = '2.9.1+cpu'
    with pytest.raises(RuntimeError, match='refusing to replace torch'):
        exec(wrapper['BOOTSTRAP'], {})
    assert installs == []
