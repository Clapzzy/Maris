#!/usr/bin/env bash
# Start as a separate command-center job alongside sunday-batch.
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
exec "${PYTHON:-$repo/.venv/bin/python}" - "$repo" "$@" <<'PY'
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

root = Path(sys.argv.pop(1))
sys.path.insert(0, str(root))
from maris import run, scenes
from maris.scene_id import canonical, data_root, interval


def main():
    parser = argparse.ArgumentParser(description='Wait for successful CFAR, then prepare isolated Hybrid and xView3 runs.')
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--scene', type=canonical, help='Exact scene chosen by sunday-batch')
    choice.add_argument('--since', type=scenes.utc, help='Choose newest successful CFAR acquisition since this UTC time')
    parser.add_argument('--data', type=Path, default=data_root())
    parser.add_argument('--config', type=Path, default=root / 'config.yaml')
    parser.add_argument('--poll-seconds', type=float, help='Default: run.every_seconds from config')
    parser.add_argument('--wait-timeout', type=float, help='Optional maximum seconds to wait for CFAR')
    args = parser.parse_args()
    data, config = args.data.resolve(), args.config.resolve()
    every = run.load_settings(config)['every_seconds'] if args.poll_seconds is None else args.poll_seconds
    if not math.isfinite(every) or every <= 0:
        raise ValueError('--poll-seconds must be positive and finite')
    if args.wait_timeout is not None and (not math.isfinite(args.wait_timeout) or args.wait_timeout <= 0):
        raise ValueError('--wait-timeout must be positive and finite')
    started = time.monotonic()
    while True:
        paths = ([data / 'runs' / args.scene / 'run.summary.json'] if args.scene else
                 sorted((data / 'runs').glob('*/run.summary.json'), reverse=True))
        ready = []
        for path in paths:
            if not path.is_file():
                continue
            scene = canonical(path.parent.name)
            if args.since and interval(scene)[0] < args.since:
                continue
            summary = run.read_summary(path, scene)
            if args.scene and summary.get('status') == 'failed':
                raise RuntimeError(f'CFAR failed for {scene}; inspect {path}')
            if summary.get('status') == 'ok' and summary.get('thresholds', {}).get('method') == 'cfar':
                ready.append(scene)
        if ready:
            scene = max(ready, key=lambda name: (interval(name)[0], name))
            break
        elapsed = time.monotonic() - started
        if args.wait_timeout is not None and elapsed >= args.wait_timeout:
            raise TimeoutError('timed out waiting for a successful CFAR run')
        print('waiting for sunday-batch CFAR run.summary.json success', flush=True)
        delay = every if args.wait_timeout is None else min(every, args.wait_timeout - elapsed)
        time.sleep(delay)
    print(f'CFAR ready: {scene}', flush=True)
    # Each method gets ordinary filenames in its own root, with shared inputs
    # linked by the post-step hook. The CFAR runner is never modified or waited on.
    for method in ('hybrid', 'xview3'):
        tagged = run.prepare_detector_run(scene, data, method)
        command = [str(root / 'scripts/a5000.sh'), scene, '--method', method,
                   '--ensemble', 'full', '--data', str(tagged), '--config', str(config)]
        subprocess.run(command, check=True, env=dict(os.environ, PYTHON=sys.executable))
        if run.detector_post_steps(scene, data, method, config):
            raise RuntimeError(f'{method} post-step failed; inspect {tagged / "runs" / scene / "run.summary.json"}')
        print(json.dumps(dict(scene_id=scene, detector=method, status='ok', data_root=str(tagged))), flush=True)


try:
    main()
except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as error:
    sys.exit(f'sunday: {error}')
PY
