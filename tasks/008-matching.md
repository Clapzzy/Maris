# 008-matching

**Title.** Match radar ships to AIS: matched, dark, AIS-only small, suspected spoofing
**Size.** S
**Status.** merged 3ccd3e54
**Area.** maris/match.py, config.yaml (match keys), tests/test_match.py, tests/fixtures/match/
**Secrets.** none

## Goal

The heart of the story: which ships are on radar but silent, and which AIS signals point at empty sea.

## Acceptance

- `python -m maris.match --scene <scene>` reads `detect.geojson`, `ais_at_scene.parquet` (task 007) and `$MARIS_DATA/context/{ports,ignore}.geojson` if present.
- One-to-one pairing with the Hungarian algorithm (scipy `linear_sum_assignment`) on great-circle distance; a pair is accepted only within 2 km (config).
- Categories, from the build plan: **matched**; **dark** = radar ship with no AIS within 2 km, not within 1 km of a port, not within an ignore-list radius; **ais_only_small** = AIS ship with no radar match and AIS length under 25 m (or unknown length; record which); **suspected_spoofing** = AIS ship over 50 m long with no radar match and an unmatched radar ship within 20 km. Other unmatched AIS ships = **ais_only**. Ignored and port detections keep their own category.
- Writes `match.geojson` (radar ships and unmatched AIS ships, category, mmsi, distance_m, nearest unmatched radar ship for spoofing), `match.summary.json` (count per category) and `match.png` (colours per category).
- Tests: hand-placed fixtures for each category, including two ships competing for one AIS position (Hungarian must pick the closer pairing overall) and a pair at 2.1 km (unmatched).

## Approach

1. Increment 1: add a tiny hand-specified mask fixture and failing tests for point/window reads, raster bounds/nodata/CRS, and AIS exclusion before pairing, darkness and spoof-neighbour searches.
2. Implement mask sampling and `not_observable` classification in `maris/match.py`; add the grey colour in match config; run `make check`.
3. Increment 2: add failing scene/CLI tests requiring `mask.tif`, summary input/count provenance and grey PNG markers; wire scene mask sampling; run `make check`.
4. Check `risk.score_ships` with actual `not_observable` output; leave risk.py unchanged and record a Question if it rejects the category.
5. Preserve production artifacts; no network requests or production-data writes. Record each inspection finding and exact next command.

## Receipts

- Fix increment 2 `make check` — exit 0; compileall succeeded; 889 passed (63.25 s). Full output: `/home/jorobg/Coding/Maris/.hk/scratch/008-matching/observability-make-check.log`. Existing dependency deprecation warnings remain; no tests skipped or weakened.
- Fix increment 2 red: `python -B -m pytest -q --tb=short tests/test_match.py -k 'cli_classifies_mask or cli_requires_valid_mask'` — exit 1, 5 failed before CLI integration: excluded AIS remained ais_only, and missing/corrupt/invalid masks were ignored.
- Fix increment 2 focused `python -B -m pytest -q -x --tb=short tests/test_match.py` — exit 0; 68 passed (8.73 s). Includes required mask, summary count/input provenance, grey PNG pixels, untouched inputs, and honest errors without partial publication.
- Real-scene preview generated in scratch only: `/home/jorobg/Coding/Maris/.hk/scratch/008-matching/observability-preview/runs/S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4/`. Inputs/context are read-only symlinks to shared data. Counts: matched 4, unmatched_radar 4, not_observable 59, every other category 0. Visually checked grey markers and readable counts/provenance in match.png.
- Risk compatibility probe using an actual preview not_observable feature and empty context — exit 1: `risk.score_ships` raises `ValueError: unknown match category` at maris/risk.py:146. No risk code changed; see Question.
- `git diff --check` — exit 0. Fixtures total 113,673 bytes before increment 2 (well under 1 MB); GeoTIFFs are generated in temporary test directories, never committed.
- Fix increment 1 red: `python -B -m pytest -q tests/test_match.py -k 'mask_membership or mask_reprojects or unobservable'` — exit 1, 4 failed before implementation (missing mask reader/observability API).
- Fix increment 1 `make check` — exit 0; compileall succeeded; 884 passed (51.16 s). Tiny mask tests verify 1x1 masked reads, nodata, all raster edges, projected CRS, and exclusion before pairing, darkness and spoof-neighbour searches.
- Read-only check of inspected S1C scene: 63 AIS, 4 observable, 59 outside mask; existing outside-mask labels are exactly 7 suspected_spoofing + 22 ais_only + 30 ais_only_small. No production output modified.
- Previous blocked attempt: scipy import and `python -m pip install --no-index scipy` both exited 1; no local wheel was available and no increments or checks ran then.
- Resumed: `python -c 'import scipy; print(scipy.__version__)'` — exit 0; installed version 1.18.1 pinned in requirements.txt. No install/network request needed.
- Increment 1 `make check` — exit 0; compileall succeeded; 266 tests passed (11.20 s). Hand-placed fixtures cover all requested categories, Hungarian global minimum and competition, 2.1 km rejection, strict length boundaries, empty inputs, spherical distances, context precedence/MultiPoint, configuration and invalid inputs.
- Increment 2 initial focused `python -B -m pytest -q -x tests/test_match.py` — exit 1; 42 passed, one failed. Subsecond test helper accidentally retained an old byte-key Parquet timestamp alongside a new string key. Corrected the helper to replace the byte key; production provenance validation correctly rejected the inconsistent fixture.
- Increment 2 final focused `python -B -m pytest -q -x tests/test_match.py` — exit 0; 59 passed (4.51 s). Actual task-007 Parquet schema, subprocess CLI/readback, all category counts and PNG colours, unknown lengths, threshold boundaries, optional/missing/placeholder context, empty inputs, scene/time provenance, malformed/missing inputs, existing outputs/dangling symlinks and publication-race rollback are exercised.
- Increment 2 `make check` — exit 0; compileall succeeded; 300 tests passed (13.03 s). Existing Rasterio/NumPy deprecation warnings remain; no warnings originated in matching tests.
- Visually inspected fixture `match.png`: title/time, per-category legend/counts, longitude/latitude axes and placeholder-context note are readable. All fixtures remain below 1 MB; fixture tests establish behaviour, not real-world precision/recall.
- No external requests, credentials, live AIS/catalogue queries, shared production-data writes, servers, background jobs, commits or pushes.

## Deviations

- FIXED — 28 Nov 11:50 Burgas finding: all 7 outside-mask suspected_spoofing positions become not_observable. Spoofing requires observable AIS; excluded AIS never enter pairing or any nearest-radar search.
- FIXED — 28 Nov 11:50 Varna finding: all 52 outside-mask ais_only/ais_only_small positions become not_observable, regardless of ship length. Excluded AIS also cannot suppress a radar dark label or win a pairing.
- FIXED — observable-area reporting: mask.tif is required, sampled through 1x1 masked pixel windows, and named as a summary input; not_observable has its own count and configurable grey markers/legend. The mask's value 1 is the upstream file-format contract, not a new tunable threshold.
- NOT FIXED WITH REASON — risk.py rejects not_observable as an unknown category. The prompt explicitly forbids changing risk.py and requests a Question if it breaks; companion task 010 must handle it before pipeline rollout.
- Fix pass stays within the assigned implementation/test/config area; only this task file is additionally updated. No dependencies changed. Existing production match outputs are preserved; the new real-scene artifacts live only in scratch. No review/inspect files for task 008 existed; the supplied 11:50 inspection is the finding source.
- Mechanical shared edit: requirements.txt pins the installed scipy==1.18.1.
- Added `unmatched_radar` for one-to-one competition: an unpaired radar detection with AIS within 2 km does not meet the explicit dark predicate. Preserve its nearest AIS MMSI/distance. Pairing precedes context; unpaired context detections use ignore before port. Spoofing searches all unpaired radar, including context detections, per acceptance wording.
- Preserve both upstream time conventions: `acquisition_time`/`acquisition_end` are detection/product start/end; `acquisition_time_utc` is the AIS target. AIS rows must agree with Parquet metadata, and the target must lie inside the product's acquisition interval, allowing finer-precision catalogue midpoints. All outputs carry these fields and the product name.
- Existing outputs are refused, including dangling symlinks. Stage complete artifacts, publish by exclusive hard links with the summary last, and roll back only files published by this attempt if a destination appears concurrently. No implementation files outside the assigned area changed; this task file and requirements.txt are the only additional edits.

## Questions

- Blocking downstream compatibility: should task 010 explicitly accept `not_observable` and exclude these AIS features from risk scoring and ship-neighbour calculations? Recommended answer: yes; apply the exclusion before category validation and neighbour construction, retain an excluded count in the risk summary, and add an upstream matching regression. Current risk.py:146 raises `ValueError: unknown match category` on the actual new output. This fixer leaves risk.py unchanged as instructed.

## Next

- Command center: route the blocking Question to task 010 before rolling the new matching category into the shared pipeline. Matching fixes are complete in 2 increments; no third increment is needed here.
- After the companion risk change and regression, exact next command from this worktree: `make check`.
- Inspect the real-scene preview's match.summary.json, match.geojson and match.png under the scratch path in Receipts. Shared production artifacts were not overwritten; a normal rerun against that run still refuses its existing outputs. Arrange a fresh run/output location through command center when rolling out both fixes.
