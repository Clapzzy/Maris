# 025-batch-runner

**Title.** One command from scene id (or "newest scene over the sea") to app-ready outputs
**Size.** M
**Status.** merged 120ef98a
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

## Approach

1. Increment 1: add subprocess orchestration, provenance-checked resume, downstream force backups and atomic run summaries in `maris/run.py`.
2. Use a tiny fake CLI fixture to prove order, MARIS_DATA, skip, preserved outputs and first-failure stopping; run `make check`.
3. Increment 2: add configured hard memory wrappers, bounded log capture and per-step RSS/error reporting; test wrapper availability and a capped fixture failure; run `make check`.
4. Increment 3: use the scenes API for fresh selection, footprint/box area coverage and AIS archive coverage/counts; add dry-run and watch.
5. Test hand-calculated footprint fractions, AIS window boundaries, catalogue preservation, dry-run and watch using offline fixtures; run `make check`.
6. Update Status, Receipts, Deviations, Questions and the exact command-center Next command; stop after increment 3 is green.

## Receipts

- Increment 1 `make check` — exit 0; 665 tests passed in 33.39 s. Fake subprocess fixtures verify command order/flags, MARIS_DATA, counts, resume, downstream force backups (including directories and dangling symlinks), scene mismatch rejection and first-failure reporting.
- Increment 2 `make check` — exit 0; 675 tests passed in 33.28 s. Verified systemd scope selection, unavailable/timed-out user-bus fallback, hard/soft RLIMIT_AS values, refusal without a cap, and a real denied 256 MiB allocation under a 64 MiB cap with MemoryError/RSS recorded.
- Increment 3 `make check` — exit 0; 694 tests passed in 35.96 s. Verified equal-area footprint selection, holes/multipolygons, inclusive AIS/footprint boundaries and distinct ship counts, newest/dry-run/watch, shared watch request budget, catalogue preservation, configured method, app_data force alias, stale GRD-lock preservation and missing completion-marker failure.
- Actual module-entry smoke: `MARIS_DATA=/home/jorobg/Coding/Maris/.hk/scratch/025-batch-runner/offline-dry-run .venv/bin/python -B -m maris.run --scene S1D_IW_GRDH_1SDV_20261129T041200_20261129T041225_005626_00ACA7_0FF7 --dry-run` — exit 0; printed all seven existing CLI commands and the 9G cap without creating outputs or making requests.
- `git diff --check` — exit 0. All fixtures total 95,552 bytes including directory overhead, below 1 MB. Existing rasterio/NumPy/Pillow deprecation warnings remain; no tests were skipped or weakened.
- No live catalogue/S3 requests, shared-data writes, credential reads, jobs, servers, commits or pushes were performed. Real-scene replay remains command-center work.

## Deviations

- Added `tests/fixtures/run/` as required by the fixture-testing instructions, plus this task-file bookkeeping outside the three implementation files. No existing step modules or dependencies changed.
- App export is named `app` in run summaries because its actual completion marker is `app.summary.json`; `--force app_data` is also accepted. AIS lookup's actual output `ais_at_scene.parquet` is preserved on force.
- Selection uses EPSG:6933 equal-area intersection / configured box area. It selects runnable dual-polarisation products and requires the acquisition interval inside archive min/max; this does not establish gap-free AIS reception and is stated in the choice and summary.
- Fresh catalogue results stay in memory for dry-run/watch polling. A live selection stages the pair, moves the old `scenes.json`/`scenes.summary.json` aside and publishes the refresh for the existing fixed-path AIS CLI. Watch shares the scenes API's configured request budget across polls.
- `prlimit` fallback caps hard address space; a separate swap cap applies only with systemd. Per-step RSS uses GNU time when installed, otherwise producer RSS where provided; unavailable values remain null.

## Questions

- None blocking. Recommendation: command center integrates the parallel preprocess AOI fix, then starts the live job below with its existing AIS archive and exported S3 credentials. Fixture validation does not claim a real-scene replay.

## Next

No implementation increments remain. From the checkout containing this implementation, with the live S3 credentials already exported, command center can start Sunday's watch as a managed job (not started in this session):

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/hk job start sunday-batch --mem 9G --env MARIS_DATA,CDSE_S3_ACCESS_KEY,CDSE_S3_SECRET_KEY -- python -m maris.run --watch --since 2026-11-29T00:00Z --every 600
```

For an immediate read-only choice preview, use `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.run --newest --since 2026-11-29T00:00Z --dry-run` after that window starts. This refreshes from CDSE within the configured scenes request budget but preserves the saved catalogue. Inspect the selected run's `run.summary.json` and per-step logs after completion. To rerun a failed step with partial outputs, use `python -m maris.run --scene "$SCENE_ID" --force STEP` with the same MARIS_DATA; downstream files and logs are moved to `.prev.<timestamp>` first.
