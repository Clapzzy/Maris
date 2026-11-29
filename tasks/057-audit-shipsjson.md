# 057-audit-shipsjson

**Title.** Independent audit: every value in ships.json against the pipeline outputs
**Size.** S
**Status.** open
**Area.** maris/viewmodel.py (fixes only), tests/test_viewmodel*.py, dist/qa/057/ (report)
**Secrets.** none

## Goal
The founder wants rigorous testing before the demo is filmed. ships.json drives every number on the map page. Without reusing viewmodel code, recompute independently from risk.geojson, match.geojson, ais_at_scene.parquet, context/*.geojson and eez.geojson for all three scenes in data/runs (MARIS_DATA=/home/jorobg/Coding/Maris/data; demo scene S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77).

## Acceptance
- Check per ship: lat/lon, risk_level, total_points == sum(reasons), ais_status, ais name/mmsi/speed/course, nearest_infrastructure name/kind/distance_m (recompute geodesically to ±2%), nearest_ship distance (±2%), waters (EEZ point-in-polygon), length_m. Check every counts{} field and ais_positions (count, matched flags, in footprint, ±window).
- dist/qa/057/report.md: a table of every mismatch with the expected value, the found value and the cause. Fix real bugs in maris/viewmodel.py only, with a test for each, then re-run viewmodel for the three scenes (move old ships.json aside). Do not change risk scores or the pipeline. `make check` green. Finish within 40 minutes.
