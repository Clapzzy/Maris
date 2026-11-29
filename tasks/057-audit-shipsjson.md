# 057-audit-shipsjson

**Title.** Independent audit: every value in ships.json against the pipeline outputs
**Size.** S
**Status.** merged 56cff794
**Area.** maris/viewmodel.py (fixes only), tests/test_viewmodel*.py, dist/qa/057/ (report)
**Secrets.** none

## Goal
The founder wants rigorous testing before the demo is filmed. ships.json drives every number on the map page. Without reusing viewmodel code, recompute independently from risk.geojson, match.geojson, ais_at_scene.parquet, context/*.geojson and eez.geojson for all three scenes in data/runs (MARIS_DATA=/home/jorobg/Coding/Maris/data; demo scene S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77).

## Acceptance
- Check per ship: lat/lon, risk_level, total_points == sum(reasons), ais_status, ais name/mmsi/speed/course, nearest_infrastructure name/kind/distance_m (recompute geodesically to ±2%), nearest_ship distance (±2%), waters (EEZ point-in-polygon), length_m. Check every counts{} field and ais_positions (count, matched flags, in footprint, ±window).
- dist/qa/057/report.md: a table of every mismatch with the expected value, the found value and the cause. Fix real bugs in maris/viewmodel.py only, with a test for each, then re-run viewmodel for the three scenes (move old ships.json aside). Do not change risk scores or the pipeline. `make check` green. Finish within 40 minutes.

## Approach

1. Independently audit all three cached documents against pipeline artifacts; save reproducible checks and every mismatch under dist/qa/057/.
   Hand-calculated tiny fixtures prove the audit's identity, counts, geometry and AIS expectations; run make check.
2. Fix demonstrated viewmodel bugs only, with focused fixture regressions; run make check.
3. Fix the example-neighbour mismatch exposed by the refreshed demo; preserve examples, move existing ships artifact pairs aside, regenerate all three scenes, rerun the independent audit and record limitations; run make check.
   Acceptance covers every listed ship field, every count, geodesic distances (2%), EEZ containment and AIS footprint/time-window membership.

## Receipts

- Increment 1: independent baseline audit exit 0 — 3 scenes, 132 cards, 101 AIS markers, 3,576 checks, zero mismatches; `dist/qa/057/before.json` records source hashes and counts.
- Increment 1: `python -m pytest -q tests/test_viewmodel_audit.py` exit 0 — 3 hand-fixture audit tests passed.
- Increment 1: `make check` exit 0 — 1,605 passed, 5,511 warnings, 256.09 s; `/tmp/057-check-1.log`.
- Increment 2: six new AIS guard regressions failed against the original implementation (expected red; `/tmp/057-guards-before.log`); all pass after fixes limited to viewmodel.py.
- Increment 2: `python -B -m pytest -q tests/test_viewmodel.py tests/test_viewmodel_map.py tests/test_viewmodel_audit.py` exit 0 — 43 passed, 9 warnings, 2.67 s.
- Increment 2: `make check` exit 0 — 1,611 passed, 5,511 warnings, 225.65 s; `/tmp/057-check-2.log`.
- Increment 3: regeneration preflight detected a concurrent demo refresh adding two labelled examples; stopped before moving any file. Pipeline/context hashes were unchanged. Independent re-audit found two mismatched fields on ship-000016 (nearest display number and distance); `dist/qa/057/pre-regeneration.json` and the report retain expected/found values and cause.
- Increment 3: tiny real/example-neighbour regression failed before the fix (expected red; `/tmp/057-neighbours-before.log`). The fix isolates both neighbours and close pairs by real/example status. `python -B -m pytest -q tests/test_viewmodel.py tests/test_viewmodel_map.py tests/test_viewmodel_audit.py` exit 0 — 62 passed, 27 warnings, 4.14 s. Audit sensitivity tests catch corrupted ship fields, every count, AIS flags/membership and timing.
- Increment 3: all three `python -B -m maris.viewmodel --scene ...` regenerations exit 0. Original artifact pairs are preserved at `data/runs/<SCENE>/ships.before-057/{ships.json,ships.summary.json}`. The demo retained `--examples /home/jorobg/Coding/Maris/data/examples/5C77-examples.json`; counts and AIS positions are unchanged. Only ship-000016's neighbour changed among ship fields; the config source path now identifies this worktree. Exact commands, backups, hashes and diffs: `dist/qa/057/regeneration.json`.
- Increment 3: `python -B dist/qa/057/audit.py --data /home/jorobg/Coding/Maris/data --output dist/qa/057/after.json` exit 0 — 3 scenes, 132 real cards, 2 separately counted examples, 101 AIS markers, 3,578 checks, zero remaining mismatches. Maximum infrastructure distance error 0.007888%; nearest-ship distances agree exactly. Audited pipeline/context inputs retain their original hashes; no scores or pipeline outputs changed.
- Increment 3: `make check` exit 0 — 1,630 passed, 5,529 warnings, 215.00 s; `/tmp/057-check-3.log`. All three required full checks passed. `git diff --check` exit 0.

## Deviations

Added the required tiny hand-authored fixture under `tests/fixtures/viewmodel/audit.json` outside the named source/test files. The concurrent demo refresh was preserved and independently re-audited rather than replaced with a no-example run. Implementation fixes remain confined to `maris/viewmodel.py`; no config, dependencies, UI, risk scores or pipeline changes. No network calls. The existing `dist/` ignore rule also covers the required report/checker; command center must explicitly include `dist/qa/057/` during integration.

## Questions

None.

## Next

All three increments are complete; no remaining implementation work or questions. Command center: review `dist/qa/057/report.md` and integrate through hk. Explicitly include the ignored report directory because the audit tests load its independent checker. No commit or push was made.

Exact next command:
```bash
git add -f dist/qa/057/
```
