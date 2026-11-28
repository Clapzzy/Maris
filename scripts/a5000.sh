#!/usr/bin/env bash
# Run as a command-center job; no training, servers or process management.
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
exec "${PYTHON:-$repo/.venv/bin/python}" - "$repo" "$@" <<'PY'
import argparse
import hashlib
import json
import math
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import uuid

root = Path(sys.argv.pop(1))
sys.path.insert(0, str(root))
from maris import detect, xview3_trial as trial
from maris.scene_id import data_root, run_dir
from maris.preprocess import scene_metadata
import yaml


def main():
    parser = argparse.ArgumentParser(description='Run xView3 on a5000; --gpu-mem is a torch allocator budget in MiB.')
    parser.add_argument('scene')
    parser.add_argument('--ensemble', choices=['r34', 'full'], default='full', help='default: full on A5000')
    parser.add_argument('--method', choices=['xview3', 'hybrid'], default='xview3')
    parser.add_argument('--gpu', type=int)
    parser.add_argument('--gpu-mem', type=float)
    parser.add_argument('--data', type=Path, default=data_root())
    parser.add_argument('--config', type=Path, default=root / 'config.yaml')
    args = parser.parse_args()
    scene = scene_metadata(args.scene)['scene_id']
    run = run_dir(scene, args.data)
    trial.shared.ensure_new(run, detect.OUTPUTS)
    for name in ('sigma0.tif', 'mask.tif'):
        if not (run / name).is_file():
            raise FileNotFoundError(run / name)
    config = yaml.safe_load(args.config.read_text())
    settings = config['xview3_trial']
    gpu = settings['a5000_gpu'] if args.gpu is None else args.gpu
    memory = settings['a5000_gpu_memory_limit_mb'] if args.gpu_mem is None else args.gpu_mem
    if gpu < 0 or not math.isfinite(memory) or memory <= 0:
        raise ValueError('GPU index must be nonnegative and --gpu-mem must be positive MiB')
    settings.update(gpu_memory_limit_mb=memory, tile_size_px=settings['a5000_tile_size_px'],
                    tile_overlap_px=settings['a5000_tile_overlap_px'])
    assets = trial.ensemble_settings(settings, args.ensemble)
    weights = [args.data / 'models/xview3_trial' / item['name'] for item in assets]
    # No SSH or remote mutation until all local inputs/checkpoints validate.
    for path, asset in zip(weights, assets):
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if digest != asset['sha256'] or ('size_bytes' in asset and path.stat().st_size != asset['size_bytes']):
            raise ValueError(f'checkpoint checksum/size disagrees: {path.name}')
    token = uuid.uuid4().hex
    remote_scene = f'maris/data/runs/{scene}'
    remote_work = f'maris/.a5000-{token}'
    remote_lock = 'maris/.a5000.lock'
    timeout = settings['a5000_transfer_timeout_seconds']
    if any(type(settings[key]) is not int or settings[key] <= 0
           for key in ('a5000_transfer_timeout_seconds', 'a5000_timeout_seconds')):
        raise ValueError('A5000 timeouts must be positive integer seconds')

    def ssh(command, *, timeout=timeout, check=True):
        return subprocess.run(['ssh', '-oBatchMode=yes', 'a5000', command], check=check, timeout=timeout)

    def rsync(sources, destination, *, cached=False):
        options = ['--ignore-existing'] if cached else []
        subprocess.run(['rsync', '-aL', '--protect-args', *options, '--', *map(str, sources), str(destination)],
                       check=True, timeout=timeout)

    # Explicitly owned scene/lock directories prevent overwrites and concurrent
    # code/config replacement. Pre-existing remote scenes are never touched.
    acquire = '''import pathlib, sys
home = pathlib.Path.home()
scene, work, lock, token = [home / p for p in sys.argv[1:4]] + [sys.argv[4]]
scene.parent.mkdir(parents=True, exist_ok=True)
lock.mkdir()
try:
    scene.mkdir()
except BaseException:
    lock.rmdir()
    raise
try:
    work.mkdir()
    (lock / 'owner').write_text(token)
except BaseException:
    scene.rmdir()
    lock.rmdir()
    raise
'''
    release = '''import pathlib, shutil, sys
home = pathlib.Path.home()
scene, work, lock, token = [home / p for p in sys.argv[1:4]] + [sys.argv[4]]
if (lock / 'owner').read_text() != token:
    raise RuntimeError('remote lock ownership changed; refusing cleanup')
shutil.rmtree(scene)
shutil.rmtree(work)
(lock / 'owner').unlink()
lock.rmdir()
'''
    bootstrap = '''import importlib, pathlib, subprocess, sys
home = pathlib.Path.home()
uv = str(home / 'maris/bin/uv')
work = home / sys.argv[1]
def install(index, requirements, *options):
    subprocess.run([uv, 'pip', 'install', '--python', str(home / 'maris/venv/bin/python'),
                    '--index-url', index, '--no-cache', *options, *requirements], check=True)
try:
    torch = importlib.import_module('torch')
except ModuleNotFoundError as error:
    if error.name != 'torch':
        raise
    install('https://download.pytorch.org/whl/cu128', ['torch==2.9.1'])
    importlib.invalidate_caches()
    torch = importlib.import_module('torch')
if torch.__version__.split('+')[0] != '2.9.1' or not torch.cuda.is_available():
    raise RuntimeError('expected existing torch 2.9.1 with working CUDA; refusing to replace torch')
original_torch = torch.__version__
modules = {'pyyaml': 'yaml', 'pillow': 'PIL'}
missing = []
for requirement in dict.fromkeys((work / 'requirements.txt').read_text().splitlines()):
    name = requirement.split('==')[0].lower()
    try:
        importlib.import_module(modules.get(name, name))
    except ModuleNotFoundError:
        missing.append(requirement)
if missing:
    # uv retains the installed CUDA build: ==2.9.1 accepts its +cu128 suffix.
    # Do not request upgrades/reinstalls or resolve the local version on PyPI.
    install('https://pypi.org/simple', missing, '--constraint', str(work / 'constraints.txt'))
    importlib.invalidate_caches()
    for requirement in missing:
        name = requirement.split('==')[0].lower()
        importlib.import_module(modules.get(name, name))
if importlib.import_module('torch').__version__ != original_torch or not torch.cuda.is_available():
    raise RuntimeError('dependency setup changed CUDA torch')
'''
    command = lambda script: shlex.join(['python3', '-c', script, remote_scene, remote_work, remote_lock, token])
    ssh(command(acquire))
    try:
        with tempfile.TemporaryDirectory(prefix='.a5000-', dir=run) as temporary:
            stage = Path(temporary)
            remote_config = stage / 'config.yaml'
            remote_config.write_text(yaml.safe_dump(config, sort_keys=False))
            trial.load_settings(remote_config)
            # Probe the existing CUDA interpreter before installing only missing
            # detector dependencies, using repository pins for those additions.
            wanted = {'numpy', 'scipy', 'pyyaml', 'rasterio', 'pillow', 'pyproj', 'shapely'}
            pins = {line.split('==')[0].lower(): line for line in (root / 'requirements.txt').read_text().splitlines()
                    if '==' in line and not line.lstrip().startswith('#')}
            dependencies = [pins[name] for name in sorted(wanted)]
            dependencies += [line for line in (root / 'requirements-xview3.txt').read_text().splitlines()
                             if line.strip() and not line.lstrip().startswith('#')]
            requirements = stage / 'requirements.txt'
            requirements.write_text('\n'.join(dependencies) + '\n')
            constraints = stage / 'constraints.txt'
            constraints.write_text('torch==2.9.1\n')
            # Code is isolated for this job; shared venv and weight cache persist.
            rsync([root / 'maris', root / 'third_party', remote_config, requirements, constraints],
                  f'a5000:{remote_work}/')
            rsync([run / 'sigma0.tif', run / 'mask.tif'], f'a5000:{remote_scene}/')
            ssh('mkdir -p maris/data/models/xview3_trial')
            rsync(weights, 'a5000:maris/data/models/xview3_trial/', cached=True)
            ssh('"$HOME/maris/venv/bin/python" -c '
                + shlex.join([bootstrap, remote_work]))
            # This is the only compute call; batch1 and tile budget come from
            # config. CUDA_VISIBLE_DEVICES selects only the requested GPU.
            execute = (f'cd {shlex.quote(remote_work)} && '
                f'env CUDA_VISIBLE_DEVICES={gpu} MARIS_DATA="$HOME/maris/data" '
                '"$HOME/maris/venv/bin/python" -m maris.detect '
                + shlex.join(['--scene', scene, '--method', args.method, '--ensemble', args.ensemble,
                              '--config', 'config.yaml']))
            ssh(execute, timeout=settings['a5000_timeout_seconds'])
            received = stage / 'received'
            received.mkdir()
            rsync([f'a5000:{remote_scene}/{name}' for name in detect.OUTPUTS], str(received) + '/')
            document = json.loads((received / 'detect.geojson').read_text())
            summary = json.loads((received / 'detect.summary.json').read_text())
            expected = scene_metadata(scene)
            for item in (document, summary, *(f['properties'] for f in document['features'])):
                if any(item.get(key) != value for key, value in expected.items()):
                    raise ValueError('returned artifacts have incorrect scene/acquisition provenance')
            if summary.get('count') != len(document['features']) or summary.get('step') != 'detect':
                raise ValueError('returned summary disagrees with detections')
            if not summary.get('method', '').startswith(args.method + ':') or summary.get('ensemble') != args.ensemble:
                raise ValueError('returned detector method/ensemble disagrees with request')
            for feature in document['features']:
                chip = feature['properties']['chip_path']
                if not chip.startswith('chips/') or Path(chip).name != chip.removeprefix('chips/'):
                    raise ValueError('returned chip path escapes chips directory')
                if not (received / chip).is_file():
                    raise ValueError('returned chip is missing')
            # The ordinary publisher handles a local output race without
            # replacing or deleting anyone else's artifacts.
            trial.shared.ensure_new(run, detect.OUTPUTS)
            detect.publish(received, run)
            print(json.dumps(dict(scene_id=scene, count=summary['count'], method=summary['method'],
                ensemble=args.ensemble, gpu=gpu, gpu_memory_limit_mb=memory,
                returned_to=str(run), hybrid=summary.get('hybrid')), allow_nan=False))
    finally:
        # Remove only this exclusively acquired scene/work dir, including on
        # transfer or inference failure. Keep shared checkpoint cache and venv.
        result = ssh(command(release), check=False)
        if result.returncode:
            raise RuntimeError(f'remote cleanup failed; inspect {remote_scene}, {remote_work} and {remote_lock}')


try:
    main()
except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
    sys.exit(f'a5000: {error}')
PY
