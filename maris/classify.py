"""Scene-disjoint OpenSARShip preparation, training and immutable inference.

Optional torch/torchvision imports occur only in the training/inference adapters.
OpenSARShip Patch_Cal bands are VH,VV; metadata, when populated, is authoritative.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import numpy as np
from PIL import Image
import rasterio
import yaml

from maris.preprocess import ROOT, scene_metadata, sigma0_to_rgb, png_metadata
from maris.scene_id import data_root, canonical, run_dir
from maris.yolo_train import beneath, training_path

CLASSES = ('cargo', 'tanker', 'fishing', 'other')


def write_json(path, value):
    with Path(path).open('x') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def merged_class(code):
    """AIS codes from Ship.xml; undefined/unknown types are excluded, not 'other'."""
    code = int(code)
    if 70 <= code <= 79:
        return 'cargo'
    if 80 <= code <= 89:
        return 'tanker'
    if code == 30:
        return 'fishing'
    if code in (20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 31, 32, 33, 34, 35, 36, 37,
                *range(40, 50), *range(50, 70), *range(90, 100)):
        return 'other'
    raise ValueError(f'unknown AIS ship type: {code}')


def scene_records(files, read, scene, band_order):
    """Read one official scene's Patch_Cal and Ship.xml without extracting paths."""
    metadata = scene_metadata(scene)
    xmls = [name for name in files if Path(name).suffix.lower() == '.xml']
    ship_xml = [name for name in xmls if Path(name).name.lower() == 'ship.xml']
    if len(ship_xml) != 1:
        raise ValueError(f'{scene}: expected one Ship.xml')
    order = list(band_order)
    for name in xmls:
        if name == ship_xml[0]:
            continue
        attrs = {e.get('name'): e.get('value') for e in ET.fromstring(read(name)).iter('attrib')}
        if attrs.get('PRODUCT') and canonical(attrs['PRODUCT']) != scene:
            raise ValueError('metadata product differs from source scene')
        pol = [attrs.get('mds1_tx_rx_polar'), attrs.get('mds2_tx_rx_polar')]
        if set(pol) == {'VV', 'VH'}:
            order = pol
        elif any(value not in (None, '-', '') for value in pol):
            raise ValueError('source metadata does not describe VV/VH')
    if set(order) != {'VV', 'VH'} or len(order) != 2:
        raise ValueError('source requires explicit VV,VH band order')
    labels = {}
    skipped = Counter()
    for ship in ET.fromstring(read(ship_xml[0])).iter('ship'):
        x = ship.findtext('SARShipInformation/Center_x')
        y = ship.findtext('SARShipInformation/Center_y')
        code = ship.findtext('AISShipInformation/Ship_Type')
        key = (int(x), int(y))
        if key in labels:
            raise ValueError('duplicate ship centre')
        try:
            label = merged_class(code)
        except (ValueError, TypeError):
            skipped['unknown_type'] += 1
            continue
        labels[key] = (label, int(code))
    records = []
    for name in sorted(files):
        path = Path(name)
        if path.parent.name.lower() != 'patch_cal' or path.suffix.lower() != '.tif':
            continue
        match = re.search(r'_x(\d+)_y(\d+)$', path.stem)
        if not match:
            raise ValueError(f'unrecognised chip name: {name}')
        key = tuple(map(int, match.groups()))
        if key not in labels:
            skipped['unlabelled_chip'] += 1
            continue
        label, code = labels[key]
        records.append(dict(metadata, source_chip=name, label=label, ais_type=code,
                            band_order=order, centre_xy=list(key)))
    if not records:
        raise ValueError(f'no labelled calibrated chips: {scene}')
    return records, dict(skipped)


def source_scenes(source, data_dir, max_archive_bytes=200_000_000):
    """Yield ZIP scene payloads; ignore SLC/HH and record unsupported RARs."""
    source = training_path(source, data_dir)
    paths = sorted(source.glob('*.zip')) if source.is_dir() else [source]
    for archive in paths:
        training_path(archive, data_dir)
        with ZipFile(archive) as outer:
            nested = [i for i in outer.infolist() if i.filename.endswith(('.zip', '.rar'))]
            if nested:
                for item in nested:
                    scene = Path(item.filename).stem.removesuffix('(1)')
                    if '_IW_GRDH_1SDV_' not in scene or not item.filename.endswith('.zip'):
                        continue
                    canonical(scene)
                    if item.file_size > max_archive_bytes:
                        raise ValueError('oversized nested scene archive')
                    with ZipFile(io.BytesIO(outer.read(item))) as inner:
                        yield scene, inner, f'{archive.name}:{item.filename}'
            else:
                scene = archive.stem
                if '_IW_GRDH_1SDV_' in scene:
                    canonical(scene)
                    yield scene, outer, archive.name


def inventory(source, data_dir, band_order=('VH', 'VV'), max_archive_bytes=200_000_000):
    records, skipped, seen = [], Counter(), set()
    for scene, archive, origin in source_scenes(source, data_dir, max_archive_bytes):
        if scene in seen:
            raise ValueError(f'duplicate source scene: {scene}')
        seen.add(scene)
        rows, exclusions = scene_records(archive.namelist(), archive.read, scene, band_order)
        for row in rows:
            row['source_archive'] = origin
        records.extend(rows)
        skipped.update(exclusions)
    if not records:
        raise ValueError('no usable GRD VV/VH scenes')
    return records, dict(skipped)


def settings(config_path=ROOT / 'config.yaml'):
    config = yaml.safe_load(Path(config_path).read_text())
    cfg = config['classify'].copy()
    cfg['chip_size_px'] = config['detect']['chip_size_px']
    cfg['render'] = {key: config['preprocess'][key] for key in
                     ('vv_db_range', 'vh_db_range', 'difference_db_range')}
    for limits in cfg['render'].values():
        if len(limits) != 2 or not np.isfinite(limits).all() or limits[0] >= limits[1]:
            raise ValueError('invalid classifier render range')
    for key in ('epochs', 'batch_size', 'patience', 'split_attempts', 'max_train_seconds',
                'transfer_timeout_seconds', 'job_timeout_seconds', 'download_timeout_seconds', 'source_bytes', 'max_source_pixels', 'max_scene_archive_bytes'):
        if type(cfg[key]) is not int or cfg[key] <= 0:
            raise ValueError(f'invalid classify.{key}')
    for key in ('seed', 'workers', 'a5000_gpu'):
        if type(cfg[key]) is not int or cfg[key] < 0:
            raise ValueError(f'invalid classify.{key}')
    if not 64 <= cfg['chip_size_px'] <= 128:
        raise ValueError('classifier requires detect.chip_size_px between 64 and 128')
    fractions = np.asarray(cfg['split_fractions'])
    if fractions.shape != (3,) or not np.isfinite(fractions).all() or np.any(fractions <= 0) or not np.isclose(fractions.sum(), 1):
        raise ValueError('invalid split fractions')
    for key in ('imagenet_mean', 'imagenet_std'):
        if len(cfg[key]) != 3 or not np.isfinite(cfg[key]).all():
            raise ValueError(f'invalid classify.{key}')
    if np.any(np.asarray(cfg['imagenet_std']) <= 0):
        raise ValueError('normalization std must be positive')
    if not np.isfinite(cfg['learning_rate']) or cfg['learning_rate'] <= 0:
        raise ValueError('learning rate must be positive')
    if sorted(cfg['source_band_order']) != ['VH', 'VV']:
        raise ValueError('invalid source band order')
    return cfg


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def split_scenes(records, cfg):
    """Search deterministic permutations using labels only, before any training."""
    scenes = sorted({r['scene_id'] for r in records})
    if len(scenes) < 3:
        raise ValueError('at least three independent source scenes required')
    nval = max(1, round(len(scenes) * cfg['split_fractions'][1]))
    ntest = max(1, round(len(scenes) * cfg['split_fractions'][2]))
    if nval + ntest >= len(scenes):
        raise ValueError('split fractions leave no training scenes')
    rng = np.random.default_rng(cfg['seed'])
    for _ in range(cfg['split_attempts']):
        shuffled = list(rng.permutation(scenes))
        mapping = {scene: ('val' if i < nval else 'test' if i < nval + ntest else 'train')
                   for i, scene in enumerate(shuffled)}
        if all({r['label'] for r in records if mapping[r['scene_id']] == split} == set(CLASSES)
               for split in ('train', 'val', 'test')):
            return mapping
    raise ValueError('cannot cover all four classes in scene-disjoint train/val/test; acquire more scenes')


def centre_chip(power, size, render):
    rgb, _ = sigma0_to_rgb(power, render)
    height, width = rgb.shape[1:]
    # Native pixels, detector centre at size//2, black outside the available patch.
    output = np.zeros((size, size, 3), dtype='uint8')
    top, left = height // 2 - size // 2, width // 2 - size // 2
    y1, x1, y2, x2 = max(top, 0), max(left, 0), min(top + size, height), min(left + size, width)
    output[y1-top:y2-top, x1-left:x2-left] = rgb[:, y1:y2, x1:x2].transpose(1, 2, 0)
    return output


def prepare(source, output, data_dir, config_path=ROOT / 'config.yaml'):
    started = time.monotonic()
    cfg = settings(config_path)
    output = training_path(output, data_dir)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'refusing to overwrite {output}')
    rows, skipped = inventory(source, data_dir, cfg['source_band_order'], cfg['max_scene_archive_bytes'])
    mapping = split_scenes(rows, cfg)
    by_source = {(r['scene_id'], r['source_chip']): r for r in rows}
    output.mkdir(parents=True)
    splits = {name: [] for name in ('train', 'val', 'test')}
    for scene, archive, origin in source_scenes(source, data_dir, cfg['max_scene_archive_bytes']):
        for name in archive.namelist():
            row = by_source.get((scene, name))
            if row is None:
                continue
            with rasterio.MemoryFile(archive.read(name)) as mem, mem.open() as ds:
                if ds.count != 2 or ds.dtypes != ('float32', 'float32') or ds.width * ds.height > cfg['max_source_pixels']:
                    raise ValueError('calibrated chip must be bounded two-band float32 power')
                power = ds.read([row['band_order'].index(pol) + 1 for pol in ('VV', 'VH')])
            split = mapping[scene]
            identifier = hashlib.sha256(f'{scene}/{name}'.encode()).hexdigest()
            relative = f'chips/{split}/{identifier}.png'
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            rgb = centre_chip(power, cfg['chip_size_px'], cfg['render'])
            Image.fromarray(rgb).save(target, pnginfo=png_metadata(scene_metadata(scene)))
            splits[split].append(dict(row, image=relative, image_sha256=sha256(target), split=split))
    for split, records in splits.items():
        write_json(output / f'{split}.json', records)
    archives = sorted(Path(source).glob('*.zip')) if Path(source).is_dir() else [Path(source)]
    summary = dict(dataset='OpenSARShip calibrated GRD DV; AIS broad types',
                   licence='No explicit upstream licence found; citation requested; do not redistribute',
                   classes=list(CLASSES), counts={s: dict(Counter(r['label'] for r in rr)) for s, rr in splits.items()},
                   scenes={s: sorted(k for k, v in mapping.items() if v == s) for s in splits},
                   skipped_labels=skipped, source_scene_policy='Only GRDH_1SDV ZIP scenes; excludes SLC, HH and RAR',
                   input_files=[dict(file=str(p.resolve()), sha256=sha256(p)) for p in archives],
                   test_set_file='test.json', thresholds=cfg,
                   limitations=['AIS type label noise', 'China port scenes; Black Sea domain shift unmeasured',
                                'Scene separation does not guarantee separation of individual vessels',
                                'Older metadata lacks polarisation fields; configured band-order fallback'],
                   runtime_seconds=time.monotonic() - started)
    write_json(output / 'prepare.summary.json', summary)
    return summary


def load_prepared(prepared, data_dir):
    prepared = training_path(prepared, data_dir)
    summary = json.loads((prepared / 'prepare.summary.json').read_text())
    if summary['classes'] != list(CLASSES):
        raise ValueError('prepared class order differs')
    splits, scene_splits, images = {}, {}, set()
    for split in ('train', 'val', 'test'):
        manifest = training_path(prepared / f'{split}.json', data_dir)
        rows = json.loads(manifest.read_text())
        if not rows or {r['label'] for r in rows} != set(CLASSES):
            raise ValueError(f'{split} must cover all four classes')
        for row in rows:
            metadata = scene_metadata(row['scene_id'])
            if scene_splits.setdefault(row['scene_id'], split) != split or row['split'] != split:
                raise ValueError('source scene appears in multiple splits')
            if any(row.get(key) != value for key, value in metadata.items()):
                raise ValueError('prepared acquisition metadata differs from source scene')
            image = beneath(prepared / row['image'], prepared)
            training_path(image, data_dir)
            if image in images:
                raise ValueError('duplicate prepared image')
            images.add(image)
            if sha256(image) != row['image_sha256']:
                raise ValueError('prepared image checksum differs')
        if sorted({r['scene_id'] for r in rows}) != summary['scenes'][split]:
            raise ValueError('scene inventory differs from preparation summary')
        splits[split] = rows
    return summary, splits


def classification_metrics(truth, predicted):
    truth, predicted = np.asarray(truth), np.asarray(predicted)
    if truth.ndim != 1 or truth.shape != predicted.shape or not len(truth):
        raise ValueError('nonempty equal-length label vectors required')
    if any(v not in range(len(CLASSES)) for v in [*truth, *predicted]):
        raise ValueError('invalid class index')
    matrix = np.zeros((len(CLASSES), len(CLASSES)), dtype=int)
    for actual, guess in zip(truth, predicted):
        matrix[actual, guess] += 1
    per_class = {}
    for k, label in enumerate(CLASSES):
        tp, support, called = int(matrix[k, k]), int(matrix[k].sum()), int(matrix[:, k].sum())
        per_class[label] = dict(precision=tp/called if called else 0.0,
                                recall=tp/support if support else 0.0, support=support)
    return dict(classes=list(CLASSES), confusion_matrix=matrix.tolist(),
                confusion_axes='rows=true, columns=predicted', per_class=per_class,
                test_accuracy=float(np.trace(matrix) / matrix.sum()), test_count=int(matrix.sum()))


def image_array(path, cfg):
    with Image.open(path) as image:
        if image.mode != 'RGB' or image.size != (cfg['chip_size_px'], cfg['chip_size_px']):
            raise ValueError('chip must be native RGB at configured detector size')
        values = np.array(image, dtype='float32').transpose(2, 0, 1) / 255
    return (values - np.asarray(cfg['imagenet_mean'], dtype='float32')[:, None, None]) / np.asarray(cfg['imagenet_std'], dtype='float32')[:, None, None]


class TorchTrainer:
    def __init__(self, prepared, cfg):
        import torch
        from torchvision.models import ResNet18_Weights, resnet18
        if not torch.cuda.is_available():
            raise RuntimeError('training requires one CUDA GPU; run the A5000 job')
        self.torch, self.prepared, self.cfg = torch, prepared, cfg
        torch.manual_seed(cfg['seed'])
        torch.cuda.manual_seed_all(cfg['seed'])
        self.model = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1)
        self.model.fc = torch.nn.Linear(self.model.fc.in_features, len(CLASSES))
        self.model.to('cuda:0')

    def loader(self, rows, shuffle=False):
        # Small 64px chips fit comfortably in host memory; no worker closure/pickling.
        torch = self.torch
        pixels = np.stack([image_array(self.prepared / row['image'], self.cfg) for row in rows])
        labels = [CLASSES.index(r['label']) for r in rows]
        ds = torch.utils.data.TensorDataset(torch.from_numpy(pixels), torch.tensor(labels))
        generator = torch.Generator().manual_seed(self.cfg['seed'])
        return torch.utils.data.DataLoader(ds, batch_size=self.cfg['batch_size'], shuffle=shuffle,
                                          num_workers=self.cfg['workers'], generator=generator)

    def fit(self, train_rows, val_rows, output):
        torch, cfg = self.torch, self.cfg
        train_loader, val_loader = self.loader(train_rows, True), self.loader(val_rows)
        counts = Counter(row['label'] for row in train_rows)
        weight = torch.tensor([len(train_rows)/(len(CLASSES)*counts[c]) for c in CLASSES], device='cuda:0')
        criterion = torch.nn.CrossEntropyLoss(weight=weight)
        optimizer = torch.optim.AdamW(self.model.parameters(), lr=cfg['learning_rate'])
        best, stale, history = -1, 0, []
        started = time.monotonic()
        for epoch in range(cfg['epochs']):
            self.model.train()
            completed = True
            for pixels, labels in train_loader:
                if time.monotonic() - started >= cfg['max_train_seconds']:
                    completed = False
                    break
                optimizer.zero_grad(set_to_none=True)
                loss = criterion(self.model(pixels.to('cuda:0')), labels.to('cuda:0'))
                loss.backward()
                optimizer.step()
            if not completed:
                break
            correct, total = 0, 0
            self.model.eval()
            with torch.inference_mode():
                for pixels, labels in val_loader:
                    guess = self.model(pixels.to('cuda:0')).argmax(1).cpu()
                    correct += int((guess == labels).sum())
                    total += len(labels)
            score = correct / total
            history.append(dict(epoch=epoch+1, val_accuracy=score))
            if score > best:
                best, stale = score, 0
                # Only a private file within this newly owned run is replaced.
                torch.save(dict(state_dict=self.model.state_dict(), classes=list(CLASSES),
                                settings=cfg, architecture='resnet18'), output / 'model.pt')
            else:
                stale += 1
            if stale >= cfg['patience']:
                break
        if best < 0:
            raise RuntimeError('training budget elapsed before first validation; no model produced')
        checkpoint = torch.load(output / 'model.pt', weights_only=True, map_location='cuda:0')
        self.model.load_state_dict(checkpoint['state_dict'])
        return dict(history=history, best_val_accuracy=best,
                    initialization='torchvision ResNet18 IMAGENET1K_V1',
                    train_class_weight='inverse training frequency', device='cuda:0')

    def predict(self, rows):
        torch = self.torch
        guesses = []
        self.model.eval()
        with torch.inference_mode():
            for pixels, _ in self.loader(rows):
                guesses.extend(self.model(pixels.to('cuda:0')).argmax(1).cpu().tolist())
        return guesses


def train(prepared, output, data_dir, config_path=ROOT / 'config.yaml', trainer_factory=None):
    started = time.monotonic()
    prepared = training_path(prepared, data_dir)
    output = beneath(output, Path(data_dir) / 'models/classify')
    summary, splits = load_prepared(prepared, data_dir)
    cfg = settings(config_path)
    if cfg != summary['thresholds']:
        raise ValueError('training config differs from prepared settings; prepare a new dataset')
    output.mkdir(parents=True, exist_ok=False)
    try:
        trainer = (trainer_factory or TorchTrainer)(prepared, cfg)
        fit = trainer.fit(splits['train'], splits['val'], output)
        # Test is passed to prediction exactly once, only after model selection.
        metrics = classification_metrics([CLASSES.index(r['label']) for r in splits['test']],
                                         trainer.predict(splits['test']))
        metrics.update(fit=fit, test_set_file=str((prepared / 'test.json').resolve()),
                       test_set_sha256=sha256(prepared / 'test.json'),
                       prepare_summary_sha256=sha256(prepared / 'prepare.summary.json'),
                       input_files=[str(prepared / f'{s}.json') for s in splits],
                       model_sha256=sha256(output / 'model.pt'), thresholds=cfg,
                       source_scenes=summary['scenes'], limitations=summary['limitations'],
                       runtime_seconds=time.monotonic() - started)
        write_json(output / 'metrics.json', metrics)
        write_json(output / 'train.summary.json', metrics)
        return metrics
    except Exception as error:
        write_json(output / 'train.failure.json', dict(error=str(error), runtime_seconds=time.monotonic()-started))
        raise


def fetch_source(destination, data_dir, config_path=ROOT / 'config.yaml'):
    """One public GET, cached without replacement; run only as a command-center job."""
    import os
    import tempfile
    import urllib.request
    destination = training_path(destination, data_dir)
    cfg = settings(config_path)
    if destination.exists() or destination.is_symlink():
        if destination.is_file() and destination.stat().st_size == cfg['source_bytes']:
            with ZipFile(destination) as archive:
                if not archive.infolist():
                    raise ValueError('empty source archive')
            return destination
        raise FileExistsError(f'cached source size differs: {destination}')
    if cfg['source_url'] != 'https://opensar.sjtu.edu.cn/openSAR/OpenSARShip_1.zip':
        raise ValueError('only the probed public OpenSARShip_1 URL is allowed')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.download-') as temporary:
        with urllib.request.urlopen(cfg['source_url'], timeout=cfg['download_timeout_seconds']) as response:
            if response.status != 200:
                raise ValueError('source download did not return HTTP 200')
            count = 0
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > cfg['source_bytes']:
                    raise ValueError('source exceeds probed size')
                temporary.write(chunk)
        temporary.flush()
        if count != cfg['source_bytes']:
            raise ValueError('source size differs from probe')
        with ZipFile(temporary.name) as archive:
            if not archive.infolist():
                raise ValueError('empty source archive')
        os.link(temporary.name, destination)
    return destination



def model_metadata(model_dir, data_dir):
    model_dir = beneath(model_dir, Path(data_dir) / 'models/classify')
    model = beneath(model_dir / 'model.pt', model_dir)
    metrics = json.loads(beneath(model_dir / 'metrics.json', model_dir).read_text())
    if metrics['classes'] != list(CLASSES) or metrics['model_sha256'] != sha256(model):
        raise ValueError('model checksum or class order differs from metrics')
    accuracy = metrics['test_accuracy']
    if not isinstance(accuracy, (int, float)) or not np.isfinite(accuracy) or not 0 <= accuracy <= 1:
        raise ValueError('invalid held-out accuracy')
    if not metrics.get('test_set_file') or not re.fullmatch(r'[0-9a-f]{64}', metrics['test_set_sha256']):
        raise ValueError('model lacks held-out test provenance')
    return model_dir, metrics


class TorchPredictor:
    def __init__(self, model_dir, cfg):
        import torch
        from torchvision.models import resnet18
        self.torch, self.cfg = torch, cfg
        checkpoint = torch.load(model_dir / 'model.pt', weights_only=True, map_location='cpu')
        if (checkpoint['classes'] != list(CLASSES) or checkpoint['settings'] != cfg
                or checkpoint['architecture'] != 'resnet18'):
            raise ValueError('checkpoint metadata differs from measured model')
        self.model = resnet18(weights=None)
        self.model.fc = torch.nn.Linear(self.model.fc.in_features, len(CLASSES))
        self.model.load_state_dict(checkpoint['state_dict'])
        self.model.eval()

    def __call__(self, paths):
        scores = []
        with self.torch.inference_mode():
            for start in range(0, len(paths), self.cfg['batch_size']):
                pixels = np.stack([image_array(p, self.cfg) for p in paths[start:start+self.cfg['batch_size']]])
                probabilities = self.model(self.torch.from_numpy(pixels)).softmax(1)
                scores.extend(probabilities.tolist())
        return scores


def check_scene(document, metadata):
    for key in ('scene_id', 'acquisition_time'):
        if document.get(key) != metadata[key]:
            raise ValueError(f'input {key} differs from requested scene')


def apply(scene, model_dir, data_dir, config_path=ROOT / 'config.yaml', predictor_factory=None):
    import os
    import tempfile
    started = time.monotonic()
    metadata = scene_metadata(scene)
    run = run_dir(scene, data_dir)
    outputs = ('classify.geojson', 'classify.summary.json')
    for name in outputs:
        if (run / name).exists() or (run / name).is_symlink():
            raise FileExistsError(f'refusing to overwrite {run / name}')
    cfg = settings(config_path)
    model_dir, metrics = model_metadata(model_dir, data_dir)
    trained = metrics['thresholds']
    for key in ('render', 'chip_size_px', 'imagenet_mean', 'imagenet_std'):
        if trained[key] != cfg[key]:
            raise ValueError(f'model {key} differs from current scene rendering')
    input_path = run / 'detect.geojson'
    document = json.loads(input_path.read_text())
    check_scene(document, metadata)
    if document.get('type') != 'FeatureCollection':
        raise ValueError('detect input must be a FeatureCollection')
    detection_summary = json.loads((run / 'detect.summary.json').read_text())
    check_scene(detection_summary, metadata)
    render = detection_summary.get('render_thresholds', {}).get('preprocess')
    input_files = [input_path, run / 'detect.summary.json', model_dir / 'model.pt', model_dir / 'metrics.json']
    if render is None:
        prep_summary = run / 'preprocess.summary.json'
        prep = json.loads(prep_summary.read_text())
        check_scene(prep, metadata)
        render = prep['thresholds']
        input_files.append(prep_summary)
    if any(render.get(k) != v for k, v in cfg['render'].items()):
        raise ValueError('detect chip stretch differs from trained renderer')
    paths = []
    for feature in document['features']:
        props = feature['properties']
        for key in ('scene_id', 'acquisition_time'):
            if key in props and props[key] != metadata[key]:
                raise ValueError('feature provenance differs from requested scene')
        chip = beneath(run / props['chip_path'], run / 'chips')
        with Image.open(chip) as image:
            check_scene(image.info, metadata)
            if image.mode != 'RGB' or image.size != (cfg['chip_size_px'], cfg['chip_size_px']):
                raise ValueError('detect chip must be native RGB at trained size')
        paths.append(chip)
    if paths:
        predictor = (predictor_factory or TorchPredictor)(model_dir, trained)
        scores = np.asarray(predictor(paths), dtype=float)
        if (scores.shape != (len(paths), len(CLASSES)) or not np.isfinite(scores).all()
                or np.any(scores < 0) or np.any(scores > 1) or not np.allclose(scores.sum(1), 1)):
            raise ValueError('model must return finite class probabilities summing to one')
        for feature, probabilities in zip(document['features'], scores):
            index = int(np.argmax(probabilities))
            feature['properties'].update(metadata, type_model=CLASSES[index],
                                         type_model_score=float(probabilities[index]))
    provenance = dict(run=model_dir.name, model_sha256=metrics['model_sha256'],
                      test_accuracy=metrics['test_accuracy'], test_set_file=metrics['test_set_file'],
                      test_set_sha256=metrics['test_set_sha256'],
                      score_meaning='maximum softmax probability; not calibrated correctness',
                      limitations=metrics.get('limitations', []))
    document['type_model_provenance'] = provenance
    summary = dict(metadata, step='classify', count=len(paths),
                   counts=dict(Counter(f['properties']['type_model'] for f in document['features'])),
                   model=provenance, thresholds=trained,
                   input_files=[str(p) for p in input_files],
                   input_detect_sha256=sha256(input_path), output_files=list(outputs),
                   runtime_seconds=time.monotonic()-started)
    with tempfile.TemporaryDirectory(prefix='.classify-', dir=run) as temporary:
        stage = Path(temporary)
        write_json(stage / outputs[0], document)
        write_json(stage / outputs[1], summary)
        linked = []
        try:
            for name in outputs:
                os.link(stage / name, run / name)
                linked.append(run / name)
        except OSError:
            for path in linked:
                path.unlink()
            raise
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('fetch', 'prepare', 'train', 'apply'):
        command = commands.add_parser(name)
        command.add_argument('--data', type=Path, default=None)
        command.add_argument('--config', type=Path, default=ROOT / 'config.yaml')
        if name == 'fetch':
            command.add_argument('--output', type=Path)
        elif name == 'prepare':
            command.add_argument('--source', type=Path)
            command.add_argument('--output', type=Path)
        elif name == 'apply':
            command.add_argument('--scene', required=True)
            command.add_argument('--model', type=Path)
        else:
            command.add_argument('--prepared', type=Path)
            command.add_argument('--run', required=True)
    args = parser.parse_args(argv)
    data = args.data or data_root()
    source = data / 'train/opensarship/OpenSARShip_1.zip'
    prepared = data / 'train/opensarship/prepared'
    if args.command == 'fetch':
        result = dict(source=str(fetch_source(args.output or source, data, args.config)))
    elif args.command == 'prepare':
        result = prepare(args.source or source, args.output or prepared, data, args.config)
    elif args.command == 'apply':
        model = args.model or data / 'models/classify' / settings(args.config)['model_run']
        result = apply(args.scene, model, data, args.config)
    else:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', args.run):
            parser.error('--run must be a simple unique directory name')
        result = train(args.prepared or prepared, data / 'models/classify' / args.run, data, args.config)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
