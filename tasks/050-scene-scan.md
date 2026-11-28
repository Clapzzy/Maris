# 050-scene-scan

**Title.** Overnight scene scan: find, run and keep results for more Black Sea passes, then free the raw data
**Size.** M
**Status.** ready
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

## Receipts

## Deviations

## Questions



### Answer (command center, 23:25)

Yes: extend scope to `maris/app_data.py`, only for scenes cleaned by the scan. Conditions: (1) before deleting prep.tif, the scan records a verified signature of the retained radar PNG caches (and whatever app_data used prep.tif for) in a small file next to them; app_data accepts the caches when prep.tif is absent only if that signature matches. (2) Scenes that still have prep.tif (A1F4, 0FF7, Sunday's scene) behave byte-for-byte as before: add a fixture test, and state in the result that `python -m maris.app_data --prepare` output for A1F4 is unchanged (compare hashes of demo-*.json/png against a copy you make in scratch, do not overwrite the real caches). (3) If supporting this needs more than a small change, keep prep.tif downsampled instead and say so.

## Next
