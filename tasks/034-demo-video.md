# 034-demo-video

**Title.** One command records the 5-step demo as a backup video
**Size.** S
**Status.** ready
**Area.** scripts/record_demo.mjs, scripts/record_demo.sh, docs/demo.md (recording section)
**Secrets.** none

## Goal

Fixed point Sun 29 Nov 12:00: a backup demo video must exist in case the live app fails on stage. Make it a single repeatable command so we can re-record on the final golden scene Sunday morning.

## Acceptance

- `scripts/record_demo.sh SCENE_ID [--out dist/video/maris-demo-<scene>.mp4] [--seconds-per-step 8]` starts the app headless in demo mode on a free port (streamlit run app.py -- --demo --scene SCENE_ID, MARIS_DATA=data), waits until it answers, records a 1920×1080 browser session with Playwright (use the existing install at /home/jorobg/Coding/nophyx/web/node_modules/playwright; do not npm-install into this repo), clicks Next through steps 1–5 with a configurable pause, then stops the app by its exact PID (never pkill by pattern), and converts the recording to H.264 MP4 with ffmpeg (Playwright's bundled ffmpeg or system ffmpeg). dist/ is git-ignored.
- Captions: optional `--captions` burns the step caption at the bottom (ffmpeg drawtext) for a silent video.
- Prints the output path, duration and file size; exits non-zero if any step fails to render (detect the app's error box text "Cannot read cached demo").
- docs/demo.md gets a "Backup video" section with the exact command.
- Test: a smoke test that runs the script's argument parsing and the port/PID handling with a fake server (no browser in make check). make check green.
- Then record it once on S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 if your sandbox can run a browser; otherwise give the exact command.
