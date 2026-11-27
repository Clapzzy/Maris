# 007-ais-at-scene

**Title.** AIS positions at a scene's acquisition time
**Size.** S
**Status.** ready
**Area.** maris/ais_lookup.py, tests/test_ais_lookup.py, tests/fixtures/ais_lookup/
**Secrets.** none

## Goal

Matching needs, for each ship heard on AIS, where it claimed to be at the exact moment the satellite passed.

## Acceptance

- `python -m maris.ais_lookup --scene <scene>` reads the scene's mid time and footprint from `$MARIS_DATA/scenes.json` (or `--time ISO --bbox W S E N` when the scene is not listed) and the AIS archive `$MARIS_DATA/ais/ais.sqlite` (schema from task 001; read it, do not change it).
- For each MMSI with reports from 30 minutes before to 30 minutes after: position interpolated linearly in time between the nearest report before and after; with reports on one side only, dead-reckoned from the nearest report with its speed and course, for at most 30 minutes; ships whose position falls outside the footprint (buffered 5 km) are dropped.
- Writes `$MARIS_DATA/runs/<scene>/ais_at_scene.parquet` (mmsi, lon, lat, method interpolated or projected, seconds to nearest report, report count, sog, cog, plus name, ship type and length from the static table when known) and `ais_lookup.summary.json` (counts by method, ships dropped outside the footprint).
- Tests on a fixture SQLite with hand-made tracks: a ship heading east at 10 knots for 20 minutes, a single-report ship, a ship outside the box; expected positions computed by hand (1 knot = 1852 m per hour).

## Approach

## Receipts

## Deviations

## Questions

## Next
