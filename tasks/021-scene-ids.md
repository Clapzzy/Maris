# 021-scene-ids

**Title.** One canonical scene id across all modules; Sentinel Hub 429 back-off
**Size.** S
**Status.** ready
**Area.** maris/scene_id.py (new), and the call sites in maris/scenes.py, fetch_s1.py, grd.py, preprocess.py, detect.py, ais_lookup.py; tests/test_scene_id.py
**Secrets.** none

## Goal

Found live tonight: grd.py and fetch_s1.py write `runs/<product>.SAFE/`, while preprocess refuses ids ending in `.SAFE`. Modules must agree, or the pipeline breaks at every hand-off.

## Acceptance

- `maris/scene_id.py`: `canonical(name)` strips a trailing `.SAFE` and whitespace and validates the Sentinel-1 product pattern; `run_dir(name)` = `$MARIS_DATA/runs/<canonical>/`. Every module above accepts either spelling on the CLI and uses only `run_dir`.
- A one-time migration in `python -m maris.scene_id --migrate`: for each `runs/<x>.SAFE` directory, move its files into `runs/<x>/` (a symlink `runs/<x>` -> `<x>.SAFE` may already exist: replace the link with the real directory; never delete data files); report what moved.
- fetch_s1: on HTTP 429, wait (Retry-After header if present, else 30 s, doubling to 240 s) and retry the same tile up to 6 times; cached tiles are never re-requested. fetch_s1 also refuses (before any request) a bbox covering under 10% of the scene footprint from scenes.json, printing the coverage.
- Tests for canonical/run_dir, the migration on a temp tree with a symlink, the 429 retry with a fake server, and the footprint refusal.

## Approach

## Receipts

## Deviations

## Questions

## Next
