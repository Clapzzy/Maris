# 002-scene-catalogue

**Title.** Sentinel-1 scene catalogue for the AOI and hotspots, marked against the AIS window
**Size.** S
**Status.** merged 171946c4
**Area.** maris/scenes.py, config.yaml (hotspots), tests/test_scenes.py, tests/fixtures/scenes/
**Secrets.** none (the CDSE catalogue is public)

## Goal

The data scouts and every later step need one list of Sentinel-1 passes: which scene, when, where, and whether our AIS recording covers it. The demo scenes are picked from this list.

## Acceptance

- `python -m maris.scenes --start 2026-11-20 --end 2026-11-30` queries the public CDSE OData catalogue (`https://catalogue.dataspace.copernicus.eu/odata/v1/Products`) for Sentinel-1 `IW_GRDH_1S` products intersecting the AOI from `config.yaml`, follows paging, and writes `$MARIS_DATA/scenes.json` (sorted by start time) and `scenes.summary.json`.
- Each scene: product name, id, start and stop time (UTC, ISO), footprint (GeoJSON polygon), orbit direction and relative orbit if the catalogue gives them, S3 path (`S3Path`), the hotspots its footprint intersects, and `in_ais_window` = true when the AIS archive (`$MARIS_DATA/ais/ais.sqlite`, min and max message time) covers start−30 min to stop+30 min. A missing AIS database gives false, not an error.
- `config.yaml` gains `hotspots` with three named boxes (approximate, the domain researcher will adjust): bosphorus [28.8, 41.0, 29.8, 41.6], bg_ro_coast [27.6, 42.0, 29.9, 45.2], poti [40.6, 41.7, 41.8, 42.5] as [west, south, east, north].
- `python -m maris.scenes --list` prints one line per scene: local Sofia time, satellite, hotspots, AIS yes/no.
- Tests use a recorded catalogue response fixture; expected fields written by hand from it. Network budget: at most 1 request per second, at most 100 requests per run.

## Approach

1. Increment 1: add configured hotspots/catalogue limits, record a small public
   CDSE response, implement bounded/paced paging, normalize product metadata,
   and intersect actual footprints with hotspot boxes.
2. Prove query filters, paging, limits, fields and polygon intersections using
   the recorded fixture and hand-written expectations; run `make check`.
3. Increment 2: read AIS archive bounds without writes; add date-range CLI,
   sorted catalogue/summary outputs and offline Sofia-time listing.
4. Prove exact padded AIS boundaries, absent/empty archives, CLI outputs and
   listing on tiny fixtures; run `make check`, then stop and record handoff.

## Receipts

- Increment 1: `make check` — exit 0; 53 tests passed (0.80 s).
- Increment 2, first check: `make check` — exit 2; 53 passed, 1 failed.
  Test fixture insertion supplied seven placeholders for the archive's six
  static-data columns; corrected the fixture insertion without changing expectations.
- Increment 2, final check: `make check` — exit 0; 74 tests passed (0.89 s).
- `git diff --check` — exit 0. All fixtures together: 21,249 bytes (<1 MB).
- CLI tests prove sorted JSON/summary, exact padded AIS bounds across both
  archive tables, missing/empty AIS, offline Sofia winter/summer listing,
  empty catalogues, incomplete paging rejection and existing-output protection.
- No shared data writes, credentials, package additions, commits or servers.
- Live catalogue: four GETs total, paced >=1 s apart, only the permitted CDSE
  host. Initial name-filter probe exposed COG duplicates; the recorded fixture
  and implementation use the exact productType attribute instead.

## Deviations

- Added `scenes` settings mechanically in config.yaml alongside the hotspots
  so network limits, AIS padding and display timezone are editable settings.
- Output files are created exclusively; existing catalogues/summaries cause a
  clear error before network access, respecting the no-overwrite instruction.
  No files outside the assigned area and this task file were changed.

## Questions

- None.

## Next

- Run the real catalogue query (not executed for the target dates in this session):
  `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.scenes --start 2026-11-20 --end 2026-11-30`
- Then inspect offline:
  `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.scenes --list`
- Date bounds are UTC, start inclusive/end exclusive. `scenes.json` is a list
  with product_name, id, start_time, stop_time, footprint, orbit_direction,
  relative_orbit, s3_path, hotspots and in_ais_window. Coverage means archive
  temporal min/max bounds only, not a guarantee of continuous AIS reception.
- Both shared output paths were absent at handoff. Preserve any catalogue
  created later before rerunning; the CLI will never replace existing outputs.
