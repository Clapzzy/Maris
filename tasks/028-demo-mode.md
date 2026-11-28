# 028-demo-mode

**Title.** Demo mode: the app tells the pitch story in five clicks, offline, on cached results
**Size.** M
**Status.** merged 64174e47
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

1. Add five cached demo step models in `maris/app_data.py`, configurable captions, summary-backed metrics and alert/fallback selection; prove each step with tiny fixture runs.
2. Add the opt-in guided Streamlit mode, scene selection and mouse-only Next/Back navigation; prove all steps and unchanged replay with headless renders.
3. Strengthen offline/provenance checks and document preparation, launch and the three-minute script; prove no network, computation or writes during the complete demo.
Run `make check` after each increment; stop after the third green check.

## Receipts

- Increment 1: `make check` — exit 0; 667 passed (41.51 s). Five fixture stages, summary sources, configurable captions, missing/empty-alert fallback, footprint labels and alert provenance covered.
- Increment 2 first `make check` — exit 2; a misplaced test block raised `NameError` (139 passed). Moved the block back into its fixture test without changing assertions.
- Increment 2 recheck: `make check` — exit 0; 671 passed. Guided navigation, scene flag/reset, map stages/colours, hover sources and normal replay covered; logs in scratch `increment-2-{check,recheck}.log`.
- Increment 3 targeted checks — exit 0: 13 demo tests, then 26 combined app tests after avoiding unnecessary chip loading during the guided replay.
- Increment 3 final `make check` — exit 0; 674 passed (39.38 s). Full five-stage headless render blocks DNS/socket connections, raster/land computation and preparation; active HTML/CSS assets stay local, telemetry is disabled, and cached files remain byte-for-byte unchanged. Basemap preparation/reuse/staleness and escaped alert text covered. Log: `/home/jorobg/Coding/Maris/.hk/scratch/028-demo-mode/increment-3-check.log`.
- `git diff --check` — exit 0 before the final check; total fixtures 93,659 bytes. No shared scene data modified, no server started, no commits made.

## Deviations

- Mechanical `config.yaml` additions: required `demo.captions` and display-only `demo.land_simplify_degrees`.
- Added `.streamlit/config.toml` to disable usage telemetry for offline launch; the regular replay UI remains unchanged.
- Tiny fixture JSON and its explanation under `tests/fixtures/app/`, required by the fixture-test workflow.

## Questions

None.

## Next

Command center: select/export the approved `SCENE_ID` (no golden scene hard-coded), then prepare the cached demo with:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.app_data --prepare --scene "${SCENE_ID:?Set SCENE_ID to the approved cached product name}"
```

Launch/rehearsal commands and the three-minute click script are in `docs/demo.md`. Rehearse on the selected real scene with networking disconnected; this session used synthetic fixture runs only. Implementation stops after the third green increment as requested.
