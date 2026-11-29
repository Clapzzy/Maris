# 054-record-map-page

**Title.** Backup demo video of the new map page (web/), not Streamlit
**Size.** S
**Status.** merged 5aeae16a
**Area.** scripts/record_demo.mjs, scripts/record_demo.sh, tests for them only
**Secrets.** none

## Goal

The Sunday 12:00 backup video must show the new map page (web/, merged as 053), not the Streamlit app. Today `scripts/record_demo.sh` launches `streamlit run app.py`. Add a web mode (make it the default; keep Streamlit reachable via `--app streamlit`).

## Acceptance

- `scripts/record_demo.sh <scene> --captions --out dist/video/X.mp4` starts `python scripts/serve_web.py --port <free port>` (MARIS_DATA from the environment), records with Playwright video at 1600×900, walks steps 1→5 with the real Next button, then on step 4/5 clicks the top 2 vessel cards so the detail changes. About 60–90 s total, short holds on each step. It stops the server by its own PID on exit, including on error.
- Captions (if the old recorder had them) are one plain sentence per step drawn from the page's own step title. No invented numbers.
- Output is an mp4 (ffmpeg already used by the old path). Print the output path, duration and size.
- Real-data proof: record A1F4 and S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77 (ships.json exists for both) to the task scratch dir and report durations. `make check` green.
- Do not change web/, app.py or the pipeline.

## Approach

1. Add default web / explicit Streamlit selection and mode-specific server readiness; tiny lifecycle fixtures prove launch arguments, environment and cleanup. Run `make check`.
2. Record web at 1600×900 with real Next clicks, top-two selection and page-title captions; exercise the actual page on tiny cached fixtures and verify H.264 metadata. Run `make check`.
3. Test the public shell command on a tiny fixture; record A1F4 and 5C77 with captions into task scratch; probe durations, dimensions and sizes, inspect frames, and run `make check`.
Keep the Streamlit path available, block remote browser requests, and preserve existing outputs.

## Receipts

- Increment 1: `make check` exit 0 — 1545 passed, 5383 warnings, 153.60 s. Mode arguments, launch specs, environment propagation and exact-PID lifecycle fixtures passed.
- Increment 2: `make check` exit 0 — 1546 passed, 5383 warnings, 172.99 s. Actual map/browser fixture proved four Next clicks, top-two ranked selections on steps 4/5, changing detail headings, page-title captions and 1600×900 video. Log: `/home/jorobg/Coding/Maris/.hk/scratch/054-record-map-page/increment-2-check.log`.
- Increment 3 targeted check: `python -B -m pytest -q -x tests/test_record_demo.py` exit 0 — 4 passed, 6.30 s. Public shell command defaults to web, accepts output paths with spaces, publishes captioned H.264, reports matching duration/size and removes temporary files.
- Real-data commands (both exit 0; no shared data modified):
  ```bash
  MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/record_demo.sh S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --captions --out /home/jorobg/Coding/Maris/.hk/scratch/054-record-map-page/A1F4-map.mp4
  MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/record_demo.sh S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77 --captions --out /home/jorobg/Coding/Maris/.hk/scratch/054-record-map-page/5C77-map.mp4
  ```
- `ffprobe` proof: both H.264, 1600×900, 71.32 s (within the required 60–90 s). A1F4: 1,859,472 bytes; 5C77: 1,964,389 bytes. Metadata: `/home/jorobg/Coding/Maris/.hk/scratch/054-record-map-page/proof.json`; matching `A1F4-recording.log` / `5C77-recording.log` show all five steps and both ranked selections on steps 4 and 5.
- Visually inspected extracted step-4 and step-5 frames: real map, title captions, selected vessel 1/2 facts, ranks and distinct radar chips are visible. PNGs remain in task scratch beside the MP4s.
- Increment 3 final: `make check` exit 0 — 1547 passed, 5383 warnings, 157.72 s. Log: `/home/jorobg/Coding/Maris/.hk/scratch/054-record-map-page/increment-3-check.log`. `git diff --check` also exited 0 before this run.

## Deviations

None. Code changes are confined to `scripts/record_demo.mjs` and recorder tests/fixtures; the shell wrapper already forwards all arguments correctly. No web, app, pipeline, dependency or shared-data changes.

## Questions

None; no decisions or credentials needed.

## Next

No implementation work remains. Command center can copy the completed 5C77 proof to its backup-video location without overwriting an existing file (from this worktree):

```bash
mkdir -p dist/video && cp -n /home/jorobg/Coding/Maris/.hk/scratch/054-record-map-page/5C77-map.mp4 dist/video/map-backup-5C77.mp4
```
