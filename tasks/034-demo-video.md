# 034-demo-video

**Title.** One command records the 5-step demo as a backup video
**Size.** S
**Status.** merged a3562c9f
**Area.** scripts/record_demo.mjs, scripts/record_demo.sh, docs/demo.md (recording section)
**Secrets.** none

## Goal

Fixed point Sun 29 Nov 12:00: a backup demo video must exist in case the live app fails on stage. Make it a single repeatable command so we can re-record on the final golden scene Sunday morning.

## Approach

1. Add shell entry point and importable Node argument/server lifecycle helpers; tiny fake HTTP server proves free-port selection, readiness, failures and exact-child cleanup. Run `make check`.
2. Add Playwright five-stage recording, render-error checks, optional timed captions and H.264 conversion; fake browser and tiny encoding fixtures prove navigation and failure propagation without a browser in checks. Run `make check`.
3. Document prerequisites and exact backup command; attempt one real golden-scene recording and inspect its metadata if the browser works. Run final `make check`.
Keep recordings under ignored `dist/`; use the existing Playwright installation and shared cached data without preparing or changing it.

## Receipts

1. `make check` — exit 0; 1138 passed (106.54 s). Fake HTTP server proves argument parsing, free ports, readiness/timeout/startup failures, interruption, exact-child cleanup and unrelated-server survival.
2. `make check` — exit 0; 1139 passed (106.55 s); log `/tmp/maris-034-increment2-check.log`. Five-stage fake browser exercises navigation, missing-stage/error rejection and cancellation; actual 0.4 s fixture conversion verifies H.264, 1920×1080, yuv420p, duration, captions with punctuation and overwrite refusal. The initial targeted test caught an inaccurate ffmpeg progress timestamp; fixed duration reporting using final frame count before this green check.
3. `make check` — exit 0; 1139 passed (127.22 s); log `/home/jorobg/Coding/Maris/.hk/scratch/034-demo-video/make-check-final.log`. Initial golden-scene recording — exit 0; default `dist/video/maris-demo-<scene>.mp4`, 43.12 s, 822090 bytes; ffprobe confirms H.264, 1920×1080, yuv420p, 25 fps. Contact sheet revealed tall AIS/risk pages extending below the viewport; added a halfway scroll (and fixture assertions) for a reviewed second take.
   Reviewed take — exit 0; `dist/video/maris-demo-reviewed-S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4.mp4`, 43.76 s, 1017432 bytes. ffprobe confirms H.264, 1920×1080, yuv420p, 25 fps, one silent video stream. Inspected frames from all five stages and scrolled map views; contact sheets under `/home/jorobg/Coding/Maris/.hk/scratch/034-demo-video/`. Both takes are ignored by git.

## Deviations

Added `tests/test_record_demo.py` and `tests/fixtures/record_demo/` outside the named script/document files to deliver the required smoke tests.

## Questions

None.

## Next

No implementation work remains. Use the reviewed MP4 above for the pitch backup.
To re-record Sunday from this worktree into a fresh filename:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/record_demo.sh S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --seconds-per-step 8 --captions --out dist/video/maris-demo-sunday.mp4
```

## Acceptance

- `scripts/record_demo.sh SCENE_ID [--out dist/video/maris-demo-<scene>.mp4] [--seconds-per-step 8]` starts the app headless in demo mode on a free port (streamlit run app.py -- --demo --scene SCENE_ID, MARIS_DATA=data), waits until it answers, records a 1920×1080 browser session with Playwright (use the existing install at /home/jorobg/Coding/nophyx/web/node_modules/playwright; do not npm-install into this repo), clicks Next through steps 1–5 with a configurable pause, then stops the app by its exact PID (never pkill by pattern), and converts the recording to H.264 MP4 with ffmpeg (Playwright's bundled ffmpeg or system ffmpeg). dist/ is git-ignored.
- Captions: optional `--captions` burns the step caption at the bottom (ffmpeg drawtext) for a silent video.
- Prints the output path, duration and file size; exits non-zero if any step fails to render (detect the app's error box text "Cannot read cached demo").
- docs/demo.md gets a "Backup video" section with the exact command.
- Test: a smoke test that runs the script's argument parsing and the port/PID handling with a fake server (no browser in make check). make check green.
- Then record it once on S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 if your sandbox can run a browser; otherwise give the exact command.
