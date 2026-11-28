# 028-demo-mode

**Title.** Demo mode: the app tells the pitch story in five clicks, offline, on cached results
**Size.** M
**Status.** ready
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
