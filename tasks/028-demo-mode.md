# 028-demo-mode

**Title.** Demo mode: the app tells the pitch story in five clicks, offline, on cached results
**Size.** M
**Status.** merged 9f1da8b3
**Area.** app.py, maris/app_data.py, tests/test_app*.py, docs/demo.md
**Secrets.** none

## Goal

Build-plan task 020. The pitch (Sun 29 Nov 15:05, ~3 minutes) shows one complete evidence chain on the golden scene: radar scene → detections → AIS comparison → infrastructure proximity → drafted review alert. Judges score relevance, innovation/user value and team quality equally. The app must run on the demo laptop with no network.

## Acceptance

- `streamlit run app.py -- --demo [--scene SCENE_ID]` opens a guided mode with five steps (Next/Back buttons and keyboard-free): 1 the scene footprint on the Black Sea with time and source ("Sentinel-1C, 28 Nov 06:21 Sofia, Copernicus"), 2 radar quicklook with all detections, 3 AIS overlay: matched vs dark (counts from summaries), 4 cables/pipelines with ships coloured by risk, 5 the top alert card (from `alerts/alerts.json` and its chip; if absent, the top risk ship's reasons). Each step has one caption sentence written for a judge, editable in `config.yaml` (`demo.captions`).
- Every number on screen comes from a summary file and shows its source file on hover; placeholder layers stay labelled "placeholder".
- Without `--demo` the app behaves exactly as today.
- Offline: no tile servers or CDN at runtime (a plain basemap from the committed land layer is fine); a test asserts no network call during a headless render.
- `docs/demo.md`: the exact commands to prepare (`python -m maris.app_data --prepare --scene …`) and run the demo, and a 3-minute click script.
- Tests on fixture runs: step data for each of the five steps, missing-alerts fallback, captions from config, offline guard. `make check` green.

## Decided by the command center

- The golden scene is not final (Sunday morning's pass may replace it); never hard-code a scene id.
- Keep the app thin; logic in app_data.py.

## Approach

1. Fixer increment 1: reproduce the A1F4 fractional-time failure with tiny real-shape summary fixtures; reuse task 021's acquisition interval helper for all shared provenance checks. Cover UTC offsets, bounds, GeoJSON, AIS, cached manifests, alerts and both app modes; run `make check`.
2. Fixer increment 2: prove the pitch toolbar configuration is missing, set `client.toolbarMode = 'viewer'`, and document it; run `make check`.
3. Read-only verification on the real cached A1F4 run, record findings/receipts and exact screenshot handoff command. No server, data writes or third increment unless another blocker needs fixing.
No review/inspect task files exist at fixer start; the user's 28 Nov 12:27 inspection is the finding of record.

## Receipts

- Fixer increment 2: `make check` — exit 0; 989 passed (67.68 s). Log: `/home/jorobg/Coding/Maris/.hk/scratch/028-demo-mode/fixer-2-check.log`.
- Fixer final `git diff --check` — exit 0; total fixtures 131,262 bytes (below 1 MB). Two increments used; no shared data writes, servers, commits or pushes.
- Fixer increment 2 red: `python -B -m pytest -q tests/test_app_demo.py -k pitch_toolbar` — exit 1 (`auto` instead of `viewer`); after configuration fix — exit 0, 1 passed. Logs: scratch `fixer-2-before.log`, `fixer-2-targeted.log`.
- Fixer increment 1: `make check` — exit 0; 988 passed (74.22 s). Log: `/home/jorobg/Coding/Maris/.hk/scratch/028-demo-mode/fixer-1-check.log`.
- Fixer increment 1 red: fractional-time/real-shape regression selection — exit 1; 6 failed, 4 passed. All-artifact regression — exit 1 at the raster provenance check. Logs: scratch `fixer-1-before.log`, `fixer-1-artifacts-before.log`.
- Fixer increment 1 targeted after fix: `python -B -m pytest -q tests/test_app_data.py tests/test_app_demo.py` — exit 0; 37 passed (3.44 s). Log: scratch `fixer-1-targeted.log`.
- Real A1F4 cache: normal replay and all five guided steps rendered headlessly with network blocked, no app errors or warnings, and file sizes/mtimes unchanged. Empty alerts correctly select the risk-reasons fallback. No server started. Log: `/home/jorobg/Coding/Maris/.hk/scratch/028-demo-mode/fixer-real-cache.log`.
- Increment 1: `make check` — exit 0; 667 passed (41.51 s). Five fixture stages, summary sources, configurable captions, missing/empty-alert fallback, footprint labels and alert provenance covered.
- Increment 2 first `make check` — exit 2; a misplaced test block raised `NameError` (139 passed). Moved the block back into its fixture test without changing assertions.
- Increment 2 recheck: `make check` — exit 0; 671 passed. Guided navigation, scene flag/reset, map stages/colours, hover sources and normal replay covered; logs in scratch `increment-2-{check,recheck}.log`.
- Increment 3 targeted checks — exit 0: 13 demo tests, then 26 combined app tests after avoiding unnecessary chip loading during the guided replay.
- Increment 3 final `make check` — exit 0; 674 passed (39.38 s). Full five-stage headless render blocks DNS/socket connections, raster/land computation and preparation; active HTML/CSS assets stay local, telemetry is disabled, and cached files remain byte-for-byte unchanged. Basemap preparation/reuse/staleness and escaped alert text covered. Log: `/home/jorobg/Coding/Maris/.hk/scratch/028-demo-mode/increment-3-check.log`.
- `git diff --check` — exit 0 before the final check; total fixtures 93,659 bytes. No shared scene data modified, no server started, no commits made.

## Deviations

- FIXED — 28 Nov 12:27 blocker: GRD acquisition `2026-11-28T04:21:15.202805Z` was rejected against the whole-second product start. Shared `check_provenance` now calls task 021's `acquisition_in_interval`; all its callers use the same UTC interval rule. Audited `app.py`: no independent provenance comparison; both app modes delegate to `app_data`. Regression coverage includes all cached artifact paths, non-demo rendering, fractional UTC/offset times, inclusive stop and invalid/outside-interval rejection.
- FIXED — pitch toolbar finding: `.streamlit/config.toml` now sets `client.toolbarMode = "viewer"`; regression reads Streamlit's effective configuration, and `docs/demo.md` explains launch from the checkout. Mechanical edit outside the listed area, explicitly requested by the inspection.
- Fixture addition `tests/fixtures/app/fractional_summaries.json` contains selected real cached summary fields and microsecond timestamps; tests use synthetic ships, without editing shared data.
- Mechanical `config.yaml` additions: required `demo.captions` and display-only `demo.land_simplify_degrees`.
- Added `.streamlit/config.toml` to disable usage telemetry for offline launch; the regular replay UI remains unchanged.
- Tiny fixture JSON and its explanation under `tests/fixtures/app/`, required by the fixture-test workflow.

## Questions

None.

## Next

Command center: from `/home/jorobg/Coding/Maris-wt/028-demo-mode` with the shared venv active, launch the inspected cached scene and screenshot all five steps (four Next clicks). No preparation is needed for this already-cached run:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data streamlit run app.py -- --demo --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4
```

The real cache passed both replay modes and all five steps headlessly without network access or file changes. Its alert list is empty, so step five correctly shows the top risk ship's reasons fallback. Visual screenshots and the Deploy toolbar confirmation remain with the command center; this fixer started no server. For a replacement golden scene, use the preparation/launch commands and three-minute script in `docs/demo.md`.
