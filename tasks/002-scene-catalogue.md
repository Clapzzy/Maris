# 002-scene-catalogue

**Title.** Sentinel-1 scene catalogue for the AOI and hotspots, marked against the AIS window
**Size.** S
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
