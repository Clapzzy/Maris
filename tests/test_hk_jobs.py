import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / 'fixtures' / 'hk'


@pytest.fixture
def hk(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location('hk_under_test', ROOT / 'scripts/hk.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'STATE', tmp_path / 'state')
    return module


@pytest.fixture
def fake_systemd(hk, monkeypatch, tmp_path):
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    launcher = bindir / 'systemd-run'
    launcher.write_text((FIXTURES / 'systemd-run').read_text().replace(
        '#!/usr/bin/env python3', f'#!{sys.executable}', 1))
    launcher.chmod(0o755)
    capture = tmp_path / 'launch.json'
    monkeypatch.setenv('PATH', str(bindir))
    monkeypatch.setenv('HK_FAKE_LAUNCH', str(capture))
    # Reap every fake launcher; no supervisor or workload is started.
    popen = hk.subprocess.Popen
    children = []

    def launch(*args, **kwargs):
        child = popen(*args, **kwargs)
        children.append((child, kwargs))
        return child

    monkeypatch.setattr(hk.subprocess, 'Popen', launch)
    yield capture, children
    for child, _ in children:
        child.wait(timeout=5)


@pytest.mark.parametrize('options, mem', [
    ([], '9G'),
    (['--mem', '4G'], '4G'),
    (['--mem=5G'], '5G'),
    (['--restart', '--env', 'FIXTURE_KEY', '--mem', '6G'], '6G'),
])
def test_scoped_launch(hk, fake_systemd, monkeypatch, options, mem):
    capture, children = fake_systemd
    monkeypatch.setattr(hk.time, 'time_ns', lambda: 123456789)
    command = ['echo', 'fixture value', '--mem', 'payload-argument']
    assert hk.main(['job', 'start', 'fixture', *options, '--', *command]) == 0
    child, kwargs = children[0]
    assert child.wait(timeout=5) == 0
    assert json.loads(capture.read_text()) == [
        '--user', '--scope', '--unit=hk-job-fixture-123456789',
        '-p', f'MemoryMax={mem}', '-p', 'MemorySwapMax=2G',
        sys.executable, str(ROOT / 'scripts/hk.py'), '_supervise', 'fixture',
    ]
    assert kwargs['start_new_session'] is True
    state = hk.job_state('fixture')
    assert state['pid'] == child.pid
    assert state['unit'] == 'hk-job-fixture-123456789.scope'
    assert state['mem'] == mem
    assert state['cmd'] == command
    assert state['restart'] is ('--restart' in options)
    assert state['env'] == (['FIXTURE_KEY'] if '--env' in options else [])


def test_configured_default_and_option_before_name(hk, fake_systemd, monkeypatch):
    monkeypatch.setattr(hk, 'cfg', lambda: {'settings': {'job_mem': '7G'}})
    assert hk.main(['job', 'start', '--mem', '3G', 'fixture', '--', 'true']) == 0
    assert hk.job_state('fixture')['mem'] == '3G'
    assert hk.main(['job', 'start', 'other', '--', 'true']) == 0
    assert hk.job_state('other')['mem'] == '7G'


def test_missing_systemd_falls_back_once(hk, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('PATH', str(tmp_path))  # no systemd-run executable
    popen = hk.subprocess.Popen
    calls = []

    def launch(argv, **kwargs):
        calls.append((argv, kwargs))
        if argv[0] == 'systemd-run':
            return popen(argv, **kwargs)  # real executable lookup failure
        return SimpleNamespace(pid=4242)

    monkeypatch.setattr(hk.subprocess, 'Popen', launch)
    assert hk.main(['job', 'start', 'fixture', '--restart', '--', 'true']) == 0
    assert calls[1][0] == [sys.executable, str(ROOT / 'scripts/hk.py'), '_supervise', 'fixture']
    assert calls[1][1] == calls[0][1]
    assert calls[1][1]['start_new_session'] is True
    state = hk.job_state('fixture')
    assert state['mem'] is None
    assert state['unit'] is None
    assert state['pid'] == 4242
    assert state['restart'] is True
    assert capsys.readouterr().err.splitlines() == [
        'warning: systemd-run unavailable; job has no memory cap',
    ]


@pytest.fixture
def fake_systemctl(monkeypatch, tmp_path):
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    command = bindir / 'systemctl'
    command.write_text((FIXTURES / 'systemctl').read_text().replace(
        '#!/usr/bin/env python3', f'#!{sys.executable}', 1))
    command.chmod(0o755)
    capture = tmp_path / 'show.json'
    monkeypatch.setenv('PATH', str(bindir))
    monkeypatch.setenv('HK_FAKE_SHOW', str(capture))
    return capture


def save_job(hk, **values):
    state = dict(name='fixture', pid=4242, cmd=['true'], cwd='/fixture',
                 restart=False, restarts=0, env=[], mem='9G', unit='hk-job-fixture-123.scope')
    state.update(values)
    directory = hk.job_dir('fixture')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'state.json').write_text(json.dumps(state))
    return state


@pytest.mark.parametrize('result, code, last_exit, expected', [
    ('oom-kill', '0', None, 'OOM'),
    ('oom-kill', '0', 0, 'OOM'),
    ('success', '0', 0, 'DONE'),
    ('resources', '0', 1, 'DEAD exit=1'),
    ('oom-kill', '1', 1, 'DEAD exit=1'),
])
def test_job_status_cap_and_scope_result(hk, fake_systemctl, monkeypatch, capsys,
                                        result, code, last_exit, expected):
    save_job(hk, last_exit=last_exit)
    monkeypatch.setattr(hk, 'alive', lambda pid: False)
    monkeypatch.setenv('HK_FAKE_RESULT', result)
    monkeypatch.setenv('HK_FAKE_SHOW_EXIT', code)
    assert hk.main(['job', 'status', 'fixture']) == 0
    assert f'job fixture: {expected} cap=9G restarts=0' in capsys.readouterr().out
    assert json.loads(fake_systemctl.read_text()) == [
        '--user', 'show', '-p', 'Result', 'hk-job-fixture-123.scope',
    ]


def test_legacy_job_status(hk, fake_systemctl, monkeypatch, capsys):
    state = save_job(hk)
    del state['unit'], state['mem']
    (hk.job_dir('fixture') / 'state.json').write_text(json.dumps(state))
    monkeypatch.setattr(hk, 'alive', lambda pid: False)
    assert hk.main(['job', 'status']) == 0
    assert 'job fixture: DEAD exit=None cap=none' in capsys.readouterr().out
    assert not fake_systemctl.exists()


@pytest.mark.parametrize('failure', ['missing', 'timeout'])
def test_status_without_systemctl(hk, monkeypatch, capsys, failure):
    save_job(hk)
    monkeypatch.setattr(hk, 'alive', lambda pid: False)
    error = hk.subprocess.TimeoutExpired('systemctl', 2) if failure == 'timeout' else FileNotFoundError()

    def unavailable(*args, **kwargs):
        assert kwargs['timeout'] == 2
        raise error

    monkeypatch.setattr(hk.subprocess, 'run', unavailable)
    assert hk.main(['job', 'status', 'fixture']) == 0
    assert 'DEAD exit=None cap=9G' in capsys.readouterr().out


def test_overall_status_shows_cap_and_oom(hk, fake_systemctl, monkeypatch, tmp_path, capsys):
    save_job(hk)
    monkeypatch.setenv('HK_FAKE_RESULT', 'oom-kill')
    monkeypatch.setattr(hk, 'ROOT', tmp_path)
    monkeypatch.setattr(hk, 'alive', lambda pid: False)
    monkeypatch.setattr(hk, 'deadlines', lambda: [])
    monkeypatch.setattr(hk, 'git', lambda *args, **kwargs: '')
    monkeypatch.setattr(hk, 'quota', lambda: [])
    assert hk.main(['status']) == 0
    assert 'job fixture: OOM cap=9G' in capsys.readouterr().out


def test_stop_targets_only_recorded_group(hk, monkeypatch, capsys):
    before = save_job(hk)
    monkeypatch.setattr(hk, 'alive', lambda pid: pid == 4242)
    signals = []
    monkeypatch.setattr(hk.os, 'killpg', lambda pgid, sig: signals.append((pgid, sig)))
    assert hk.main(['job', 'stop', 'fixture']) == 0
    assert signals == [(4242, hk.signal.SIGTERM)]
    state = hk.job_state('fixture')
    assert state.pop('stopped')
    assert state == before
    assert 'stopped fixture (pgid 4242)' in capsys.readouterr().out


def test_stop_dead_job_sends_no_signal(hk, monkeypatch, capsys):
    save_job(hk)
    monkeypatch.setattr(hk, 'alive', lambda pid: False)

    def unexpected_signal(*args):
        pytest.fail('dead job must not receive a signal')

    monkeypatch.setattr(hk.os, 'killpg', unexpected_signal)
    assert hk.main(['job', 'stop', 'fixture']) == 0
    assert 'fixture not running' in capsys.readouterr().out


def test_start_does_not_replace_running_job(hk, fake_systemd, monkeypatch):
    before = save_job(hk)
    monkeypatch.setattr(hk, 'alive', lambda pid: True)
    with pytest.raises(SystemExit, match=r'fixture is running \(pid 4242\)'):
        hk.main(['job', 'start', 'fixture', '--mem', '3G', '--', 'true'])
    assert hk.job_state('fixture') == before
    capture, children = fake_systemd
    assert children == []
    assert not capture.exists()


def test_tail_reads_recorded_log(hk, capsys):
    save_job(hk)
    assert hk.main(['job', 'tail', 'fixture']) == 0
    assert capsys.readouterr().out == '(no log)\n'
    (hk.job_dir('fixture') / 'log').write_text('old\nmiddle\nlast\n')
    assert hk.main(['job', '-n', '2', 'tail', 'fixture']) == 0
    assert capsys.readouterr().out == 'middle\nlast\n'


@pytest.mark.parametrize('running, stopped, expected', [
    (True, None, 'RUNNING'),
    (False, 'fixture-stop-time', 'STOPPED'),
])
def test_running_and_stopped_status(hk, fake_systemctl, monkeypatch, capsys,
                                    running, stopped, expected):
    save_job(hk, stopped=stopped)
    monkeypatch.setattr(hk, 'alive', lambda pid: running)
    assert hk.main(['job', 'status', 'fixture']) == 0
    assert f'job fixture: {expected} cap=9G' in capsys.readouterr().out
    assert not fake_systemctl.exists()


@pytest.mark.parametrize('case', json.loads((FIXTURES / 'supervisor-cases.json').read_text()),
                         ids=lambda case: case['name'])
def test_restart_supervision(hk, monkeypatch, tmp_path, case):
    original = save_job(hk, restart=case['restart'], env=['FIXTURE_KEY'])
    monkeypatch.setattr(hk, 'ROOT', tmp_path)
    monkeypatch.setattr(hk, 'DATA', tmp_path / 'data')
    (tmp_path / '.venv').mkdir()
    # Never open the repository's .env or launch a real workload.
    monkeypatch.setattr(hk, 'dotenv', lambda: {'FIXTURE_KEY': 'fixture-value'})
    handlers = {}
    monkeypatch.setattr(hk.signal, 'signal', lambda sig, handler: handlers.update({sig: handler}))
    sleeps, launches = [], []
    monkeypatch.setattr(hk.time, 'sleep', sleeps.append)
    exits = iter(case['exits'])

    def launch(argv, **kwargs):
        code = next(exits)
        launches.append((argv, kwargs))
        return SimpleNamespace(wait=lambda: code)

    monkeypatch.setattr(hk.subprocess, 'Popen', launch)
    assert hk.main(['_supervise', 'fixture']) is None
    state = hk.job_state('fixture')
    assert state['last_exit'] == case['exits'][-1]
    assert state['restarts'] == case['restarts']
    assert state['ended']
    assert sleeps == case['sleeps']
    assert len(launches) == len(case['exits'])
    assert hk.signal.SIGTERM in handlers
    for argv, options in launches:
        assert argv == ['true']
        assert options['cwd'] == '/fixture'
        assert options['env']['MARIS_DATA'] == str(tmp_path / 'data')
        assert options['env']['FIXTURE_KEY'] == 'fixture-value'
        assert options['env']['PATH'].startswith(str(tmp_path / '.venv/bin') + ':')
        assert options['stderr'] == hk.subprocess.STDOUT
        # Workloads inherit the supervisor's process group and scope.
        assert not options.get('start_new_session', False)
        assert 'process_group' not in options
    for key in ('pid', 'mem', 'unit', 'restart', 'cmd'):
        assert state[key] == original[key]
    lines = (hk.job_dir('fixture') / 'log').read_text().splitlines()
    assert len(lines) == 2 * len(case['exits'])
    for line, code in zip(lines[1::2], case['exits']):
        assert line.endswith(f'exit {code}')


def test_supervisor_terminates_child_on_sigterm(hk, monkeypatch):
    save_job(hk, restart=True)
    monkeypatch.setattr(hk, 'dotenv', lambda: {})
    handlers, terminated = {}, []
    monkeypatch.setattr(hk.signal, 'signal', lambda sig, handler: handlers.update({sig: handler}))
    child = SimpleNamespace(poll=lambda: None, terminate=lambda: terminated.append(True))

    def wait():
        handlers[hk.signal.SIGTERM]()

    child.wait = wait
    monkeypatch.setattr(hk.subprocess, 'Popen', lambda *args, **kwargs: child)
    with pytest.raises(SystemExit) as stopped:
        hk.main(['_supervise', 'fixture'])
    assert stopped.value.code == 0
    assert terminated == [True]
    assert hk.job_state('fixture')['restarts'] == 0
