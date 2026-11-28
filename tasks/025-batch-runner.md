# 025-batch-runner

**Title.** One command from scene id (or "newest scene over the sea") to app-ready outputs
**Size.** M
**Status.** merged 3cc5b18b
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

1. Fix increment 1: test future/equal `--since` windows with the existing offline scene/AIS fixtures and a fake clock; prove no catalogue requests or outputs before the window opens.
2. Make `--newest` report "window not open yet" and exit 0; make watch print its next check time and wait, then select/run once after opening; run `make check`.
3. Fix increment 2: add alerts after risk/before app, with configured MEDIUM minimum and root `alerts.summary.json` completion marker.
4. Extend fake-step tests for command flags/order, root-marker resume, downstream force backups including the alerts directory, and alert failure stopping app; run `make check`.
5. Record both findings, red/green receipts and the exact safe preview command; do not touch the running sunday-batch job. Two of the three permitted increments planned.

## Receipts

- Fix increment 2 green: `make check` — exit 0; 989 passed in 73.67 s. Fake steps verify alerts order, root-summary skip, force from alerts/risk preserving the directory and both summaries, app downstream rerun, alerts failure/missing-marker stopping app, configured minimum and invalid-setting rejection. Existing dependency deprecation warnings remain; no tests skipped or weakened.
- Final `git diff --check` — exit 0. Both fix increments complete; no third increment needed. No live requests, credential reads, shared output writes, job restarts, commits or pushes in this fix session.

- Fix increment 2 red: `python -B -m pytest -q tests/test_run.py -k 'commands or alerts' --tb=short` — exit 1; all eight alerts-focused cases fail before the implementation change.
- Fix CLI smoke: `MARIS_DATA=/home/jorobg/Coding/Maris/.hk/scratch/025-batch-runner/offline-fix-preview python -B -m maris.run --scene S1D_IW_GRDH_1SDV_20261129T041200_20261129T041225_005626_00ACA7_0FF7 --dry-run` — exit 0; prints eight commands, including alerts with `--min-level MEDIUM` between risk and app. No output files or requests.

- Fix increment 1 red: `python -B -m pytest -q tests/test_run.py -k 'window_not_open or future_window'` — exit 1; all five new cases fail on the original runner.
- Fix increment 1 green: `make check` — exit 0; 982 passed in 67.32 s. Future/equal windows make no catalogue calls or outputs; newest exits 0, watch prints next UTC checks and runs exactly once after opening.

- Increment 1 `make check` — exit 0; 665 tests passed in 33.39 s. Fake subprocess fixtures verify command order/flags, MARIS_DATA, counts, resume, downstream force backups (including directories and dangling symlinks), scene mismatch rejection and first-failure reporting.
- Increment 2 `make check` — exit 0; 675 tests passed in 33.28 s. Verified systemd scope selection, unavailable/timed-out user-bus fallback, hard/soft RLIMIT_AS values, refusal without a cap, and a real denied 256 MiB allocation under a 64 MiB cap with MemoryError/RSS recorded.
- Increment 3 `make check` — exit 0; 694 tests passed in 35.96 s. Verified equal-area footprint selection, holes/multipolygons, inclusive AIS/footprint boundaries and distinct ship counts, newest/dry-run/watch, shared watch request budget, catalogue preservation, configured method, app_data force alias, stale GRD-lock preservation and missing completion-marker failure.
- Actual module-entry smoke: `MARIS_DATA=/home/jorobg/Coding/Maris/.hk/scratch/025-batch-runner/offline-dry-run .venv/bin/python -B -m maris.run --scene S1D_IW_GRDH_1SDV_20261129T041200_20261129T041225_005626_00ACA7_0FF7 --dry-run` — exit 0; printed all seven existing CLI commands and the 9G cap without creating outputs or making requests.
- `git diff --check` — exit 0. All fixtures total 95,552 bytes including directory overhead, below 1 MB. Existing rasterio/NumPy/Pillow deprecation warnings remain; no tests were skipped or weakened.
- No live catalogue/S3 requests, shared-data writes, credential reads, jobs, servers, commits or pushes were performed. Real-scene replay remains command-center work.

## Deviations

- Live-use finding 1 — **fixed**: future/equal `--since` no longer reaches catalogue collection. Watch waits on the configured interval and prints the next check timestamp until `since < now`; newest prints "window not open yet" and exits 0 (also with `--dry-run`).
- Live-use finding 2 — **fixed**: alerts now runs after risk/before app with `--min-level MEDIUM`, from the new editable `run.alerts_min_level` setting. Resume uses the producer's root `alerts.summary.json`; force preserves the full `alerts/` directory and root marker and reruns downstream app. Failure or missing marker stops app.
- Fix scope: no review/inspect files exist in this checkout; the two supplied live-use findings are the full fix list. Only the three authorized implementation files and this task file changed. Existing tiny fake-step/scene/AIS fixtures are reused; no producer module, dependency, live output or running job changed.

- Added `tests/fixtures/run/` as required by the fixture-testing instructions, plus this task-file bookkeeping outside the three implementation files. No existing step modules or dependencies changed.
- App export is named `app` in run summaries because its actual completion marker is `app.summary.json`; `--force app_data` is also accepted. AIS lookup's actual output `ais_at_scene.parquet` is preserved on force.
- Selection uses EPSG:6933 equal-area intersection / configured box area. It selects runnable dual-polarisation products and requires the acquisition interval inside archive min/max; this does not establish gap-free AIS reception and is stated in the choice and summary.
- Fresh catalogue results stay in memory for dry-run/watch polling. A live selection stages the pair, moves the old `scenes.json`/`scenes.summary.json` aside and publishes the refresh for the existing fixed-path AIS CLI. Watch shares the scenes API's configured request budget across polls.
- `prlimit` fallback caps hard address space; a separate swap cap applies only with systemd. Per-step RSS uses GNU time when installed, otherwise producer RSS where provided; unavailable values remain null.

## Questions

- None. Both supplied findings are addressed. Recommendation: command center integrates the fix through its normal workflow; leave the existing sunday-batch process running. No job was restarted or otherwise managed here.

## Next

No further implementation increments are planned. After integration, with `SCENE_ID` set to the actual selected official product name, preview the eight-step plan without running steps or fetching data:

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.run --scene "$SCENE_ID" --dry-run
```

Do not restart the running sunday-batch job. Inspect its existing run summary/logs through the command center as usual. The changes are validated with offline fixtures; no live scene replay was performed.
