# 023-job-scopes

**Title.** hk jobs run in their own memory-capped systemd scope
**Size.** S
**Status.** merged ed5a0914
**Area.** scripts/hk.py, scripts/hk.toml, tests/test_hk*.py
**Secrets.** none

## Goal

On 28 Nov 01:15 a pipeline job (detect on a full GRD, 11 GB RSS + 10.8 GB swap) triggered the kernel OOM killer. hk jobs were children of the tmux pane's systemd scope, and systemd stopped the whole scope, killing tmux, the Claude command center and every job. Jobs must never take the command center down again.

## Acceptance

- `hk job start NAME [--mem 9G] -- CMD` launches the supervisor via `systemd-run --user --scope --unit=hk-job-NAME-<ts> -p MemoryMax=<mem> -p MemorySwapMax=2G`, default mem from hk.toml (`job_mem = "9G"`). The AIS logger (`--restart`) keeps the same behaviour otherwise.
- If `systemd-run` is unavailable, fall back to the current launch and print one warning line.
- `hk job status/tail/stop` keep working; stop still kills only the recorded PID/group (never patterns).
- `hk status` job line shows the cap, and says `OOM` instead of `DEAD` when the scope's result was oom-kill (`systemctl --user show -p Result`).
- Tests use a fake systemd-run on PATH; `make check` green.

## Decided by the command center

- Do not restart or touch the running `ais` job.

## Approach

1. Add the configurable memory cap and `--mem`; launch through a named user scope and record its cap/unit. Test exact arguments using a fake systemd-run fixture; run `make check`.
2. Add the one-line unavailable-systemd fallback and cap/OOM status reporting. Test fallback, legacy state, and fake systemctl results; run `make check`.
3. Verify status/tail/stop and restart supervision against isolated fixtures, including exact process-group targeting; fix any regressions and run `make check`.
All tests use temporary job state and fake commands; leave the running AIS job untouched.

## Receipts

- Increment 1, first `make check`: exit 2 (260 passed, 1 failed). Found argparse's remainder swallowing `--mem` before NAME; extended job option parsing to handle this form.
- Increment 1, second `make check`: exit 0; 546 passed (980 existing dependency deprecation warnings).
- Increment 2, `make check`: exit 0; 556 passed (980 dependency deprecation warnings). Fake systemctl covers OOM, normal completion, failed/unavailable queries, legacy uncapped state, and overall hk status; missing systemd-run uses the original detached launch with exactly one warning.
- Increment 3, `make check`: exit 0; 568 passed (980 dependency deprecation warnings), 20.85s. Regression fixtures cover exact recorded-group stop, dead-job stop, tail, protection of an existing running job, restart after zero/nonzero exits, terminal exit 127, and supervisor SIGTERM handling. All workloads/signals are mocked; no running job was touched.
- `git diff --check`: exit 0 before the final check. New fixture files total 1,756 bytes. No live systemd launch or memory exhaustion experiment was performed; scope arguments and Result queries were verified through fake executables on PATH.

## Deviations

Added `tests/fixtures/hk/{README.md,systemd-run,systemctl,supervisor-cases.json}` outside the named code area to satisfy the required tiny-fixture workflow. No other out-of-area implementation changes.

## Questions

None.

## Next

Command center: `/home/jorobg/Coding/Maris/scripts/hk check 023-job-scopes` to checkpoint and capture the review/merge receipt. No implementer increments remain. Leave the existing `ais` job untouched.
