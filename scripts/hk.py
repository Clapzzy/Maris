#!/usr/bin/env python3
"""Hackathon command center: Codex sessions, checks, merges, long jobs, CDSE JupyterLab.

State lives in <repo>/.hk (git-ignored). Worktrees live in <repo>/../maris-wt/<task>.
Nothing here reads model output to make decisions; the Claude command center does that.
"""
import argparse, fcntl, json, os, re, signal, shlex, subprocess, sys, time, tomllib, uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get('HK_STATE', ROOT / '.hk'))
WT_ROOT = Path(os.environ.get('HK_WORKTREES', ROOT.parent / (ROOT.name + '-wt')))
DATA = Path(os.environ.get('MARIS_DATA', ROOT / 'data'))
TZ = ZoneInfo('Europe/Sofia')
CODEX = os.environ.get('HK_CODEX', 'codex')


def cfg():
    return tomllib.loads((ROOT / 'scripts/hk.toml').read_text())


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def git(*args, cwd=ROOT, check=True):
    r = subprocess.run(['git', *args], cwd=cwd, text=True, capture_output=True)
    if check and r.returncode:
        raise SystemExit(f'git {" ".join(args)}: {r.stderr.strip() or r.stdout.strip()}')
    return r.stdout.strip()


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def dotenv():
    """Secrets file for hk's own use. Values never go to stdout or into prompts."""
    out = {}
    path = ROOT / '.env'
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


# ---------- run registry ----------

def runs():
    path = STATE / 'runs.jsonl'
    latest = {}
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                row = json.loads(line)
                latest[row['id']] = row
            except (ValueError, KeyError):
                pass
    return sorted(latest.values(), key=lambda r: r['started'])


def record(row):
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / 'runs.jsonl').open('a') as f:
        f.write(json.dumps(row) + '\n')


def running_rows():
    return [r for r in runs() if r.get('phase') == 'running' and alive(r.get('pid'))]


# ---------- quota (rate-limit metadata only) ----------

def quota():
    root = Path(os.environ.get('HK_ROLLOUT_ROOT', Path.home() / '.codex/sessions'))
    snaps, current = [], time.time()
    if not root.exists():
        return []
    for path in root.rglob('*.jsonl'):
        if path.stat().st_mtime < current - 8 * 86400:
            continue
        with path.open(errors='replace') as handle:
            for line in handle:
                if 'rate_limits' not in line:
                    continue
                try:
                    row = json.loads(line)
                    lim = row.get('payload', {}).get('rate_limits') or row.get('rate_limits')
                    five, week = lim['primary'], lim['secondary']
                    if float(week['resets_at']) <= current:
                        continue
                    stamp = row.get('timestamp')
                    stamp = datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() if stamp else path.stat().st_mtime
                    snaps.append(dict(stamp=stamp, week_reset=float(week['resets_at']), week_used=float(week['used_percent']),
                                      five_reset=float(five['resets_at']),
                                      five_used=float(five['used_percent']) if float(five['resets_at']) > current else 0.0))
                except (ValueError, TypeError, KeyError, AttributeError):
                    continue
    accounts = []
    for s in sorted(snaps, key=lambda s: s['stamp']):
        i = next((i for i, a in enumerate(accounts) if abs(a['week_reset'] - s['week_reset']) <= 90), None)
        if i is None:
            accounts.append(s)
        else:
            accounts[i] = s
    return accounts


def quota_line(accounts):
    if not accounts:
        return 'quota: unknown (no recent rollouts)'
    parts = []
    for a in accounts:
        reset = datetime.fromtimestamp(a['five_reset'], TZ).strftime('%H:%M') if a['five_used'] else '-'
        parts.append(f"5h {a['five_used']:.0f}% (reset {reset}) wk {a['week_used']:.0f}%")
    return 'quota: ' + ' | '.join(parts)


# ---------- tasks and worktrees ----------

def task_file(name):
    hits = sorted((ROOT / 'tasks').glob(f'{name}*.md'))
    hits = [h for h in hits if not h.name.endswith(('.review.md', '.inspect.md')) and h.name != 'README.md']
    if len(hits) != 1:
        raise SystemExit(f'task {name!r}: {len(hits)} matches in tasks/')
    return hits[0]


def task_name(name):
    return task_file(name).stem


def field(text, label):
    m = re.search(rf'^\*\*{label}\.\*\*\s*(.+)$', text, re.M)
    return m[1].strip() if m else ''


def worktree(task):
    wt = WT_ROOT / task
    trunk = cfg()['settings']['trunk']
    if not wt.exists():
        WT_ROOT.mkdir(parents=True, exist_ok=True)
        exists = subprocess.run(['git', 'show-ref', '--verify', '--quiet', 'refs/heads/' + task], cwd=ROOT).returncode == 0
        git('worktree', 'add', *([str(wt), task] if exists else ['-b', task, str(wt), trunk]))
        DATA.mkdir(parents=True, exist_ok=True)
        if not (wt / 'data').exists():
            (wt / 'data').symlink_to(DATA)
        if (ROOT / '.venv').exists() and not (wt / '.venv').exists():
            (wt / '.venv').symlink_to(ROOT / '.venv')
    if git('branch', '--show-current', cwd=wt) != task:
        raise SystemExit(f'{wt} is not on branch {task}')
    return wt


def checkpoint(wt, message):
    git('add', '-A', cwd=wt)
    staged = git('diff', '--cached', '--name-only', '--diff-filter=ACMR', cwd=wt).splitlines()   # deletions are always allowed
    removed = git('diff', '--cached', '--name-only', '--diff-filter=D', cwd=wt).splitlines()
    bad = [p for p in staged if p in ('.env', '.venv', 'data', '.hk') or p.startswith(('data/', '.hk/', '.venv/'))
           or p.endswith(('.pt', '.tif', '.zip', '.SAFE', '.nc'))]
    if bad:
        git('reset', '-q', cwd=wt)
        raise SystemExit('refused to commit: ' + ', '.join(bad[:5]))
    if staged or removed:
        git('commit', '-q', '-m', message, cwd=wt)


def child_env(secret_names):
    keep = ('PATH', 'HOME', 'LANG', 'TZ', 'TERM', 'XDG_CACHE_HOME', 'PIP_CACHE_DIR', 'UV_CACHE_DIR')
    env = {k: os.environ[k] for k in keep if k in os.environ}
    venv = ROOT / '.venv'
    if venv.exists():
        env['VIRTUAL_ENV'] = str(venv)
        env['PATH'] = f"{venv / 'bin'}:{env.get('PATH', '')}"
    env['MARIS_DATA'] = str(DATA)
    if secret_names:
        secrets = dotenv()
        missing = [n for n in secret_names if n not in secrets]
        if missing:
            raise SystemExit('not in .env: ' + ', '.join(missing))
        env.update({n: secrets[n] for n in secret_names})
    return env


# ---------- commands ----------

def cmd_new(a):
    nums = [int(p.name[:3]) for p in (ROOT / 'tasks').glob('[0-9][0-9][0-9]-*.md')]
    name = f'{(max(nums) + 1) if nums else 1:03d}-{a.name}'
    text = (ROOT / 'tasks/_template.md').read_text().replace('{name}', name).replace('{area}', a.area or '')
    (ROOT / 'tasks' / (name + '.md')).write_text(text)
    print(f'tasks/{name}.md')


def cmd_spawn(a):
    c = cfg()
    role = c['roles'].get(a.role) or sys.exit(f'unknown role {a.role}')
    task = task_name(a.task)
    text = task_file(a.task).read_text()
    if '## Decisions needed' in text and a.role != 'probe':
        sys.exit('open decisions in the task file: only a probe may start')
    busy = running_rows()
    if any(r['task'] == task for r in busy):
        sys.exit(f'{task} already has a running session')
    if len(busy) >= c['settings']['max_parallel'] and not a.force:
        sys.exit(f"{len(busy)} sessions running (max {c['settings']['max_parallel']})")
    accounts = quota()
    best = max((100 - acc['five_used'] for acc in accounts), default=None)
    if best is not None and best < c['settings']['min_window_left'] and not a.force:
        resets = sorted(datetime.fromtimestamp(acc['five_reset'], TZ).strftime('%H:%M') for acc in accounts if acc['five_used'])
        sys.exit(f'every account has <{c["settings"]["min_window_left"]}% of its 5h window left; next reset {resets[0] if resets else "?"}')
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / 'locks').mkdir(exist_ok=True)
    with (STATE / 'locks' / task).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(f'{task} is locked by another launch')
        wt = worktree(task)
        # Bring the task branch up to date with main (answers written there, merged neighbours).
        if not git('status', '--porcelain', '--untracked-files=no', cwd=wt):
            r = subprocess.run(['git', 'merge', '-q', '--no-edit', c['settings']['trunk']], cwd=wt, capture_output=True, text=True)
            if r.returncode and union_resolve(wt):
                git('commit', '-q', '--no-edit', cwd=wt)
            elif r.returncode:
                subprocess.run(['git', 'merge', '--abort'], cwd=wt)
                print(f"warning: {task} conflicts with {c['settings']['trunk']}; the session starts from the branch as it is")
        ident = datetime.now(timezone.utc).strftime('%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:6]
        run_dir = STATE / 'runs' / ident
        run_dir.mkdir(parents=True)
        scratch = STATE / 'scratch' / task
        scratch.mkdir(parents=True, exist_ok=True)
        tf = wt / 'tasks' / (task + '.md')
        values = dict(task=task, task_file=tf, worktree=wt, branch=task, area=field(text, 'Area') or 'the task file',
                      scratch=scratch, data=DATA, increments=a.increments, ask=a.ask or '(see task file)', note=a.note or '',
                      review_file=wt / 'tasks' / (task + '.review.md'), inspect_file=wt / 'tasks' / (task + '.inspect.md'),
                      base=git('merge-base', c['settings']['trunk'], 'HEAD', cwd=wt))
        prompt = (ROOT / 'scripts/prompts' / (a.role + '.md')).read_text().format_map(values)
        (run_dir / 'prompt.md').write_text(prompt)
        secrets = [s for s in (a.secrets or '').split(',') if s]
        writable = [str(scratch), str(run_dir), str(DATA), str(ROOT / '.venv')]   # sessions may pip install into the shared venv
        cache = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache'))
        writable += [str(cache / 'pip'), str(cache / 'uv')]
        command = [CODEX, 'exec', '--json', '-m', role['model'], '-c', 'model_reasoning_effort=' + role['effort'],
                   '-c', 'features.fast_mode=false', '-s', role['sandbox'],
                   '-c', 'sandbox_workspace_write.network_access=true',
                   '-c', 'sandbox_workspace_write.writable_roots=' + json.dumps(writable),
                   '-C', str(wt), '-o', str(run_dir / 'last.md'), prompt]
        row = dict(id=ident, task=task, role=a.role, model=role['model'], worktree=str(wt), started=now(),
                   phase='running', pid=os.getpid(), secrets=secrets, forced=a.force,
                   quota_before=[round(x['five_used']) for x in accounts])
        record(row)
        t0 = time.monotonic()
        code, phase = 1, 'failed'
        try:
            log_path = run_dir / 'run.log'
            with log_path.open('ab', buffering=0) as log:
                child = subprocess.Popen(command, cwd=wt, env=child_env(secrets), stdin=subprocess.DEVNULL,
                                         stdout=log, stderr=log, start_new_session=True)
                size, grew = 0, time.monotonic()
                try:
                    while child.poll() is None:
                        s = log_path.stat().st_size
                        if s != size:
                            size, grew = s, time.monotonic()
                        if time.monotonic() - grew > c['settings']['stall_seconds']:
                            phase = 'stalled'
                            os.killpg(child.pid, signal.SIGTERM)
                            break
                        time.sleep(2)
                    code = child.wait(timeout=30)
                except BaseException:
                    os.killpg(child.pid, signal.SIGTERM)
                    raise
            content = log_path.read_text(errors='replace')
            m = re.search(r'"(?:thread_id|session_id)"\s*:\s*"([0-9a-f-]{20,})"', content)
            row['session_id'] = m[1] if m else None
            if phase != 'stalled':
                limited = re.search(r'usage.limit|rate.limit|quota.exceeded', content, re.I)
                phase = 'done' if code == 0 else ('no-quota' if limited else 'failed')
            if a.role in ('implement', 'fix'):
                checkpoint(wt, f'{task}: wip {ident}')
            if a.role == 'review' and code == 0 and (run_dir / 'last.md').exists():
                (wt / 'tasks' / (task + '.review.md')).write_text((run_dir / 'last.md').read_text())
                checkpoint(wt, f'{task}: review {ident}')
        finally:
            row.update(phase=phase, exit=code, minutes=round((time.monotonic() - t0) / 60, 1), ended=now(),
                       quota_after=[round(x['five_used']) for x in quota()])
            record(row)
        show(row)
        return 0 if code == 0 else 1


def show(row):
    print(f"{row['id']} {row['task']} {row['role']} {row['model']} {row['phase']} exit={row.get('exit')} "
          f"{row.get('minutes', '?')}min quota {row.get('quota_before')}->{row.get('quota_after')}")
    last = STATE / 'runs' / row['id'] / 'last.md'
    if last.exists():
        lines = [l for l in last.read_text().splitlines() if l.strip()]
        print('\n'.join(lines[:12]))
        if len(lines) > 12:
            print(f'... ({len(lines) - 12} more lines in {last})')
    elif row['phase'] != 'running':
        print(f"no final message; log {STATE / 'runs' / row['id'] / 'run.log'}")


def cmd_result(a):
    rows = runs()
    if a.id:
        rows = [r for r in rows if r['id'] == a.id or r['task'].startswith(a.id)]
    if not rows:
        sys.exit('no runs')
    show(rows[-1])


def receipt_path(task, sha):
    return STATE / 'receipts' / task / (sha + '.json')


def cmd_check(a):
    c = cfg()
    if a.task in ('main', c['settings']['trunk']):
        task, wt = c['settings']['trunk'], ROOT
    else:
        task = task_name(a.task)
        wt = worktree(task)
        checkpoint(wt, f'{task}: checkpoint before check')
    sha = git('rev-parse', 'HEAD', cwd=wt)
    log = STATE / 'receipts' / task / (sha + '.log')
    log.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    env = child_env([])
    with log.open('w') as f:
        code = subprocess.run(c['settings']['check'], shell=True, cwd=wt, env=env, stdout=f, stderr=subprocess.STDOUT).returncode
    dirty = bool(git('status', '--porcelain', '--untracked-files=no', cwd=wt))
    rec = dict(task=task, sha=sha, exit=code, dirty=dirty, seconds=round(time.monotonic() - t0), at=now(), log=str(log))
    receipt_path(task, sha).write_text(json.dumps(rec))
    print(f"check {task} {sha[:8]} exit={code} {rec['seconds']}s{' DIRTY' if dirty else ''} log={log}")
    if code:
        print('\n'.join(log.read_text(errors='replace').splitlines()[-25:]))
    return code


UNION_FILES = ('config.yaml', 'requirements.txt', 'requirements-lab.txt')


def union_resolve(wt):
    """Both sides only appended sections to a shared settings file: keep both. Anything else stays a conflict."""
    conflicted = git('diff', '--name-only', '--diff-filter=U', cwd=wt).splitlines()
    if not conflicted or any(f not in UNION_FILES for f in conflicted):
        return False
    pattern = re.compile(r'<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n', re.S)
    for f in conflicted:
        path = wt / f
        text = pattern.sub(lambda m: m[1] + ('\n' if f == 'config.yaml' else '') + m[2], path.read_text())
        if '<<<<<<<' in text or '>>>>>>>' in text:
            return False
        if f == 'config.yaml':
            import yaml  # noqa: needs the venv; a broken file must fail here, not later
            yaml.safe_load(text)
        path.write_text(text)
        git('add', f, cwd=wt)
    return True


def passing(task, sha):
    p = receipt_path(task, sha)
    if not p.exists():
        return False
    r = json.loads(p.read_text())
    return r['exit'] == 0 and not r['dirty']


def cmd_merge(a):
    c = cfg()
    trunk = c['settings']['trunk']
    task = task_name(a.task)
    wt = worktree(task)
    if git('status', '--porcelain', '--untracked-files=no'):
        sys.exit('trunk checkout is dirty; commit or stash first')
    if git('branch', '--show-current') != trunk:
        sys.exit(f'repo checkout is not on {trunk}')
    if subprocess.run(['git', 'merge-base', '--is-ancestor', trunk, 'HEAD'], cwd=wt).returncode:
        r = subprocess.run(['git', 'merge', '-q', '--no-edit', trunk], cwd=wt, capture_output=True, text=True)
        if r.returncode and union_resolve(wt):
            git('commit', '-q', '--no-edit', cwd=wt)
            r = subprocess.CompletedProcess([], 0)
        if r.returncode:
            subprocess.run(['git', 'merge', '--abort'], cwd=wt)
            sys.exit(f'{task} conflicts with {trunk}; spawn a fix session with "merge {trunk} and resolve"')
        sys.exit(f'merged {trunk} into {task}; run `hk check {task}` again, then merge')
    sha = git('rev-parse', 'HEAD', cwd=wt)
    if not passing(task, sha) and not a.no_check:
        sys.exit(f'no passing clean check for {task} at {sha[:8]}; run `hk check {task}`')
    git('merge', '--squash', task)
    tf = task_file(task)
    text = tf.read_text()
    title = field(text, 'Title')
    title = task if not title or title.startswith('(') else title
    tf.write_text(re.sub(r'^\*\*Status\.\*\*.*$', f'**Status.** merged {sha[:8]}', text, count=1, flags=re.M))
    git('add', str(tf.relative_to(ROOT)))
    git('commit', '-q', '-m', f'{task}: {title}')
    print(f'merged {task} -> {trunk} {git("rev-parse", "--short", "HEAD")}' + (' (unchecked)' if a.no_check else ''))
    # Main now holds everything the branch had; restart the branch from main so a later fix session cannot conflict with its own squash.
    git('reset', '-q', '--hard', trunk, cwd=wt)
    if a.push:
        return push(c)
    return 0


def push(c):
    remote, trunk = c['settings']['remote'], c['settings']['trunk']
    if remote not in git('remote').split():
        sys.exit(f'no remote {remote}; add it with git remote add {remote} URL')
    git('fetch', '-q', remote)
    behind = git('rev-list', '--count', f'HEAD..{remote}/{trunk}', check=False) or '0'
    if behind != '0':
        sys.exit(f'{remote}/{trunk} has {behind} new commits; run `hk sync`, `hk check main`, then push')
    git('push', '-q', remote, trunk)
    print(f'pushed {trunk} to {remote}')
    return 0


def cmd_sync(a):
    c = cfg()
    if git('status', '--porcelain', '--untracked-files=no'):
        sys.exit('trunk checkout is dirty')
    r = subprocess.run(['git', 'pull', '--rebase', '-q', c['settings']['remote'], c['settings']['trunk']], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode:
        subprocess.run(['git', 'rebase', '--abort'], cwd=ROOT)
        sys.exit('pull --rebase failed (aborted): ' + r.stderr.strip()[:400])
    print('synced', git('log', '-1', '--format=%h %s'))
    if a.push:
        return push(c)
    return 0


# ---------- long jobs (host processes the Codex sandbox must not own) ----------

def job_dir(name):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,40}', name):
        sys.exit('job names are lowercase letters, digits, - and _')
    return STATE / 'jobs' / name


def job_state(name):
    p = job_dir(name) / 'state.json'
    return json.loads(p.read_text()) if p.exists() else None


def cmd_job(a):
    if a.verb == 'status':
        return job_status(a.name)
    if a.verb == 'start':
        argv, restart, envs = list(a.argv), a.restart, a.env or ''
        mem = a.mem if a.mem is not None else cfg()['settings']['job_mem']
        while argv and argv[0] != '--':           # options may also follow NAME
            opt = argv.pop(0)
            if opt == '--restart':
                restart = True
            elif opt == '--env' and argv:
                envs = argv.pop(0)
            elif opt == '--mem' and argv:
                mem = argv.pop(0)
            elif opt.startswith('--mem='):
                mem = opt.split('=', 1)[1]
            elif a.name is None and not opt.startswith('-'):
                a.name = opt
            else:
                argv.insert(0, opt)
                break
        cmd = argv[1:] if argv[:1] == ['--'] else argv
        if not cmd:
            sys.exit('usage: hk job start NAME [--mem 9G] [--restart] [--env A,B] -- command ...')
        if not a.name:
            sys.exit('job name required')
        d = job_dir(a.name)
        st = job_state(a.name)
        if st and alive(st['pid']):
            sys.exit(f"{a.name} is running (pid {st['pid']})")
        d.mkdir(parents=True, exist_ok=True)
        unit = f'hk-job-{a.name}-{time.time_ns()}'
        st = dict(name=a.name, cmd=cmd, cwd=os.getcwd(), restart=restart, env=[e for e in envs.split(',') if e],
                  started=now(), restarts=0, mem=mem, unit=unit + '.scope')
        (d / 'state.json').write_text(json.dumps(st))
        supervisor = [sys.executable, str(Path(__file__).resolve()), '_supervise', a.name]
        launch_options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True)
        try:
            sup = subprocess.Popen(['systemd-run', '--user', '--scope', f'--unit={unit}',
                                    '-p', f'MemoryMax={mem}', '-p', 'MemorySwapMax=2G', *supervisor],
                                   **launch_options)
        except FileNotFoundError:
            print('warning: systemd-run unavailable; job has no memory cap', file=sys.stderr)
            st.update(mem=None, unit=None)
            (d / 'state.json').write_text(json.dumps(st))
            sup = subprocess.Popen(supervisor, **launch_options)
        st['pid'] = sup.pid
        (d / 'state.json').write_text(json.dumps(st))
        print(f'started {a.name} pid {sup.pid}; log {d / "log"}')
        return 0
    if not a.name:
        sys.exit('job name required')
    d = job_dir(a.name)
    st = job_state(a.name)
    if not st:
        sys.exit(f'no job {a.name}')
    if a.verb == 'tail':
        log = d / 'log'
        print('\n'.join(log.read_text(errors='replace').splitlines()[-a.lines:]) if log.exists() else '(no log)')
        return 0
    if a.verb == 'stop':
        if not alive(st['pid']):
            print(f'{a.name} not running')
            return 0
        os.killpg(int(st['pid']), signal.SIGTERM)   # exact process group recorded at start
        st['stopped'] = now()
        (d / 'state.json').write_text(json.dumps(st))
        print(f"stopped {a.name} (pgid {st['pid']})")
        return 0


def cmd_supervise(a):
    d = job_dir(a.name)
    st = json.loads((d / 'state.json').read_text())
    secrets = dotenv()
    env = dict(os.environ, MARIS_DATA=str(DATA), **{k: secrets[k] for k in st['env'] if k in secrets})
    venv = ROOT / '.venv'
    if venv.exists():
        env['PATH'] = f"{venv / 'bin'}:{env['PATH']}"
    child = None

    def stop(*_):
        if child and child.poll() is None:
            child.terminate()
        sys.exit(0)
    signal.signal(signal.SIGTERM, stop)
    while True:
        with (d / 'log').open('a') as log:
            log.write(f'--- {now()} start: {shlex.join(st["cmd"])}\n')
            log.flush()
            try:
                child = subprocess.Popen(st['cmd'], cwd=st['cwd'], env=env, stdout=log, stderr=subprocess.STDOUT)
                code = child.wait()
            except OSError as err:
                log.write(f'--- cannot start: {err}\n')
                code = 127
            log.write(f'--- {now()} exit {code}\n')
        st = json.loads((d / 'state.json').read_text())
        st.update(last_exit=code, ended=now())
        if not st['restart'] or code == 127 or st.get('stopped'):   # --restart means always on, even after exit 0
            (d / 'state.json').write_text(json.dumps(st))
            return
        st['restarts'] += 1
        (d / 'state.json').write_text(json.dumps(st))
        time.sleep(min(300, 10 * st['restarts']))


def job_scope_result(st):
    if not st.get('unit'):
        return None
    try:
        result = subprocess.run(['systemctl', '--user', 'show', '-p', 'Result', st['unit']],
                                capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            if line.startswith('Result='):
                return line.split('=', 1)[1].strip()
    return None


def job_status(only=None):
    root = STATE / 'jobs'
    names = [only] if only else sorted(p.name for p in root.iterdir()) if root.exists() else []
    for n in names:
        st = job_state(n)
        if not st:
            continue
        log = job_dir(n) / 'log'
        age = int(time.time() - log.stat().st_mtime) // 60 if log.exists() else None
        last = log.read_text(errors='replace').splitlines()[-1][:90] if log.exists() and log.stat().st_size else ''
        if alive(st['pid']):
            state = 'RUNNING'
        elif st.get('stopped'):
            state = 'STOPPED'
        elif job_scope_result(st) == 'oom-kill':
            state = 'OOM'
        elif st.get('last_exit') == 0 and not st.get('restart'):
            state = 'DONE'
        else:
            state = f"DEAD exit={st.get('last_exit')}"
        print(f"job {n}: {state} cap={st.get('mem') or 'none'} restarts={st.get('restarts', 0)} log {age}m old | {last}")
    return 0


# ---------- status ----------

def deadlines(limit=2):
    out, t = [], datetime.now(TZ)
    for when, what in sorted(cfg().get('deadlines', {}).items()):
        d = datetime.strptime(when, '%Y-%m-%d %H:%M').replace(tzinfo=TZ)
        if d > t:
            mins = int((d - t).total_seconds() // 60)
            out.append(f'{d:%a %H:%M} in {mins // 60}h{mins % 60:02d}m  {what}')
    return out[:limit]


def cmd_status(a):
    print(datetime.now(TZ).strftime('now %a %d %b %H:%M Sofia'))
    for d in deadlines():
        print('deadline', d)
    for r in running_rows():
        mins = (datetime.now(timezone.utc) - datetime.fromisoformat(r['started'])).seconds // 60
        print(f"RUNNING {r['id']} {r['task']} {r['role']} {mins}m")
    stale = [r for r in runs() if r.get('phase') == 'running' and not alive(r.get('pid'))]
    for r in stale:
        print(f"LOST {r['id']} {r['task']} {r['role']} (launcher died; read its log)")
    for r in [r for r in runs() if r.get('phase') != 'running'][-3:]:
        print(f"last {r['id']} {r['task']} {r['role']} {r['phase']} exit={r.get('exit')} {r.get('minutes')}min")
    job_status()
    for p in sorted((ROOT / 'tasks').glob('[0-9][0-9][0-9]-*.md')):
        if p.name.endswith(('.review.md', '.inspect.md')):
            continue
        t = p.read_text()
        st = field(t, 'Status')
        if st.startswith(('merged', 'dropped')):
            continue
        wt = WT_ROOT / p.stem / 'tasks' / p.name
        if wt.exists():
            t = wt.read_text()
            st = field(t, 'Status') or st
        nxt = re.search(r'^## Next\s*\n+(.+)$', t, re.M)
        print(f"task {p.stem}: {st or '?'} | next: {(nxt[1] if nxt else '')[:70]}")
    dirty = git('status', '--porcelain', '--untracked-files=no')
    print(f"trunk {git('branch', '--show-current')} {git('log', '-1', '--format=%h %s')[:60]}{' DIRTY' if dirty else ''}")
    print(quota_line(quota()))
    return 0


def cmd_quota(a):
    print(quota_line(quota()))
    week = [r for r in runs() if r.get('ended')]
    by = {}
    for r in week:
        by.setdefault(r['role'], []).append(r.get('minutes') or 0)
    for role, mins in sorted(by.items()):
        print(f'{role}: {len(mins)} sessions, {sum(mins):.0f} min')
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog='hk')
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('status')
    sub.add_parser('quota')
    s = sub.add_parser('new'); s.add_argument('name'); s.add_argument('--area')
    s = sub.add_parser('spawn'); s.add_argument('role'); s.add_argument('task')
    s.add_argument('--ask'); s.add_argument('--note'); s.add_argument('--increments', type=int, default=3, choices=(1, 2, 3))
    s.add_argument('--secrets', help='comma-separated .env names to pass to the session'); s.add_argument('--force', action='store_true')
    s = sub.add_parser('result'); s.add_argument('id', nargs='?')
    s = sub.add_parser('check'); s.add_argument('task')
    s = sub.add_parser('merge'); s.add_argument('task'); s.add_argument('--push', action='store_true')
    s.add_argument('--no-check', action='store_true', help='after code freeze only, with the founder\'s yes')
    s = sub.add_parser('sync'); s.add_argument('--push', action='store_true')
    s = sub.add_parser('job'); s.add_argument('verb', choices=('start', 'status', 'tail', 'stop')); s.add_argument('name', nargs='?')
    s.add_argument('--restart', action='store_true'); s.add_argument('--env'); s.add_argument('-n', dest='lines', type=int, default=30)
    s.add_argument('--mem', help='job memory cap (default: settings.job_mem in hk.toml)')
    s.add_argument('argv', nargs=argparse.REMAINDER)
    s = sub.add_parser('_supervise'); s.add_argument('name')
    s = sub.add_parser('lab', add_help=False); s.add_argument('rest', nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    if a.cmd == 'lab':
        os.execv(sys.executable, [sys.executable, str(ROOT / 'scripts/lab.py'), *a.rest])
    return {'status': cmd_status, 'quota': cmd_quota, 'new': cmd_new, 'spawn': cmd_spawn, 'result': cmd_result,
            'check': cmd_check, 'merge': cmd_merge, 'sync': cmd_sync, 'job': cmd_job, '_supervise': cmd_supervise}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
