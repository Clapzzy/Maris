# 023-job-scopes

**Title.** hk jobs run in their own memory-capped systemd scope
**Size.** S
**Status.** ready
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
