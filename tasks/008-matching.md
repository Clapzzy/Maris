# 008-matching

**Title.** Match radar ships to AIS: matched, dark, AIS-only small, suspected spoofing
**Size.** S
**Status.** merged 05f471e1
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

1. Implement configurable great-circle Hungarian pairing and category rules in `maris/match.py`.
2. Add hand-placed fixtures for every category, global competition, the 2.1 km rejection and length boundaries; run `make check` (increment 1).
3. Add the scene CLI, validate detect/AIS provenance, read optional port/ignore context and publish GeoJSON, summary and coloured PNG without overwrites.
4. Exercise the real task-007 Parquet schema, empty/missing-context scenes, provenance failures, configuration and overwrite protection; run `make check` (increment 2).
5. Pin scipy in `requirements.txt` as the mechanical dependency deviation; use no external data or services.

## Receipts

- Previous blocked attempt: scipy import and `python -m pip install --no-index scipy` both exited 1; no local wheel was available and no increments or checks ran then.
- Resumed: `python -c 'import scipy; print(scipy.__version__)'` — exit 0; installed version 1.18.1 pinned in requirements.txt. No install/network request needed.
- Increment 1 `make check` — exit 0; compileall succeeded; 266 tests passed (11.20 s). Hand-placed fixtures cover all requested categories, Hungarian global minimum and competition, 2.1 km rejection, strict length boundaries, empty inputs, spherical distances, context precedence/MultiPoint, configuration and invalid inputs.
- Increment 2 initial focused `python -B -m pytest -q -x tests/test_match.py` — exit 1; 42 passed, one failed. Subsecond test helper accidentally retained an old byte-key Parquet timestamp alongside a new string key. Corrected the helper to replace the byte key; production provenance validation correctly rejected the inconsistent fixture.
- Increment 2 final focused `python -B -m pytest -q -x tests/test_match.py` — exit 0; 59 passed (4.51 s). Actual task-007 Parquet schema, subprocess CLI/readback, all category counts and PNG colours, unknown lengths, threshold boundaries, optional/missing/placeholder context, empty inputs, scene/time provenance, malformed/missing inputs, existing outputs/dangling symlinks and publication-race rollback are exercised.
- Increment 2 `make check` — exit 0; compileall succeeded; 300 tests passed (13.03 s). Existing Rasterio/NumPy deprecation warnings remain; no warnings originated in matching tests.
- Visually inspected fixture `match.png`: title/time, per-category legend/counts, longitude/latitude axes and placeholder-context note are readable. All fixtures remain below 1 MB; fixture tests establish behaviour, not real-world precision/recall.
- No external requests, credentials, live AIS/catalogue queries, shared production-data writes, servers, background jobs, commits or pushes.

## Deviations

- Mechanical shared edit: requirements.txt pins the installed scipy==1.18.1.
- Added `unmatched_radar` for one-to-one competition: an unpaired radar detection with AIS within 2 km does not meet the explicit dark predicate. Preserve its nearest AIS MMSI/distance. Pairing precedes context; unpaired context detections use ignore before port. Spoofing searches all unpaired radar, including context detections, per acceptance wording.
- Preserve both upstream time conventions: `acquisition_time`/`acquisition_end` are detection/product start/end; `acquisition_time_utc` is the AIS target. AIS rows must agree with Parquet metadata, and the target must lie inside the product's acquisition interval, allowing finer-precision catalogue midpoints. All outputs carry these fields and the product name.
- Existing outputs are refused, including dangling symlinks. Stage complete artifacts, publish by exclusive hard links with the summary last, and roll back only files published by this attempt if a destination appears concurrently. No implementation files outside the assigned area changed; this task file and requirements.txt are the only additional edits.

## Questions

- None blocking. Dependency blocker resolved by command center: scipy 1.18.1 is installed; no download is needed.
- Recommendation: inspect real context provenance and AIS coverage on the first prepared scene before using category counts in a pitch. No labelled accuracy evaluation was requested or claimed.

## Next

- No implementation increments remain. Command center: after merging, set `SCENE_ID` to an official product name whose run already contains `detect.geojson` and task-007 `ais_at_scene.parquet`; optional task-009 context belongs under `$MARIS_DATA/context/`.

`MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.match --scene "$SCENE_ID"`

- Inspect `runs/$SCENE_ID/match.summary.json`, `match.png` and `match.geojson`. Matching uses the full dense distance matrix; large runs have not been benchmarked. Existing outputs are deliberately preserved/refused.
