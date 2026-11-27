# 007-ais-at-scene

**Title.** AIS positions at a scene's acquisition time
**Size.** S
**Status.** merged af572f31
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

1. Increment 1: add configurable 30-minute window/5 km buffer; read task-001 SQLite in read-only mode and estimate each vessel at the target UTC time.
2. Use nearest bracketing reports for linear interpolation; project one-sided reports using SOG/COG, and count unavailable-motion exclusions honestly.
3. Add a tiny SQL fixture with hand-calculated eastbound, single-report, boundary, missing-motion and outside tracks; test metric footprint filtering and run `make check`.
4. Increment 2: resolve catalogue midpoint/GeoJSON footprint or explicit time/bbox; write typed Parquet and summary with scene/time, thresholds, inputs, counts and runtime.
5. Test the CLI against fixture catalogues, fallback arguments, empty results and invalid/missing inputs; run `make check`, update receipts and stop.
6. Mechanical shared edits: config settings and pinned Parquet/geometry dependencies only. No live archive queries, application network calls or background jobs.

## Receipts

- Increment 1 initial `make check` — exit 2; 34 passed, one fixture-count assertion failed. Hand recount: shortened window has two rows for MMSI 001 and one each for 004/009/010/011/012/013 (8 total); corrected the erroneous expected count of 7.
- Increment 1 final `make check` — exit 0; compileall succeeded; 41 tests passed (0.85 s). Tiny SQL fixture verifies hand-calculated interpolation/projection, nearest bracketing and motion fields, +/-30-minute limits, unavailable motion, static join, polygon/corner/5 km filtering, configurable thresholds and byte-unchanged archive reads.
- Increment 2 focused `python -B -m pytest -q -x tests/test_ais_lookup.py` — exit 0; 26 tests passed (2.59 s). Includes real subprocess CLI runs and Parquet readback against synthetic SQL/catalogue fixtures.
- Increment 2 final `make check` — exit 0; compileall succeeded; 57 tests passed (3.25 s). Verifies catalogue midpoint/UTC offsets, explicit time/bbox fallback, configurable thresholds, typed empty Parquet, scene/time provenance, method/drop counts, static fields, invalid/missing input rejection and no overwrite of completed outputs.
- `git diff --check` — exit 0. AIS lookup fixtures total 3,657 bytes. No live AIS archive, catalogue service, credentials, server or background job used; no commit/push performed.

## Deviations

- Mechanical shared edits: `config.yaml` gains `ais_lookup.window_minutes` and `footprint_buffer_m`; `requirements.txt` pins PyArrow, Shapely and pyproj, installed in the shared `.venv`.
- Initial PyArrow 21 install failed because Python 3.14 lacks its wheel/Arrow C++ build dependency. Installed and pinned the available Python-3.14 wheel, PyArrow 26.0.1; no source build needed.
- The catalogue implementation is absent in this base. Reads the task-002 scene list (`name`, `start`, `stop`, `footprint`), also accepting `product_name`, common UTC field spellings, an explicit `mid_time`, or a `scenes` wrapper. Synthetic catalogue compatibility is tested; integration with task 002 remains a command-center follow-up.
- Exact-time reports use method `interpolated` and zero gap. Output SOG/COG use the nearest report (earlier wins ties). One-sided moving reports missing SOG/COG are excluded with a separate summary count; stationary reports need no course. Static fields are honestly marked as the latest archive snapshot.
- Existing run outputs are refused rather than overwritten. All implementation/test files are in the assigned area; this task file and the mechanical shared edits above are the only other changes.

## Questions

- None blocking. Recommendation: integrate with task 002's actual catalogue before the first live scene run; synthetic fixtures do not establish real AIS coverage or matching accuracy.

## Next

Command center: after merging, set `SCENE_ID` to an official product name in the generated `$MARIS_DATA/scenes.json`, then run this finite offline lookup against the existing archive:

`MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.ais_lookup --scene "$SCENE_ID"`

If the product is unlisted, supply its verified acquisition midpoint and footprint bbox with `--time ISO --bbox W S E N`. Inspect `runs/<scene>/ais_lookup.summary.json` and `ais_at_scene.parquet`; existing outputs are deliberately preserved/refused. No further increments are authorized or pending in this task.
