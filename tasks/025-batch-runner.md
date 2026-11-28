# 025-batch-runner

**Title.** One command from scene id (or "newest scene over the sea") to app-ready outputs
**Size.** M
**Status.** ready
**Area.** maris/run.py, tests/test_run.py, config.yaml (run keys)
**Secrets.** CDSE_S3_ACCESS_KEY, CDSE_S3_SECRET_KEY (for live use only; tests need none)

## Goal

The demo's golden scene is predicted for Sun 29 Nov ~04:12 UTC (S1D, Varna–Balchik) and will appear on CDSE around 07:00–08:00 UTC, with the code freeze at 12:00 UTC. The whole chain must then be one command that a tired human or the command center can start and trust. This is build-plan task 018 (batch runner).

## Acceptance

- `python -m maris.run --scene SCENE_ID` runs, in order: `grd` (download + calibrate, `--delete-raw`), `preprocess`, `detect --method cfar` (or `--method` from the CLI), `ais_lookup`, `match`, `risk`, and the app data export (`maris.app_data`, if it has a CLI step; read 012's task file). Each step runs as a subprocess of the existing module CLI (do not re-implement steps), with `MARIS_DATA` passed through.
- Resumable: a step whose `<step>.summary.json` exists and matches the scene is skipped (print `skip <step>`); `--force STEP` reruns that step and everything after it, moving the old outputs aside to `<name>.prev.<ts>` first (the modules refuse to overwrite; never delete outputs).
- Memory: every step runs under a hard cap (default 9G from config; `systemd-run --user --scope -p MemoryMax=… -p MemorySwapMax=2G` when available, else `prlimit --as`). The machine OOM-crashed on 28 Nov 01:15; a step that hits the cap fails that step with a clear message, not the machine.
- `run.summary.json` in the run dir: per step status (ok/skipped/failed), seconds, peak RSS where available, the step's key counts (detections, matched, dark, high risk) and the first error line on failure. Exit non-zero on the first failure.
- `python -m maris.run --newest [--since 2026-11-29T00:00Z] [--min-sea 0.2]`: refreshes the scene list for the window (use maris.scenes into a temp path or its API, never overwrite data/scenes.json without moving it aside), picks the newest scene whose footprint covers at least `min_sea` of the western Black Sea box (lon 28.0–31.5, lat 41.5–45.3, in config) and whose acquisition time is inside the AIS log's coverage, prints why it chose it (coverage %, AIS ships within ±15 min inside the footprint), then runs it. `--dry-run` prints the choice and the steps without running.
- `--watch --since … --every 600`: repeats `--newest --dry-run` until a qualifying scene appears, then runs it once and exits. For Sunday morning.
- Tests with fake step commands (no network, no rasters): order, skip on existing summary, `--force` moves outputs aside, failure stops the chain and is recorded, cap wrapper chosen correctly, scene selection by coverage and AIS window on fixture footprints. `make check` green.

## Decided by the command center

- Do not modify the step modules; if a step CLI lacks something the runner needs, record it under Questions.
- Preprocess currently refuses scenes extending past the AOI; a parallel `fix 005` session is changing that. Do not touch maris/preprocess.py.
