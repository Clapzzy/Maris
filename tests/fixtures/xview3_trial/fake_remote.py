#!/usr/bin/env python3
"""Filesystem-backed fake ssh/rsync; commands never leave the fixture HOME."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

home = Path(os.environ['FAKE_REMOTE_HOME'])
args = sys.argv[1:]
kind = Path(sys.argv[0]).name
with Path(os.environ['FAKE_REMOTE_LOG']).open('a') as stream:
    stream.write(json.dumps([kind, *args]) + '\n')
if kind == 'ssh':
    command = args[-1]
    words = shlex.split(command)
    if words[0] == '$HOME/maris/venv/bin/python' and words[1] == '-c':
        # Execute the actual bootstrap with imports/installer replaced. No torch
        # or network is used, and failures still exercise runner cleanup.
        wrapper = '''import importlib, json, os, pathlib, subprocess, sys, types
fake_missing = set(filter(None, os.environ.get('FAKE_MISSING', '').split(',')))
fake_torch_missing = os.environ.get('FAKE_TORCH') == 'missing'
def record(value):
    with pathlib.Path(os.environ['FAKE_REMOTE_LOG']).open('a') as stream:
        stream.write(json.dumps(value) + '\\n')
def load(name):
    record(['import', name])
    if name in fake_missing or (name == 'torch' and fake_torch_missing):
        raise ModuleNotFoundError(name, name=name)
    if name == 'torch':
        return types.SimpleNamespace(__version__='2.9.1+cu128',
            cuda=types.SimpleNamespace(is_available=lambda: os.environ.get('FAKE_TORCH') != 'cpu'))
    return types.SimpleNamespace()
def install(args, **kwargs):
    global fake_torch_missing
    record(['install', *map(str, args)])
    if '--constraint' in args:
        constraint = pathlib.Path(args[args.index('--constraint')+1]).read_text()
        record(['constraint', constraint])
        if '+cu128' in constraint:
            raise RuntimeError('CUDA local build cannot resolve on PyPI')
    if os.environ.get('FAKE_REMOTE_FAIL') == 'install':
        raise RuntimeError('fixture install failed')
    fake_missing.clear()
    fake_torch_missing = False
    return types.SimpleNamespace(returncode=0)
importlib.import_module = load
subprocess.run = install
exec(sys.argv.pop(1))
'''
        result = subprocess.run([sys.executable, '-c', wrapper, words[2], *words[3:]],
                                env=dict(os.environ, HOME=str(home)), cwd=home)
        sys.exit(result.returncode)
    if words[:2] == ['python3', '-c']:
        # Run only the lock acquisition/cleanup program against our fake HOME.
        result = subprocess.run([sys.executable, *words[1:]], env=dict(os.environ, HOME=str(home)), cwd=home)
        sys.exit(result.returncode)
    if '-m maris.detect' in command:
        if os.environ.get('FAKE_REMOTE_FAIL') == 'detect':
            sys.exit(9)
        scene = words[words.index('--scene')+1]
        method = words[words.index('--method')+1]
        ensemble = words[words.index('--ensemble')+1]
        directory = home / 'maris/data/runs' / scene
        document = json.loads(Path(os.environ['FAKE_REMOTE_RESULT']).read_text())
        if os.environ.get('FAKE_REMOTE_FAIL') == 'provenance':
            document['acquisition_time'] = '2026-11-28T00:00:00+00:00'
        (directory / 'detect.geojson').write_text(json.dumps(document))
        summary = {key: value for key, value in document.items() if key not in ('features', 'type')}
        import yaml
        settings = yaml.safe_load((home / words[1] / 'config.yaml').read_text())['xview3_trial']
        summary.update(step='detect', count=1, method=method+':fixture', ensemble=ensemble, thresholds=settings)
        (directory / 'detect.summary.json').write_text(json.dumps(summary))
        from PIL import Image
        Image.new('RGB', (8, 8), 'gray').save(directory / 'detect.png')
        (directory / 'chips').mkdir()
        Image.new('RGB', (8, 8), 'gray').save(directory / 'chips/ship-000001.png')
    elif words[:2] == ['mkdir', '-p']:
        (home / words[2]).mkdir(parents=True, exist_ok=True)
    elif 'uv" pip install' not in command:
        raise AssertionError('unexpected fake SSH command: '+command)
    sys.exit(0)

assert kind == 'rsync'
paths = args[args.index('--')+1:]
sources, destination = paths[:-1], paths[-1]
if os.environ.get('FAKE_REMOTE_FAIL') == 'return' and sources[0].startswith('a5000:'):
    sys.exit(7)
if os.environ.get('FAKE_REMOTE_FAIL') == 'race' and sources[0].startswith('a5000:'):
    (Path(os.environ['FAKE_LOCAL_RUN']) / 'detect.geojson').write_text('another local writer')

def resolve(path):
    return home / path.removeprefix('a5000:') if path.startswith('a5000:') else Path(path)

destination = resolve(destination)
destination.mkdir(parents=True, exist_ok=True)
for name in sources:
    source = resolve(name)
    target = destination / source.name
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    else:
        shutil.copy2(source, target)
