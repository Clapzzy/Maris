# 050-scene-scan

**Title.** Overnight scene scan: find, run and keep results for more Black Sea passes, then free the raw data
**Size.** M
**Status.** merged 1f559751
**Area.** maris/scan.py (new), maris/app_data.py (scan-cleanup support only), scripts/a5000*.sh (only if needed), tests/test_scan*.py, docs/data-sources.md
**Secrets.** CDSE_S3_ACCESS_KEY, CDSE_S3_SECRET_KEY

## Goal

Both demo scenes score every ship LOW. We want real medium/high candidates for the demo, so tonight the command center runs our existing pipeline on more Sentinel-1 IW GRD passes. Disk is the limit (this PC: 30 GB free, must keep >= 20 GB for Sunday; A5000: 13 GB free), so each scene's raw download and large intermediates are deleted once its results are saved and checked. The founder approved deleting raw scene data for this scan (results are never deleted).

## Acceptance

- `python -m maris.scan plan --out dist/scan/plan.json` lists candidate scenes with no download: (a) every S1 IW GRDH pass over the AOI since 2026-11-27T00:00Z (our AIS log covers these, so "dark" can fire), (b) passes since 2026-10-01 whose footprint is within 2 km of an OSM pipeline in our context (TurkStream, Blue Stream, ...). Per scene: product id, time, size, sea fraction, pipeline km inside the footprint, whether our AIS log has reports in ±30 min. Sorted by expected value: (a) first, then (b) by pipeline km. Excludes A1F4, 0FF7 and anything already in data/runs.
- `python -m maris.scan run --plan dist/scan/plan.json [--limit N]` processes scenes one at a time with the existing steps (download → preprocess → CFAR → match → aisgaps where possible → risk → shiptype if cheap → app_data prepare). xView3/hybrid on the A5000: write the exact launcher command into each scene's summary as "pending_a5000" if this process cannot reach the GPU; do not ssh.
- Before each scene: refuse to start if free disk < 20 GB + the scene's size. After a scene's run.summary.json reports success: delete that scene's raw GRD zip/SAFE and intermediates over 200 MB (sigma0/prep rasters), keep every *.geojson, *.summary.json, quicklook PNGs, chips and app caches. Log every deletion (path, bytes) in dist/scan/scan.log.json. On a failed scene keep nothing large: delete raw, keep the error summary, continue with the next.
- `dist/scan/results.md`: one row per scene: id, time, detections, matched/dark/no-coverage, counts LOW/MEDIUM/HIGH, top candidate with reasons. This is the overnight report.
- Fixture tests for plan sorting, the disk guard and the keep/delete rule. `make check` green.

## From the build plan

Use the existing scene search (025 batch runner / sunday-batch "newest scene over the sea") and the CDSE S3 download path. Risk points and thresholds stay exactly as in config.yaml `risk:`.

## Decided by the command center

- Do not change risk scoring, matching or detection; only orchestrate them.
- Never delete A1F4, 0FF7, the xv3_* benchmark scenes, labels, the AIS log or anything under data/models or data/train.
- Do not start real downloads in the session: prove it on fixtures and with `plan` (catalogue queries are fine). Result must give the exact `hk job start` command for the command center.

## Approach

1. Add scan settings and a read-only catalogue planner in `maris/scan.py`; measure AOI sea fraction, OSM pipeline overlap/proximity and actual AIS reports. Fixture proves ranking, exclusions and metadata.
2. Orchestrate existing CLIs sequentially with the existing memory cap, disk preflight, durable scene summaries and a deferred A5000 launcher. Fixture proves order, disk boundary and failure continuation.
3. Add narrowly scoped raw/intermediate cleanup with an append-only deletion journal and overnight Markdown report; document sources and exact job command. Fixture proves preservation, deletion accounting and report values.
4. Run `make check` after each increment. Run catalogue-only `plan` after the final implementation; never download real scene data in this session.
5. Merge-only follow-up (one increment): merge local `main` at `4a2ae2b`, retain both implementations and task receipts/command-center answers, resolve conflicts, and run `make check`; no new implementation or data jobs.

## Receipts

- Command-center merge installer read-only preflight — exit 0; verified original index, unchanged tips, prepared working files and patch applicability. No original Git metadata changed.
- Merge-only increment 1/1: `make check` — exit 0, 1597 passed in 163.84 s; log `/home/jorobg/Coding/Maris/.hk/scratch/050-scene-scan/main-merge-check.log`. All 9 branch-only paths and all 53 main-only paths retain their respective Git blob IDs; only config, data-source docs and this task changed on both sides. Scratch index has no unresolved entries. Shared-path `git diff --cached --check` — exit 0; full check reports only existing main whitespace in `tests/test_web_browser.py` and vendored `web/vendor/leaflet/leaflet.css`, retained unchanged.
- Merge-only follow-up: direct `git merge --no-commit --no-ff main` — exit 128 because `/home/jorobg/Coding/Maris/.git/worktrees/050-scene-scan/ORIG_HEAD.lock` is on a read-only filesystem. Prepared the same merge with isolated writable Git metadata at `/home/jorobg/Coding/Maris/.hk/scratch/050-scene-scan/main-merge.git`; only `tasks/050-scene-scan.md` conflicted. Preserved completed implementation status, prior receipts and the command-center answer below; source/config/docs merged automatically.
- Increment 3 final `make check` — exit 0, 1514 passed in 180.64 s; log `/home/jorobg/Coding/Maris/.hk/scratch/050-scene-scan/increment-3-check.log`. This includes all 36 scan fixtures, the cleanup-failure/resume regression and all existing app/pipeline checks. No scoring, matching or detection code changed.
- Increment 3 targeted: `python -B -m pytest -q -x tests/test_scan.py tests/test_scan_run.py tests/test_scan_cleanup.py` — exit 0, 35 passed before the final cleanup-failure/resume regression was added to the full check. Fixtures cover exact disk/200 MB boundaries, successful/failed cleanup, deletion byte accounting, preserved evidence, symlinks/locks, verified ordinary/demo overlays, stale-cache rejection, report counts, resume and isolated deferred GPU reconstruction. App-only regression suite — exit 0, 78 passed.
- Final catalogue-only `MARIS_DATA=/home/jorobg/Coding/Maris/data python -B -m maris.scan plan --out dist/scan/plan.ready.json` — exit 0; 273 candidates (22 recent, 251 older pipeline), 9 requests; 12 temporal AIS windows and zero spatial AIS windows. Generated 2026-11-28T21:45:15Z. Original plans preserved; 27 cumulative requests including increment 1, within the 100-request setting. No raw downloads, SSH, paid calls or production-data mutations.
- `bash -n scripts/a5000_scan.sh`, deferred launcher `--help`, scan `run --help`, and `git diff --check` — exit 0. All committed fixture inputs together remain below 1 MB.
- Increment 2: `python -B -m pytest -q -x tests/test_scan.py tests/test_scan_run.py` — exit 0, 10 passed; child CLIs execute a tiny synthetic fixture under a real `prlimit` memory cap. Exact disk boundary, ordering, failure continuation, existing-run preservation and pending GPU handoff verified.
- Increment 2: `make check` — exit 0, 1488 passed in 172.63 s; log `/home/jorobg/Coding/Maris/.hk/scratch/050-scene-scan/increment-2-check.log`.
- Increment 1: `python -B -m pytest -q -x tests/test_scan.py` — exit 0, 5 passed. Synthetic geometry has hand-calculated pipeline lengths/distances and sea fraction; AIS tests include exact window endpoints and separate temporal presence from footprint coverage.
- First `make check` — exit 2, 1153 passed / 1 failed: the initial synthetic projection multiplied coordinate tuples instead of numbers. Corrected to numeric arrays; targeted fixtures pass. That suite had collected the earlier fixture before the correction.
- Second `make check` — exit 0, 1482 passed in 162.49 s; log `/home/jorobg/Coding/Maris/.hk/scratch/050-scene-scan/increment-1-check.log`.
- Final increment-1 `make check` — exit 0, 1483 passed in 175.07 s, including the additional temporal-versus-spatial AIS fixture; log `/home/jorobg/Coding/Maris/.hk/scratch/050-scene-scan/increment-1-final-check.log`. `git diff --check` — exit 0.
- Catalogue-only `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.scan plan --out dist/scan/plan.json` — exit 0; 273 candidates (22 recent, 251 older pipeline passes), 9 catalogue requests. Twelve have temporal AIS reports within ±30 min; none has received AIS ships inside its footprint in that window. No scene downloads or shared-data writes. Initial plan preserved as `dist/scan/plan.initial-spatial-ais.json`; current plan distinguishes temporal report presence from reports inside the footprint. Two plan invocations used 18 total requests, within the existing 100-request catalogue setting.
- Scratch reproduction with the existing 2×2-pixel `tests/test_app_demo.py` fixture — exit 0: both overlays load before deleting `prep.tif`; after deletion both raise `Radar overlay cache is stale; prepare a fresh run before the pitch`, while both cached PNGs still exist.

## Deviations

- Merge-only follow-up uses scratch Git metadata because the real shared Git directory is read-only in this session. Working files contain the resolved merge; command center must install its prepared index/merge metadata before committing. No commit, push, download, job or server was started.
- Mechanical addition of the `scan:` settings block to `config.yaml` (dates, AIS window, pipeline distance, disk reserve and intermediate threshold). Existing `risk:`, detection and matching settings are unchanged.
- The previous increment-1 stop over app-cache scope was resolved by this implementer prompt, which explicitly includes `maris/app_data.py` scan-cleanup support. That change now verifies successful scene ownership, completed deletion records and SHA-256 cache hashes; live-input stale checks remain active.
- Added the permitted `scripts/a5000_scan.sh` helper because the original GPU launcher requires rasters that scan cleanup deletes. Its deferred command reconstructs isolated inputs and invokes the existing A5000 launcher; the session did not execute remote work.

## Questions

- Git metadata handoff: this sandbox cannot write the shared Git directory. Recommended answer: command center runs the exact installation command under Next from a writable session; it stages the tested merge and records both parents without committing. No product questions remain.
- The app-cache scope question is resolved by the current prompt's explicit assignment; recommended verified-cache behavior is implemented and covered by the scan fixtures.
### Answer (command center, 23:25)

Yes: extend scope to `maris/app_data.py`, only for scenes cleaned by the scan. Conditions: (1) before deleting prep.tif, the scan records a verified signature of the retained radar PNG caches (and whatever app_data used prep.tif for) in a small file next to them; app_data accepts the caches when prep.tif is absent only if that signature matches. (2) Scenes that still have prep.tif (A1F4, 0FF7, Sunday's scene) behave byte-for-byte as before: add a fixture test, and state in the result that `python -m maris.app_data --prepare` output for A1F4 is unchanged (compare hashes of demo-*.json/png against a copy you make in scratch, do not overwrite the real caches). (3) If supporting this needs more than a small change, keep prep.tif downsampled instead and say so.

## Next

0. Merge-only follow-up: `make check` is green; no further implementation. Command center installs the prepared merge using `/home/jorobg/Coding/Maris/.venv/bin/python /home/jorobg/Coding/Maris/.hk/scratch/050-scene-scan/install-main-merge.py --apply`. The helper verifies unchanged branch/main tips, original index and prepared working files, then installs the staged patch and merge metadata without committing. Its default mode performs preflight only. Scratch contains `main-merge.git` and `main-merge.patch`; the real worktree index and branch tip remain unchanged until command center applies the handoff. Continue normal command-center review/commit afterward.

1. Final `make check` is green. Command center starts the overnight job from `/home/jorobg/Coding/Maris-wt/050-scene-scan`. No real downloads or job start were performed in the implementer session.

   `MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/hk job start scene-scan --mem 9G --env CDSE_S3_ACCESS_KEY,CDSE_S3_SECRET_KEY -- /home/jorobg/Coding/Maris/.venv/bin/python -m maris.scan run --plan /home/jorobg/Coding/Maris-wt/050-scene-scan/dist/scan/plan.ready.json`

2. Read `dist/scan/results.md`, `scan.summary.json` and `scan.log.json` after the job starts; production report rows are written after each completed scene. Optional `--limit N` bounds newly attempted scenes. The same plan resumes without replacing prior results or journal entries. Cleanup failures stop the batch and remain blocked on inspection when resumed.
3. GPU work is explicitly deferred: each scene's `run.summary.json.pending_a5000.command` is the exact reconstructible launcher for Hybrid and xView3. Command center may wrap it in a separate `hk job start` with the same S3 environment variables after the CFAR scan. Existing A5000 access/weights are required; no SSH was probed in this session.
