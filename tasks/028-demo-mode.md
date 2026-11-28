# 028-demo-mode

**Title.** Demo mode: the app tells the pitch story in five clicks, offline, on cached results
**Size.** M
**Status.** merged 70422358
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

1. Presentation increment 1: regression fixtures for transparent sea-mask VV grayscale and a shared detections/observable-AIS view with 5 km padding; add a separate demo radar cache, preserving existing data; `make check`.
2. Presentation increment 2: regress step-five risk-count provenance and rounding of lengths/distances; shorten metric labels and cap rows at three metrics; `make check`.
3. Presentation increment 3: regress chip size/nearest scaling, 200 m scale, position/time and neutral map colours; apply editorial demo styling, document preparation and verify real cached A1F4 headlessly; `make check`.
Finding of record: user’s 28 Nov 12:45 presentation inspection (newer than the 12:27 inspect file, whose two findings were already fixed). No review file exists.

## Receipts

- Presentation final `git diff --check` — exit 0; fixtures total 131,262 bytes (below 1 MB). Three increments used.

- Presentation increment 3 red — exit 1, 2 failed (chip evidence and blue/cyan palette); targeted after fix — exit 0, 49 passed. Logs: scratch `presentation-3-{red,targeted}.log`. Updated old colour assertions to the requested neutral/warm palette.
- Presentation increment 3 `make check` — exit 0; 1012 passed (68.61 s). Log: `/home/jorobg/Coding/Maris/.hk/scratch/028-demo-mode/presentation-3-check.log`.
- Real A1F4 preparation — exit 0, created only the additional `demo-radar.png` and `demo-radar.summary.json`; existing valid RGB/land caches reused. Log: scratch `presentation-real-prepare.log`.
- Real A1F4 five-step replay — exit 0 with network, raster reads and preparation blocked; all cached file sizes/mtimes unchanged during replay. Steps 4/5 both LOW 5 / MEDIUM 0 / HIGH 0 from `risk.summary.json`; four observable AIS positions; excluded 59 outside-radar AIS do not expand the map. Focus bounds: latitude 42.41375..42.54294, longitude 27.43620..27.63855. RGBA overlay verified grayscale with transparent excluded pixels. Top fallback ship-000005 has position/time and 200 m bar at 31.25% of the 320 px display. Only expected placeholder-route warnings remain. Log: scratch `presentation-real-replay.log`; repeat script: scratch `verify_presentation.py`.

- Presentation increment 2 red — exit 1, 7 failed (count provenance, rounding, metric labels); targeted after fix — exit 0, 47 passed. Logs: scratch `presentation-2-{red,targeted}.log`.
- Presentation increment 2 `make check` — exit 0; 1010 passed (65.60 s). Log: scratch `presentation-2-check.log`.

- Presentation increment 1 red: mask/zoom regressions — exit 1, 2 failed (unsupported demo cache and missing focus bounds). `presentation-1-red.log` in scratch.
- Presentation increment 1 `make check` — exit 0; 1003 passed (64.85 s). Scratch: `presentation-1-check.log`. Existing fractional-artifact fixture now regenerates its separate demo cache after changing prep provenance.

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

- FIXED — 12:45 (1), opaque rectangle: separate demo overlay uses the precomputed VV dB channel from `prep.tif` with alpha from `mask.tif` and raster validity. Cache signature includes both rasters and display range; RGB replay cache stays intact. Tiny fixture verifies grayscale, transparency, stale-mask rejection and no overwrite.
- FIXED — 12:45 (2), whole-scene zoom: steps 2–4 share detection plus observable-AIS bounds with configured 5 km padding. `not_observable` AIS is excluded using matching output; empty evidence falls back to radar extent/AOI. Hand-calculated fixture checks bounds and all three maps.
- FIXED — 12:45 (3), contradictory review counts: step 5 uses exactly the step-4 risk-summary counts, including empty-alert fallback. Regression covers populated and empty alert lists with conflicting alert totals.
- FIXED — 12:45 (4), numeric noise: UI rounds lengths to whole metres and distances to 0.1 km in cached reasons, drafts and popups; stored evidence/scores unchanged. Regression checks fractional lengths, metre distances and kilometre distances.
- FIXED — 12:45 (5), small chip/missing context: explicit 320×320 HTML dimensions plus nearest-neighbour CSS, native-metadata 200 m bar (or existing alert bar), ship ID, position source, coordinates and acquisition time. Fixture verifies the 64 px × 10 m scale calculation. Missing scale metadata is labelled honestly.
- FIXED — 12:45 (6), truncated labels: short category labels, at most three metrics per row and wrapping metric-label CSS; summary provenance retained. Real scene's nine categories remain visible over three rows.
- FIXED — 12:45 (7), presentation palette: demo-only serif headings, restrained spacing/rules and neutral map palette with warm risk accents; footprint/AIS/routes contain no former blue/cyan accents. Palette regression covers every map stage. Browser screenshot review remains with command center because this session must not start servers.
- Mechanical edit outside the named area: `config.yaml` gains only `demo.focus_padding_m` and `demo.palette`, keeping display settings editable. New shared-data artifacts are derived display caches only; no existing scene files overwritten, no detections/labels edited, no servers started, no commits/pushes.

- FIXED — 28 Nov 12:27 blocker: GRD acquisition `2026-11-28T04:21:15.202805Z` was rejected against the whole-second product start. Shared `check_provenance` now calls task 021's `acquisition_in_interval`; all its callers use the same UTC interval rule. Audited `app.py`: no independent provenance comparison; both app modes delegate to `app_data`. Regression coverage includes all cached artifact paths, non-demo rendering, fractional UTC/offset times, inclusive stop and invalid/outside-interval rejection.
- FIXED — pitch toolbar finding: `.streamlit/config.toml` now sets `client.toolbarMode = "viewer"`; regression reads Streamlit's effective configuration, and `docs/demo.md` explains launch from the checkout. Mechanical edit outside the listed area, explicitly requested by the inspection.
- Fixture addition `tests/fixtures/app/fractional_summaries.json` contains selected real cached summary fields and microsecond timestamps; tests use synthetic ships, without editing shared data.
- Mechanical `config.yaml` additions: required `demo.captions` and display-only `demo.land_simplify_degrees`.
- Added `.streamlit/config.toml` to disable usage telemetry for offline launch; the regular replay UI remains unchanged.
- Tiny fixture JSON and its explanation under `tests/fixtures/app/`, required by the fixture-test workflow.

## Questions

None.

## Next

Command center: refresh/relaunch the existing `demo-app` job from this checkout and capture all five steps (four Next clicks), including checking the 320 px chip and metric rows at the pitch laptop's viewport. This session did not start, stop or change any server. The real A1F4 demo overlay is already prepared; launch command:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data streamlit run app.py --server.port 8599 -- --demo --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4
```

For a replacement scene, prepare it before launch using the exact commands in `docs/demo.md`. Existing cached scenes also need preparation once to add the separate masked demo overlay. Rehearse offline; all seven findings are implemented and covered, with the final visual screenshot check assigned to command center.
