#!/usr/bin/env bash
# Command-center job only. GPU training never runs on the local command center.
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
exec "${PYTHON:-$repo/.venv/bin/python}" - "$repo" "$@" <<'PY'
import argparse
import importlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(sys.argv.pop(1))
sys.path.insert(0, str(ROOT))
from maris import classify
from maris.scene_id import data_root

# --no-deps makes it impossible for installing a missing package to replace torch.
# The CUDA runtime must already exist; torch is never installed by this script.
BOOTSTRAP = '''import importlib, pathlib, subprocess, sys
home = pathlib.Path.home()
work = home / sys.argv[1]
python = home / 'maris/venv/bin/python'
torch = importlib.import_module('torch')
if torch.__version__ != '2.9.1+cu128' or not torch.cuda.is_available():
    raise RuntimeError('requires existing torch 2.9.1+cu128 with CUDA; refusing to replace torch')
original = torch.__version__
modules = {'torch': 'torch', 'torchvision': 'torchvision', 'numpy': 'numpy',
           'pillow': 'PIL', 'pyyaml': 'yaml', 'rasterio': 'rasterio', 'shapely': 'shapely'}
missing = []
for line in (work / 'requirements-classify.txt').read_text().splitlines():
    if not line.strip() or line.startswith('#'):
        continue
    name = line.split('==')[0].lower()
    if name == 'torch':
        continue
    try:
        importlib.import_module(modules[name])
    except ModuleNotFoundError:
        missing.append(line)
if missing:
    subprocess.run([str(home / 'maris/bin/uv'), 'pip', 'install', '--python', str(python),
                    '--index-url', 'https://pypi.org/simple', '--no-deps', *missing], check=True)
    importlib.invalidate_caches()
    for name in modules:
        importlib.import_module(modules[name])
if importlib.import_module('torch').__version__ != original:
    raise RuntimeError('CUDA torch changed')
'''

ACQUIRE = '''import pathlib, sys
home = pathlib.Path.home()
work, lock = (home / p for p in sys.argv[1:3])
lock.parent.mkdir(parents=True, exist_ok=True)
lock.mkdir()
try:
    work.mkdir()
    (lock / 'owner').write_text(sys.argv[3])
    (work / 'data/train/prepared').mkdir(parents=True)
except BaseException:
    if not work.exists():
        lock.rmdir()
    raise
'''

RELEASE = '''import pathlib, shutil, sys
home = pathlib.Path.home()
work, lock = (home / p for p in sys.argv[1:3])
if (lock / 'owner').read_text() != sys.argv[3]:
    raise RuntimeError('remote lock owner changed; refusing cleanup')
shutil.rmtree(work)
(lock / 'owner').unlink()
lock.rmdir()
'''


def main(argv=None):
    parser = argparse.ArgumentParser(description='Train radar ship types on A5000 GPU 1, return model and held-out metrics.')
    parser.add_argument('--data', type=Path)
    parser.add_argument('--config', type=Path, default=ROOT / 'config.yaml')
    parser.add_argument('--prepared', type=Path)
    parser.add_argument('--run')
    parser.add_argument('--prepare', action='store_true', help='Prepare both cached local OpenSARShip archives first; job only.')
    args = parser.parse_args(argv)
    data = args.data or data_root()
    cfg = classify.settings(args.config)
    run_name = args.run or cfg['model_run']
    import re
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', run_name):
        raise ValueError('run must be a simple unique directory name')
    output = classify.beneath(data / 'models/classify' / run_name, data / 'models/classify')
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'refusing to overwrite {output}')
    prepared = classify.training_path(args.prepared or data / 'train/opensarship/prepared-v2-045', data)
    if args.prepare and not (prepared / 'prepare.summary.json').exists():
        source = data / 'train/opensarship'
        for name in ('OpenSARShip_1.zip', 'OpenSARShip_2.zip'):
            if not (source / name).is_file():
                raise FileNotFoundError(f'both local archives required: {source / name}')
        classify.prepare(source, prepared, data, args.config)
    summary, splits = classify.load_prepared(prepared, data)
    if summary['thresholds'] != cfg:
        raise ValueError('prepared settings differ from requested config')
    token = uuid.uuid4().hex
    work, lock = f'maris/.classify-{token}', 'maris/.a5000.lock'
    remote_output = f'{work}/data/models/classify/{run_name}'
    timeout = cfg['transfer_timeout_seconds']

    def ssh(command, seconds=timeout):
        subprocess.run(['ssh', '-oBatchMode=yes', 'a5000', command], check=True, timeout=seconds)

    def rsync(sources, destination):
        subprocess.run(['rsync', '-a', '--exclude=__pycache__', '--protect-args', '--',
                        *map(str, sources), str(destination)], check=True, timeout=timeout)

    control = lambda code: shlex.join(['python3', '-c', code, work, lock, token])
    ssh(control(ACQUIRE))
    # On any error retain isolated work and lock for command-center inspection.
    # In particular an SSH timeout does not establish that remote GPU work ended.
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.classify-return-', dir=output.parent) as temporary:
            stage = Path(temporary)
            # Only explicitly listed code/config/dependencies are uploaded.
            requirements = stage / 'requirements-classify.txt'
            requirements.write_text((ROOT / 'requirements-classify.txt').read_text())
            rsync([ROOT / 'maris', args.config, requirements], f'a5000:{work}/')
            rsync([str(prepared) + '/'], f'a5000:{work}/data/train/prepared/')
            ssh('"$HOME/maris/venv/bin/python" -c ' + shlex.join([BOOTSTRAP, work]))
            command = (f'cd {shlex.quote(work)} && '
                       f'env CUDA_VISIBLE_DEVICES={cfg["a5000_gpu"]} '
                       'TORCH_HOME="$HOME/maris/data/models/torch" '
                       f'MARIS_DATA="$HOME/{work}/data" '
                       '"$HOME/maris/venv/bin/python" -m maris.classify train '
                       + shlex.join(['--prepared', 'data/train/prepared', '--run', run_name,
                                     '--config', args.config.name]))
            ssh(command, cfg['job_timeout_seconds'])
            received = stage / 'received'
            received.mkdir()
            names = ('model.pt', 'metrics.json', 'train.summary.json')
            rsync([f'a5000:{remote_output}/{name}' for name in names], str(received) + '/')
            metrics = json.loads((received / 'metrics.json').read_text())
            if (metrics['model_sha256'] != classify.sha256(received / 'model.pt')
                    or metrics['test_set_sha256'] != classify.sha256(prepared / 'test.json')
                    or metrics['classes'] != summary['classes']
                    or metrics.get('class_policy') != summary['class_policy']
                    or metrics.get('shipping_gate') != classify.shipping_gate(metrics, cfg)
                    or metrics['thresholds'] != cfg or metrics['source_scenes'] != summary['scenes']
                    or metrics['test_count'] != len(splits['test'])):
                raise ValueError('returned model/test/config provenance differs')
            if json.loads((received / 'train.summary.json').read_text()) != metrics:
                raise ValueError('returned training summary differs from metrics')
            # Preserve the remote identity, but name the durable local held-out
            # manifests after this isolated remote work directory is removed.
            metrics['remote_test_set_file'] = metrics['test_set_file']
            metrics['test_set_file'] = str((prepared / 'test.json').resolve())
            metrics['input_files'] = [str((prepared / f'{split}.json').resolve()) for split in splits]
            metrics['training_location'] = f'a5000 GPU {cfg["a5000_gpu"]}'
            for name in ('metrics.json', 'train.summary.json'):
                (received / name).write_text(json.dumps(metrics, indent=2, allow_nan=False) + '\n')
            output.mkdir()
            for name in names:
                os.link(received / name, output / name)
        ssh(control(RELEASE))
    except BaseException:
        print(f'A5000 job failed; preserve ~/{work} and ~/{lock} for inspection. No process was killed.', file=sys.stderr)
        raise
    print(json.dumps(dict(model=str(output / 'model.pt'), metrics=str(output / 'metrics.json'),
                          test_accuracy=metrics['test_accuracy'], test_count=metrics['test_count'],
                          balanced_accuracy=metrics['balanced_accuracy'], macro_f1=metrics['macro_f1'],
                          baseline=metrics['baseline'], shipping_gate=metrics['shipping_gate'])))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
PY
