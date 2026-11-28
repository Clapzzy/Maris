import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest
import yaml

from test_xview3_detector import pipeline_scene
from maris import xview3_trial as trial

FIXTURES = Path(__file__).parent / 'fixtures/xview3_trial'
SCRIPT = trial.ROOT / 'scripts/a5000.sh'


def fake_remote(tmp_path, monkeypatch):
    scene, run, config = pipeline_scene(tmp_path, monkeypatch)
    values = yaml.safe_load(config.read_text())
    for item in values['xview3_trial']['ensemble_weights']:
        path = tmp_path / 'models/xview3_trial' / item['name']
        payload = path.read_bytes() if path.exists() else item['name'].encode()
        path.write_bytes(payload)
        item.update(size_bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
    config.write_text(yaml.safe_dump(values))
    home = tmp_path / 'remote'
    home.mkdir()
    binaries = tmp_path / 'bin'
    binaries.mkdir()
    for name in ('ssh', 'rsync'):
        target = binaries / name
        target.write_text((FIXTURES / 'fake_remote.py').read_text())
        target.chmod(0o755)
    log = tmp_path / 'remote.log'
    env = dict(os.environ, PATH=f'{binaries}:{os.environ["PATH"]}',
        FAKE_REMOTE_HOME=str(home), FAKE_REMOTE_LOG=str(log),
        FAKE_REMOTE_RESULT=str(FIXTURES / 'a5000_result.json'), FAKE_LOCAL_RUN=str(run))
    command = [str(SCRIPT), scene, '--data', str(tmp_path), '--config', str(config)]
    return scene, run, config, home, log, env, command


def records(log):
    return [json.loads(line) for line in log.read_text().splitlines()]


@pytest.mark.parametrize('gpu', [0, 1])
def test_a5000_syncs_only_inputs_and_returns_standard_artifacts(tmp_path, monkeypatch, gpu):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    result = subprocess.run(command + ['--gpu', str(gpu), '--gpu-mem', '9000'], env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['count'] == 1
    settings = json.loads((run / 'detect.summary.json').read_text())['thresholds']
    assert settings['gpu_memory_limit_mb'] == 9000
    assert settings['tile_size_px'] == 256 and settings['tile_overlap_px'] == 64
    assert (run / 'detect.geojson').is_file() and (run / 'chips/ship-000001.png').is_file()
    assert not (home / 'maris/data/runs' / scene).exists()
    assert not list((home / 'maris').glob('.a5000*'))
    assert (home / 'maris/data/models/xview3_trial').is_dir()
    calls = records(log)
    inputs = [call for call in calls if call[0] == 'rsync' and call[-1].endswith(scene+'/')]
    assert len(inputs) == 1
    assert {Path(path).name for path in inputs[0][-3:-1]} == {'sigma0.tif', 'mask.tif'}
    assert all('prep.tif' not in ' '.join(call) for call in calls)
    compute = next(call[-1] for call in calls if '-m maris.detect' in call[-1])
    assert f'CUDA_VISIBLE_DEVICES={gpu} ' in compute and '--ensemble full' in compute
    assert json.loads(result.stdout)['ensemble'] == 'full'
    upload = next(call for call in calls if call[0] == 'rsync' and call[-1].endswith('models/xview3_trial/'))
    assert len(upload[upload.index('--')+1:-1]) == 6
    assert 'venv/bin/python' in compute and 'MARIS_DATA=' in compute
    assert ['import', 'torch'] in calls
    assert not any(call[0] == 'install' or 'uv" pip install' in call[-1] for call in calls)
    assert not list(run.glob('.a5000-*'))


@pytest.mark.parametrize('failure', ['detect', 'return', 'provenance', 'race', 'install'])
def test_a5000_failures_cleanup_only_owned_remote_files(tmp_path, monkeypatch, failure):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    sentinel = home / 'maris/other-user-data'
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b'leave alone')
    result = subprocess.run(command, env=dict(env, FAKE_REMOTE_FAIL=failure, FAKE_MISSING='timm'),
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert sentinel.read_bytes() == b'leave alone'
    assert not (home / 'maris/data/runs' / scene).exists()
    assert not list((home / 'maris').glob('.a5000*'))
    assert not (run / 'detect.summary.json').exists()
    assert not (run / 'chips').exists()
    if failure == 'race':
        assert (run / 'detect.geojson').read_text() == 'another local writer'
    else:
        assert not (run / 'detect.geojson').exists()


def test_a5000_existing_local_or_remote_results_refuse_overwrite(tmp_path, monkeypatch):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    remote = home / 'maris/data/runs' / scene
    remote.mkdir(parents=True)
    (remote / 'sigma0.tif').write_bytes(b'other scene owner')
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert (remote / 'sigma0.tif').read_bytes() == b'other scene owner'
    assert not (home / 'maris/.a5000.lock').exists()
    assert not any(call[0] == 'rsync' for call in records(log))
    log.unlink()
    (run / 'detect.geojson').write_text('local original')
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert not log.exists()
    assert (run / 'detect.geojson').read_text() == 'local original'


def test_a5000_full_hybrid_passes_all_models_and_configured_tile_budget(tmp_path, monkeypatch):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    result = subprocess.run(command + ['--ensemble', 'full', '--method', 'hybrid'], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    settings = json.loads((run / 'detect.summary.json').read_text())['thresholds']
    assert settings['gpu_memory_limit_mb'] == 22000
    assert settings['tile_size_px'] == 256 and settings['tile_overlap_px'] == 64
    calls = records(log)
    upload = next(call for call in calls if call[0] == 'rsync' and call[-1].endswith('models/xview3_trial/'))
    assert len(upload[upload.index('--')+1:-1]) == 6
    assert '--ignore-existing' in upload
    compute = next(call[-1] for call in calls if '-m maris.detect' in call[-1])
    assert '--ensemble full' in compute and '--method hybrid' in compute
    # The fake transport logs the uploaded file content before remote cleanup.
    config_upload = next(call for call in calls if call[0] == 'rsync' and '/third_party' in ' '.join(call))
    assert '/maris' in ' '.join(config_upload)


def test_a5000_explicit_r34_uses_one_checkpoint_and_one_gpu(tmp_path, monkeypatch):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    result = subprocess.run(command + ['--ensemble', 'r34', '--gpu', '1', '--gpu-mem', '4800'],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['ensemble'] == 'r34'
    calls = records(log)
    upload = next(call for call in calls if call[0] == 'rsync' and call[-1].endswith('models/xview3_trial/'))
    assert len(upload[upload.index('--')+1:-1]) == 1
    compute = next(call[-1] for call in calls if '-m maris.detect' in call[-1])
    assert 'CUDA_VISIBLE_DEVICES=1 ' in compute and '--ensemble r34' in compute
    settings = json.loads((run / 'detect.summary.json').read_text())['thresholds']
    assert settings['gpu_memory_limit_mb'] == 4800


@pytest.mark.parametrize('flag,value', [('--gpu', '-1'), ('--gpu-mem', 'nan'), ('--gpu-mem', '0')])
def test_a5000_bad_gpu_budget_never_connects(tmp_path, monkeypatch, flag, value):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    result = subprocess.run(command + [flag, value], env=env, capture_output=True, text=True)
    assert result.returncode != 0 and not log.exists()


def test_a5000_installs_only_missing_dependencies_preserving_cuda_torch(tmp_path, monkeypatch):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    result = subprocess.run(command, env=dict(env, FAKE_MISSING='timm,PIL'), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    calls = records(log)
    installs = [call for call in calls if call[0] == 'install']
    assert len(installs) == 1
    install = installs[0]
    assert 'https://pypi.org/simple' in install
    assert [arg for arg in install if '==' in arg] == ['Pillow==13.0.0', 'timm==1.0.22']
    assert ['constraint', 'torch==2.9.1\n'] in calls
    assert calls.index(['import', 'torch']) < calls.index(install)
    assert not any(arg.startswith('torch==') for arg in install)


def test_a5000_missing_torch_uses_cuda_index(tmp_path, monkeypatch):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    result = subprocess.run(command, env=dict(env, FAKE_TORCH='missing'), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    installs = [call for call in records(log) if call[0] == 'install']
    assert len(installs) == 1
    assert 'https://download.pytorch.org/whl/cu128' in installs[0]
    assert 'torch==2.9.1' in installs[0]


def test_a5000_existing_torch_without_cuda_fails_before_install_or_compute(tmp_path, monkeypatch):
    scene, run, config, home, log, env, command = fake_remote(tmp_path, monkeypatch)
    result = subprocess.run(command, env=dict(env, FAKE_TORCH='cpu'), capture_output=True, text=True)
    assert result.returncode != 0
    calls = records(log)
    assert not any(call[0] == 'install' or '-m maris.detect' in call[-1] for call in calls)
    assert not (home / 'maris/data/runs' / scene).exists()
    assert not (run / 'detect.geojson').exists()
