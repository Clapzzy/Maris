# 008-matching

**Title.** Match radar ships to AIS: matched, dark, AIS-only small, suspected spoofing
**Size.** S
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
