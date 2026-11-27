# Working on Maris (12th CASSINI Hackathon, 27–29 Nov 2026)

Maris finds every ship in Sentinel-1 radar passes over the Black Sea, flags ships that are dark (no AIS) or whose AIS position disagrees with the radar, scores their risk to undersea cables and pipelines, and drafts alerts. Challenge #3. The plan of record is the team's Drive build plan; the parts you need are copied into your task file. This file is loaded into every Codex session automatically: do not open it again.

Code freeze is **Sunday 29 Nov 14:00**. A smaller thing that works on real data beats a bigger thing that almost works.

## Pipeline contract

1. One Python package, `maris/`, one module per step: `fetch_s1`, `preprocess`, `detect`, `match`, `risk`, `alerts`, `drift` (stretch), plus `ais_logger` and the Streamlit `app.py`. Settings (AOI, thresholds, risk points) live in `config.yaml`, never as literals in code; non-coders edit that file.
2. Each step is a CLI, `python -m maris.<step> --scene SCENE_ID`, that reads the previous step's file and writes its own under `$MARIS_DATA/runs/<SCENE_ID>/`: `<step>.geojson` or `<step>.parquet`, plus `<step>.summary.json` (counts, thresholds used, input file names, runtime) and, where it helps a human look, a `<step>.png` quicklook. The inspector reads the summary and the PNG; keep both small and honest.
3. The app reads precomputed files only. It never fetches or computes during the pitch.
4. Scene IDs are the official Sentinel-1 product names. Every output carries the product name and acquisition time it came from. Detections are never edited by hand; a manual label set is a separate file.
5. Numbers that go into the pitch (precision, recall, counts) are computed by code from a labelled test set that the model never trained on, and the summary names the test set file.

## How you work

6. You work in the worktree and area your prompt names. Mechanical edits outside it (an import, a config key, a requirements line) are allowed; list them under "Deviations".
7. Stop only when: what a judge or teammate would see differs from the task; data would be overwritten or mislabelled; or you would need a new external service, a paid call or a credential the prompt does not give. To stop, write the question and your recommended answer under "Questions" in the task file and end.
8. Start with an "Approach" of at most 15 lines in the task file (files, increments, the test that proves each acceptance line). Then build; do not wait.
9. One increment at a time. Each increment has a test on a tiny fixture under `tests/fixtures/` (a few hundred pixels, a few AIS rows) whose expected values come from the task, a hand calculation or an official source, never from the code under test. Run `make check` after every increment. Do not weaken or skip a test to pass.
10. At most the number of increments your prompt gives. When the last is green, update the task file and end.

## Data and secrets

11. Python packages: `pip install` into the shared `.venv` (already on your PATH) and pin each one in `requirements.txt`. Large data lives in `$MARIS_DATA` (git-ignored, shared by all worktrees): `raw/` (downloads, never modified), `runs/` (step outputs), `labels/`, `models/`, `ais/`. Never commit data, model weights, `.SAFE`, `.tif`, `.nc` or `.zip` files. Fixtures under `tests/fixtures/` stay under 1 MB in total.
12. Never read `.env` and never print a credential. If your prompt passes a credential as an environment variable, use it only through the library that needs it (`sentinelhub`, `copernicusmarine`, the GFW client, aisstream).
13. Network: PyPI (`pypi.org`, `files.pythonhosted.org`) for `pip install` into `.venv` is always allowed. Other hosts: only those your task names, with the request budget it gives. Sentinel Hub requests cost processing units: request only the bbox and bands the task needs, at 10 m, and cache every response under `$MARIS_DATA/raw/`.
14. Long work (downloads over a few minutes, YOLO training, whole-sea runs, the AIS logger) is never run inside your session. Write the command, test it on a fixture, and put the exact command under "Next" for the command center to start as a job (`scripts/hk job start` or `scripts/hk lab bg`).
15. Never commit, push, start servers or kill processes. The command center commits through `hk`.

## What you leave behind

16. The task file updated in place: `Status`, `Approach`, `Receipts` (each `make check` and its exit), `Deviations`, `Questions`, `Next`.
17. A final message of at most 15 lines: result in one sentence; increments done; receipts; deviations; questions with recommendations; the exact next command.
