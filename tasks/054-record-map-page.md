# 054-record-map-page

**Title.** Backup demo video of the new map page (web/), not Streamlit
**Size.** S
**Status.** open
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
