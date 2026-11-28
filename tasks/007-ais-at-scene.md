# 007-ais-at-scene

**Title.** AIS positions at a scene's acquisition time
**Size.** S
**Status.** merged 64f01b9f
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

1. Fix increment 1: search `scenes.json`, then every other `scenes*.json`; retain catalogue validation and record the catalogue actually used.
2. Reuse the tiny catalogue fixture and failing CLI regressions for refreshed/missing current catalogues and precedence; run `make check`.
3. Fix increment 2: when no catalogue lists the scene, use `scene_id.interval` midpoint and read only sigma0/prep raster metadata for a WGS84 bbox; print and record the fallback sources.
4. Add tiny generated-raster regressions for the reported product, both raster names, projected CRS, metadata-only reads and invalid metadata; verify explicit overrides still work; run `make check`.
5. Update finding dispositions, receipts and the exact command-center next command. No live data writes, network, jobs, commits or additional increments planned.

## Receipts

- Fix increment 2 final `make check` — exit 0; compileall succeeded; 1073 tests passed (82.29 s). Full log: `/tmp/007-ais-at-scene-increment-2.check.log`.
- Final `git diff --check` — exit 0. AIS lookup fixtures total 4,295 bytes; raster fixtures are generated only in temporary test directories.

- Fix increment 2 red `python -B -m pytest -q tests/test_ais_lookup.py -k 'unlisted_live_product or raster_fallback'` — exit 1; all five new cases fail with the old unlisted-scene error before implementation.
- Fix increment 2 focused `python -B -m pytest -q -x tests/test_ais_lookup.py` — exit 0; 34 passed (9.07 s). Tests cover both raster filenames, hand-calculated product midpoint, output provenance, unchanged raster bytes, projected CRS conversion, sigma0 precedence, a metadata-only proxy that forbids all pixel access, missing CRS and mismatched scene tags. Existing explicit-input and overwrite protections remain green.

- Fix increment 1 `make check` — exit 0; compileall succeeded; 1068 tests passed (77.39 s). Read-only scene-resolution smoke check of the reported S1D product selects `scenes.2026-11-27.json` and midpoint `2026-11-24T04:04:49.905840+00:00`; no live AIS archive or outputs touched.

- Fix increment 1 red `python -B -m pytest -q tests/test_ais_lookup.py -k 'archived_catalogue or current_catalogue'` — exit 1; two archived-catalogue cases fail with the reported unlisted-scene error, current-catalogue precedence passes.

- Increment 1 initial `make check` — exit 2; 34 passed, one fixture-count assertion failed. Hand recount: shortened window has two rows for MMSI 001 and one each for 004/009/010/011/012/013 (8 total); corrected the erroneous expected count of 7.
- Increment 1 final `make check` — exit 0; compileall succeeded; 41 tests passed (0.85 s). Tiny SQL fixture verifies hand-calculated interpolation/projection, nearest bracketing and motion fields, +/-30-minute limits, unavailable motion, static join, polygon/corner/5 km filtering, configurable thresholds and byte-unchanged archive reads.
- Increment 2 focused `python -B -m pytest -q -x tests/test_ais_lookup.py` — exit 0; 26 tests passed (2.59 s). Includes real subprocess CLI runs and Parquet readback against synthetic SQL/catalogue fixtures.
- Increment 2 final `make check` — exit 0; compileall succeeded; 57 tests passed (3.25 s). Verifies catalogue midpoint/UTC offsets, explicit time/bbox fallback, configurable thresholds, typed empty Parquet, scene/time provenance, method/drop counts, static fields, invalid/missing input rejection and no overwrite of completed outputs.
- `git diff --check` — exit 0. AIS lookup fixtures total 3,657 bytes. No live AIS archive, catalogue service, credentials, server or background job used; no commit/push performed.

## Deviations

- **Fixed — live blocker, refreshed catalogue loses older products:** search `scenes.json` first, then sorted `scenes*.json` scene lists, excluding the pipeline's `*.summary.json` receipts. Record the selected catalogue in summary `input_files`. Regressions fail before the fix for absent and refreshed primary catalogues; current catalogue precedence is preserved. No 007 review/inspection file exists in this worktree; the supplied live failure is the finding source.
- **Fixed — unlisted products require manual time/bbox:** after searching catalogues, derive the midpoint using `maris.scene_id.interval` and the WGS84 bbox from `runs/<scene>/sigma0.tif`, or `prep.tif` when sigma0 is absent. Open read-only and inspect metadata only; transform projected CRS bounds, reject missing CRS/conflicting identity tags, print the derived midpoint/bbox/source, and record `scene_source=product_name_raster_bounds` plus the raster input path. Tiny regressions fail before implementation. Explicit `--time/--bbox` remains available.
- Fix scope: only assigned implementation/tests/fixtures and this task file changed. Reused existing pinned Rasterio; no dependency/config edits, live AIS reads, live output writes, external requests, jobs, commits or pushes. Two of three authorized increments used.

Prior implementation deviations retained below for history:

- Mechanical shared edits: `config.yaml` gains `ais_lookup.window_minutes` and `footprint_buffer_m`; `requirements.txt` pins PyArrow, Shapely and pyproj, installed in the shared `.venv`.
- Initial PyArrow 21 install failed because Python 3.14 lacks its wheel/Arrow C++ build dependency. Installed and pinned the available Python-3.14 wheel, PyArrow 26.0.1; no source build needed.
- The catalogue implementation is absent in this base. Reads the task-002 scene list (`name`, `start`, `stop`, `footprint`), also accepting `product_name`, common UTC field spellings, an explicit `mid_time`, or a `scenes` wrapper. Synthetic catalogue compatibility is tested; integration with task 002 remains a command-center follow-up.
- Exact-time reports use method `interpolated` and zero gap. Output SOG/COG use the nearest report (earlier wins ties). One-sided moving reports missing SOG/COG are excluded with a separate summary count; stationary reports need no course. Static fields are honestly marked as the latest archive snapshot.
- Existing run outputs are refused rather than overwritten. All implementation/test files are in the assigned area; this task file and the mechanical shared edits above are the only other changes.

## Questions

- None. Both supplied scene-resolution findings are fixed; no unresolved blocker or major remains.

## Next

Command center: run the finite offline lookup for the reported scene; the archived catalogue now resolves its exact catalogue midpoint/footprint. If all catalogues omit a future scene, local raster metadata supplies the fallback automatically. Existing outputs remain protected against replacement.

`MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.ais_lookup --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7`

Inspect `runs/<scene>/ais_lookup.summary.json` and `ais_at_scene.parquet`, then resume the command-center pipeline. No further fixer increments are pending.
