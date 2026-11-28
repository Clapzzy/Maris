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
SOURCE_URLS = frozenset(f'https://opensar.sjtu.edu.cn/openSAR/OpenSARShip_{n}.zip' for n in (1, 2))


def class_policy(test_rows, minimum):
    """Freeze the taxonomy from support alone, before model selection or testing.

    Rare cargo/tanker become merchant; rare fishing/other pool as other. If
    that pool is still too small, absorb the smallest remaining group into
    other. This can honestly leave one unshippable class on very small data.
    """
    counts = Counter(r['label'] for r in test_rows)
    mapping = {label: label for label in CLASSES if counts[label]}
    if any(counts[c] < minimum for c in ('cargo', 'tanker')):
        mapping.update({c: 'merchant' for c in ('cargo', 'tanker') if c in mapping})
    if any(counts[c] < minimum for c in ('fishing', 'other')):
        mapping.update({c: 'other' for c in ('fishing', 'other') if c in mapping})
    pooled = Counter()
    for label, target in mapping.items():
        pooled[target] += counts[label]
    while len(pooled) > 1 and min(pooled.values()) < minimum:
        rare = min(pooled, key=lambda c: (pooled[c], c))
        partner = min((c for c in pooled if c != rare), key=lambda c: (pooled[c], c))
        mapping = {c: 'other' if target in (rare, partner) else target for c, target in mapping.items()}
        pooled = Counter()
        for label, target in mapping.items():
            pooled[target] += counts[label]
    classes = [c for c in (*CLASSES[:2], 'merchant', *CLASSES[2:]) if c in pooled]
    return dict(classes=classes, label_mapping=mapping, original_test_counts=dict(counts),
                min_test_chips=minimum, selection='test support only; frozen before training',
                single_class=len(classes) < 2)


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


class SceneXMLParseError(ET.ParseError):
    """A scene XML failure with its member name and attempted repairs."""
    def __init__(self, source_xml, error):
        super().__init__(f'XML parse failed after known repairs: {error}')
        self.source_xml = source_xml
        self.attempted_repairs = getattr(error, 'attempted_repairs', [])


def parse_scene_xml(payload):
    """Strict parse first, then bounded in-memory repairs for observed defects."""
    try:
        return ET.fromstring(payload), []
    except (ET.ParseError, LookupError) as original:
        declaration = re.match(br'<\?xml\s[^?]*encoding=[\'"]([^\'"]+)', payload)
        encoding = declaration[1].decode('ascii') if declaration else 'utf-8'
        repairs = []
        try:
            text = payload.decode(encoding)
        except UnicodeDecodeError:
            if encoding.lower().replace('-', '') != 'utf8':
                raise original
            # The Chinese-port source declares UTF-8 but contains GB bytes
            # (notably A3 AD for the fullwidth hyphen). Never replace bytes.
            try:
                text = payload.decode('gb18030')
            except UnicodeDecodeError:
                raise original
            repairs.append('invalid UTF-8 decoded as GB18030 (declared UTF-8)')
        except LookupError:
            raise original
        if re.search(r'<\\ShipList>\s*$', text):
            text = re.sub(r'<\\ShipList>\s*$', '</ShipList>', text)
            repairs.append('terminal <\\ShipList> corrected to </ShipList>')
        # Preserve standard/numeric entities and literal CDATA/comment content.
        def escape_ampersands(match):
            return match[0] if match[0].startswith('<') else '&amp;'
        fixed = re.sub(r'<!\[CDATA\[.*?\]\]>|<!--.*?-->|&(?!amp;|lt;|gt;|apos;|quot;|#\d+;|#x[0-9a-fA-F]+;)',
                       escape_ampersands, text, flags=re.DOTALL)
        if fixed != text:
            repairs.append('escaped bare ampersands')
        try:
            return ET.fromstring(fixed), repairs
        except ET.ParseError as error:
            error.attempted_repairs = repairs
            raise


def scene_records(files, read, scene, band_order):
    """Read one official scene's Patch_Cal and Ship.xml without extracting paths."""
    metadata = scene_metadata(scene)
    xmls = [name for name in files if Path(name).suffix.lower() == '.xml']
    ship_xml = [name for name in xmls if Path(name).name.lower() == 'ship.xml']
    if len(ship_xml) != 1:
        raise ValueError(f'{scene}: expected one Ship.xml')

    def read_xml(name):
        try:
            return parse_scene_xml(read(name))
        except (ET.ParseError, LookupError) as error:
            raise SceneXMLParseError(name, error) from error

    order = list(band_order)
    repairs = []
    for name in xmls:
        if name == ship_xml[0]:
            continue
        root, changes = read_xml(name)
        repairs.extend(f'{name}: {change}' for change in changes)
        attrs = {e.get('name'): e.get('value') for e in root.iter('attrib')}
        if attrs.get('PRODUCT') and canonical(attrs['PRODUCT']) != scene:
            raise ValueError('metadata product differs from source scene')
        pol = [attrs.get('mds1_tx_rx_polar'), attrs.get('mds2_tx_rx_polar')]
        if set(pol) == {'VV', 'VH'}:
            order = pol
        elif any(value not in (None, '-', '') for value in pol):
            raise ValueError('source metadata does not describe VV/VH')
    if set(order) != {'VV', 'VH'} or len(order) != 2:
        raise ValueError('source requires explicit VV,VH band order')
    root, changes = read_xml(ship_xml[0])
    repairs.extend(changes)
    repair = '; '.join(repairs) or None
    labels = {}
    skipped = Counter()
    for ship in root.iter('ship'):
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
                            band_order=order, centre_xy=list(key), source_metadata_repair=repair))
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


def inventory(source, data_dir, band_order=('VH', 'VV'), max_archive_bytes=200_000_000,
              excluded_scenes=None):
    records, skipped, seen = [], Counter(), set()
    for scene, archive, origin in source_scenes(source, data_dir, max_archive_bytes):
        if scene in seen:
            raise ValueError(f'duplicate source scene: {scene}')
        seen.add(scene)
        try:
            rows, exclusions = scene_records(archive.namelist(), archive.read, scene, band_order)
        except SceneXMLParseError as error:
            # Only prepare opts into exclusion and persists this ledger. Other
            # callers must fail rather than accidentally discard source scenes.
            if excluded_scenes is None:
                raise
            excluded_scenes.append(dict(scene_metadata(scene), source_archive=origin,
                                        source_xml=error.source_xml, reason=str(error),
                                        attempted_repairs=error.attempted_repairs))
            continue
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
                'transfer_timeout_seconds', 'job_timeout_seconds', 'download_timeout_seconds', 'source_bytes', 'max_source_pixels', 'max_scene_archive_bytes', 'min_test_chips'):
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
    for key in ('flip_probability', 'min_balanced_accuracy_gain'):
        if type(cfg[key]) not in (int, float) or not np.isfinite(cfg[key]) or not 0 <= cfg[key] <= 1:
            raise ValueError(f'invalid classify.{key}')
    for key in ('rotation_degrees', 'speckle_std'):
        if type(cfg[key]) not in (int, float) or not np.isfinite(cfg[key]) or cfg[key] < 0:
            raise ValueError(f'invalid classify.{key}')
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
        policy = class_policy([r for r in records if mapping[r['scene_id']] == 'test'], cfg['min_test_chips'])
        labels = policy['label_mapping']
        if set(labels) == {r['label'] for r in records} and all(
               {labels[r['label']] for r in records if mapping[r['scene_id']] == split} == set(policy['classes'])
               for split in ('train', 'val', 'test')):
            return mapping
    raise ValueError('cannot cover supported classes in scene-disjoint train/val/test; acquire more scenes')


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
    excluded_scenes = []
    rows, skipped = inventory(source, data_dir, cfg['source_band_order'], cfg['max_scene_archive_bytes'],
                              excluded_scenes=excluded_scenes)
    mapping = split_scenes(rows, cfg)
    policy = class_policy([r for r in rows if mapping[r['scene_id']] == 'test'], cfg['min_test_chips'])
    for row in rows:
        row['original_label'] = row['label']
        row['label'] = policy['label_mapping'][row['label']]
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
                   classes=policy['classes'], class_policy=policy,
                   counts={s: dict(Counter(r['label'] for r in rr)) for s, rr in splits.items()},
                   original_counts={s: dict(Counter(r['original_label'] for r in rr)) for s, rr in splits.items()},
                   source_metadata_repairs={r['scene_id']: r['source_metadata_repair'] for r in rows
                                            if r['source_metadata_repair']},
                   scenes={s: sorted(k for k, v in mapping.items() if v == s) for s in splits},
                   skipped_labels=skipped, excluded_scenes=excluded_scenes,
                   source_scene_policy='Only GRDH_1SDV ZIP scenes; excludes SLC, HH and RAR; unparseable XML recorded in excluded_scenes',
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
    classes = summary['classes']
    if not classes or len(set(classes)) != len(classes) or any(c not in (*CLASSES, 'merchant') for c in classes):
        raise ValueError('invalid prepared classes')
    splits, scene_splits, images = {}, {}, set()
    for split in ('train', 'val', 'test'):
        manifest = training_path(prepared / f'{split}.json', data_dir)
        rows = json.loads(manifest.read_text())
        if not rows or {r['label'] for r in rows} != set(classes):
            raise ValueError(f'{split} must cover all prepared classes')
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
    policy = class_policy([dict(r, label=r.get('original_label', r['label'])) for r in splits['test']],
                          summary['thresholds']['min_test_chips'])
    if summary.get('class_policy') != policy or policy['classes'] != classes:
        raise ValueError('prepared class policy differs from held-out support')
    for split, rows in splits.items():
        if dict(Counter(r['label'] for r in rows)) != summary['counts'][split]:
            raise ValueError('prepared counts differ')
        if any(policy['label_mapping'].get(r['original_label']) != r['label'] for r in rows):
            raise ValueError('prepared label differs from class policy')
    return summary, splits


def classification_metrics(truth, predicted, classes=CLASSES):
    truth, predicted = np.asarray(truth), np.asarray(predicted)
    if truth.ndim != 1 or truth.shape != predicted.shape or not len(truth):
        raise ValueError('nonempty equal-length label vectors required')
    if any(not isinstance(v, (int, np.integer)) or v not in range(len(classes)) for v in [*truth, *predicted]):
        raise ValueError('invalid class index')
    matrix = np.zeros((len(classes), len(classes)), dtype=int)
    for actual, guess in zip(truth, predicted):
        matrix[actual, guess] += 1
    per_class = {}
    for k, label in enumerate(classes):
        tp, support, called = int(matrix[k, k]), int(matrix[k].sum()), int(matrix[:, k].sum())
        per_class[label] = dict(precision=tp/called if called else 0.0,
                                recall=tp/support if support else 0.0,
                                f1=2*tp/(support+called) if support+called else 0.0, support=support)
    return dict(classes=list(classes), confusion_matrix=matrix.tolist(),
                confusion_axes='rows=true, columns=predicted', per_class=per_class,
                balanced_accuracy=float(np.mean([m['recall'] for m in per_class.values()])),
                macro_f1=float(np.mean([m['f1'] for m in per_class.values()])),
                test_accuracy=float(np.trace(matrix) / matrix.sum()), test_count=int(matrix.sum()))


def majority_baseline(train_rows, test_rows, classes):
    counts = Counter(r['label'] for r in train_rows)
    majority = max(classes, key=lambda c: counts[c])  # Frozen class order breaks ties.
    result = classification_metrics([classes.index(r['label']) for r in test_rows],
                                    [classes.index(majority)] * len(test_rows), classes)
    result.update(majority_class=majority, selection='training frequency; ties use frozen class order',
                  training_class_counts=dict(counts))
    return result


def shipping_gate(metrics, cfg):
    """Fail closed for old/partial metrics; never trust a stored passed flag."""
    required = cfg['min_balanced_accuracy_gain']
    gate = dict(passed=False, required_balanced_accuracy_gain=required)
    baseline = metrics.get('baseline') or {}
    if not isinstance(baseline, dict):
        return dict(gate, reason='Missing or invalid held-out majority baseline')
    values = [metrics.get(k) for k in ('balanced_accuracy', 'macro_f1')]
    values += [baseline.get(k) for k in ('balanced_accuracy', 'macro_f1')]
    if any(type(v) not in (int, float) or not np.isfinite(v) or not 0 <= v <= 1 for v in values):
        return dict(gate, reason='Missing or invalid held-out model/baseline metrics; legacy model is ineligible')
    gain, f1_gain = values[0] - values[2], values[1] - values[3]
    gate.update(balanced_accuracy_gain=gain, macro_f1_gain=f1_gain)
    classes = metrics.get('classes', [])
    supports = [metrics.get('per_class', {}).get(c, {}).get('support', 0) for c in classes]
    if len(classes) < 2 or any(type(n) is not int or n < cfg['min_test_chips'] for n in supports):
        return dict(gate, reason='Insufficient held-out class support or fewer than two merged classes')
    if gain < required and not np.isclose(gain, required, rtol=0, atol=1e-12):
        return dict(gate, reason=f'Balanced accuracy gain {gain:.4f} is below required {required:.4f}')
    if f1_gain <= 0:
        return dict(gate, reason='Macro-F1 does not beat the majority baseline')
    return dict(gate, passed=True, reason='Held-out balanced accuracy and macro-F1 beat the majority baseline')


def augment_chip(pixels, cfg, rng):
    """Native-size uint8 RGB; new flips, small rotation and noise each visit."""
    image = Image.fromarray(pixels)
    if rng.random() < cfg['flip_probability']:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if rng.random() < cfg['flip_probability']:
        image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    angle = rng.uniform(-cfg['rotation_degrees'], cfg['rotation_degrees'])
    image = image.rotate(angle, resample=Image.Resampling.BILINEAR)
    values = np.asarray(image, dtype='float32') / 255
    # One spatial multiplier shared by rendered VV/VH/difference channels.
    noise = rng.normal(1, cfg['speckle_std'], (*values.shape[:2], 1))
    return np.clip(values * noise, 0, 1).astype('float32')


def normalize_pixels(values, cfg):
    values = values.transpose(2, 0, 1)
    return (values - np.asarray(cfg['imagenet_mean'], dtype='float32')[:, None, None]) / np.asarray(cfg['imagenet_std'], dtype='float32')[:, None, None]


def read_chip(path, cfg):
    with Image.open(path) as image:
        if image.mode != 'RGB' or image.size != (cfg['chip_size_px'], cfg['chip_size_px']):
            raise ValueError('chip must be native RGB at configured detector size')
        return np.array(image)


def image_array(path, cfg):
    return normalize_pixels(read_chip(path, cfg).astype('float32') / 255, cfg)


class ChipDataset:
    """Importable by loader workers without importing optional torch at module load."""
    def __init__(self, prepared, rows, cfg, classes, augment=False):
        self.pixels = [read_chip(prepared / r['image'], cfg) for r in rows]
        self.labels = [classes.index(r['label']) for r in rows]
        self.cfg, self.augment = cfg, augment

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, index):
        pixels = self.pixels[index]
        values = (augment_chip(pixels, self.cfg, np.random) if self.augment
                  else pixels.astype('float32') / 255)
        return normalize_pixels(values, self.cfg), self.labels[index]


class BalancedEarlyStopping:
    def __init__(self, patience):
        self.patience, self.best, self.stale, self.best_epoch = patience, -1, 0, None

    def update(self, metrics, epoch):
        score = metrics['balanced_accuracy']
        improved = score > self.best
        if improved:
            self.best, self.stale, self.best_epoch = score, 0, epoch
        else:
            self.stale += 1
        return improved

    @property
    def stopped(self):
        return self.stale >= self.patience


class TorchTrainer:
    def __init__(self, prepared, cfg):
        import torch
        from torchvision.models import ResNet18_Weights, resnet18
        if not torch.cuda.is_available():
            raise RuntimeError('training requires one CUDA GPU; run the A5000 job')
        self.torch, self.prepared, self.cfg = torch, prepared, cfg
        self.classes = json.loads((prepared / 'prepare.summary.json').read_text())['classes']
        torch.manual_seed(cfg['seed'])
        torch.cuda.manual_seed_all(cfg['seed'])
        np.random.seed(cfg['seed'])
        cached = Path(torch.hub.get_dir()) / 'checkpoints' / Path(ResNet18_Weights.IMAGENET1K_V1.url).name
        if not cached.is_file():
            raise FileNotFoundError(f'ImageNet weights must already be cached by the v1 job: {cached}')
        self.model = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1)
        self.model.fc = torch.nn.Linear(self.model.fc.in_features, len(self.classes))
        self.model.to('cuda:0')

    def loader(self, rows, shuffle=False):
        # Small 64px chips fit comfortably in host memory; no worker closure/pickling.
        torch = self.torch
        ds = ChipDataset(self.prepared, rows, self.cfg, self.classes, augment=shuffle)
        generator = torch.Generator().manual_seed(self.cfg['seed'])
        return torch.utils.data.DataLoader(ds, batch_size=self.cfg['batch_size'], shuffle=shuffle,
                                          num_workers=self.cfg['workers'], generator=generator)

    def fit(self, train_rows, val_rows, output):
        torch, cfg = self.torch, self.cfg
        train_loader, val_loader = self.loader(train_rows, True), self.loader(val_rows)
        counts = Counter(row['label'] for row in train_rows)
        weight = torch.tensor([len(train_rows)/(len(self.classes)*counts[c]) for c in self.classes],
                              dtype=torch.float32, device='cuda:0')
        criterion = torch.nn.CrossEntropyLoss(weight=weight)
        optimizer = torch.optim.AdamW(self.model.parameters(), lr=cfg['learning_rate'])
        stopping, history = BalancedEarlyStopping(cfg['patience']), []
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
            truth, guesses = [], []
            self.model.eval()
            with torch.inference_mode():
                for pixels, labels in val_loader:
                    guess = self.model(pixels.to('cuda:0')).argmax(1).cpu()
                    guesses.extend(guess.tolist())
                    truth.extend(labels.tolist())
            validation = classification_metrics(truth, guesses, self.classes)
            history.append(dict(epoch=epoch+1, val_accuracy=validation['test_accuracy'],
                                val_balanced_accuracy=validation['balanced_accuracy'],
                                val_macro_f1=validation['macro_f1']))
            if stopping.update(validation, epoch+1):
                # Only a private file within this newly owned run is replaced.
                torch.save(dict(state_dict=self.model.state_dict(), classes=self.classes,
                                settings=cfg, architecture='resnet18'), output / 'model.pt')
            if stopping.stopped:
                break
        if stopping.best < 0:
            raise RuntimeError('training budget elapsed before first validation; no model produced')
        checkpoint = torch.load(output / 'model.pt', weights_only=True, map_location='cuda:0')
        self.model.load_state_dict(checkpoint['state_dict'])
        return dict(history=history, best_val_balanced_accuracy=stopping.best,
                    best_epoch=stopping.best_epoch, early_stopping_metric='balanced_accuracy',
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
        classes = summary['classes']
        metrics = classification_metrics([classes.index(r['label']) for r in splits['test']],
                                         trainer.predict(splits['test']), classes)
        baseline = majority_baseline(splits['train'], splits['test'], classes)
        metrics.update(baseline=baseline, majority_class_baseline_accuracy=baseline['test_accuracy'],
                       class_policy=summary['class_policy'])
        metrics['shipping_gate'] = shipping_gate(metrics, cfg)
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
    if cfg['source_url'] not in SOURCE_URLS:
        raise ValueError('only the public OpenSARShip_1/_2 URLs are allowed')
    if destination.exists() or destination.is_symlink():
        if destination.is_file() and destination.stat().st_size == cfg['source_bytes']:
            with ZipFile(destination) as archive:
                if not archive.infolist():
                    raise ValueError('empty source archive')
            return destination
        raise FileExistsError(f'cached source size differs: {destination}')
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
    classes = metrics['classes']
    if (not classes or len(set(classes)) != len(classes)
            or any(c not in (*CLASSES, 'merchant') for c in classes)
            or metrics['model_sha256'] != sha256(model)):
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
        self.classes = json.loads((model_dir / 'metrics.json').read_text())['classes']
        checkpoint = torch.load(model_dir / 'model.pt', weights_only=True, map_location='cpu')
        if (checkpoint['classes'] != self.classes or checkpoint['settings'] != cfg
                or checkpoint['architecture'] != 'resnet18'):
            raise ValueError('checkpoint metadata differs from measured model')
        self.model = resnet18(weights=None)
        self.model.fc = torch.nn.Linear(self.model.fc.in_features, len(self.classes))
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
    classes = metrics['classes']
    gate = shipping_gate(metrics, cfg)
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
    # An ineligible model never reaches the optional torch adapter.
    for feature in document['features']:
        feature['properties'].pop('type_model', None)
        feature['properties'].pop('type_model_score', None)
    if paths and gate['passed']:
        predictor = (predictor_factory or TorchPredictor)(model_dir, trained)
        scores = np.asarray(predictor(paths), dtype=float)
        if (scores.shape != (len(paths), len(classes)) or not np.isfinite(scores).all()
                or np.any(scores < 0) or np.any(scores > 1) or not np.allclose(scores.sum(1), 1)):
            raise ValueError('model must return finite class probabilities summing to one')
        for feature, probabilities in zip(document['features'], scores):
            index = int(np.argmax(probabilities))
            feature['properties'].update(metadata, type_model=classes[index],
                                         type_model_score=float(probabilities[index]))
    provenance = dict(run=model_dir.name, model_sha256=metrics['model_sha256'],
                      test_accuracy=metrics['test_accuracy'], test_set_file=metrics['test_set_file'],
                      test_set_sha256=metrics['test_set_sha256'],
                      classes=classes, per_class=metrics.get('per_class', {}),
                      balanced_accuracy=metrics.get('balanced_accuracy'), macro_f1=metrics.get('macro_f1'),
                      baseline=metrics.get('baseline'), shipping_gate=gate,
                      class_policy=metrics.get('class_policy'),
                      score_meaning='maximum softmax probability; not calibrated correctness',
                      limitations=metrics.get('limitations', []))
    document['type_model_provenance'] = provenance
    summary = dict(metadata, step='classify', count=len(paths),
                   classified_count=len(paths) if gate['passed'] else 0,
                   counts=dict(Counter(f['properties']['type_model'] for f in document['features']
                                       if 'type_model' in f['properties'])),
                   shipping_gate=gate,
                   model=provenance, thresholds=trained,
                   input_files=[str(p) for p in input_files],
                   input_detect_sha256=sha256(input_path), output_files=list(outputs),
                   runtime_seconds=time.monotonic()-started)
    with tempfile.TemporaryDirectory(prefix='.classify-', dir=run) as temporary:
        stage = Path(temporary)
        write_json(stage / outputs[0], document)
        summary['output_classify_sha256'] = sha256(stage / outputs[0])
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


def ship_evidence(run, scene, config_path=ROOT / 'config.yaml'):
    """Read precomputed, gated evidence for shiptype; no model or GPU execution."""
    run = Path(run)
    result_path, summary_path = run / 'classify.geojson', run / 'classify.summary.json'
    if not result_path.is_file() or not summary_path.is_file():
        return {}, dict(passed=False, reason='No complete cached classifier result')
    try:
        summary = json.loads(summary_path.read_text())
        document = json.loads(result_path.read_text())
        metadata = scene_metadata(scene)
        check_scene(summary, metadata)
        check_scene(document, metadata)
        model = summary['model']
        gate = shipping_gate(model, settings(config_path))
        if not gate['passed']:
            return {}, gate
        if (summary.get('shipping_gate') != gate or model.get('shipping_gate') != gate
                or document.get('type_model_provenance') != model
                or summary.get('output_classify_sha256') != sha256(result_path)
                or summary.get('input_detect_sha256') != sha256(run / 'detect.geojson')):
            raise ValueError('Cached classifier gate or detection/output provenance differs')
        features = {}
        for feature in document['features']:
            props = feature['properties']
            check_scene(props, metadata)
            ident = feature.get('id', props.get('detection_id', props.get('id')))
            score = props.get('type_model_score')
            if (not isinstance(ident, str) or not ident or ident in features
                    or props.get('type_model') not in model['classes']
                    or type(score) not in (int, float) or not np.isfinite(score) or not 0 <= score <= 1):
                raise ValueError('Invalid cached classifier identity, class or score')
            features[ident] = feature
        return features, gate
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
        return {}, dict(passed=False, reason=f'Cached classifier is ineligible: {error}')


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
    source = data / 'train/opensarship'
    prepared = source / 'prepared-v2-045'
    if args.command == 'fetch':
        filename = Path(settings(args.config)['source_url']).name
        result = dict(source=str(fetch_source(args.output or source / filename, data, args.config)))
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
