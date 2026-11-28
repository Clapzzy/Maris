# 052-satellite-basemap

**Title.** Offline satellite background map for the Black Sea demo, licensed and credited
**Size.** S
**Status.** ready
**Area.** scripts/basemap.py (new), docs/data-sources.md, tests/test_basemap*.py
**Secrets.** none

## Goal

The founder's redesign uses a satellite-photo background. The demo laptop may be offline, so we need a licensed satellite basemap cached locally for the Black Sea AOI.

## Acceptance

- Pick the source: prefer Sentinel-2 cloudless by EOX (Copernicus imagery). Record in docs/data-sources.md the exact tile URL, layer/year, licence text and required attribution, citing the provider's licence page. If its licence forbids this use (commercial/competition demo), say so and propose the next option (e.g. Esri World Imagery) with its terms; do not download a source whose terms forbid caching.
- `python scripts/basemap.py fetch --bbox <AOI from config> --zoom 5-11 --out data/basemap/<source>/` caches XYZ tiles (or one MBTiles/PMTiles), polite rate limit, resumable, total size printed before download with a `--dry-run`; stop if over 3 GB.
- A tiny static preview `data/basemap/preview.html` (Leaflet, local tiles) proves the tiles load offline.
- `make check` green (tests use a fake tile server).

## From the build plan

AOI is config.yaml's Black Sea box used by the app.

## Decided by the command center

- The command center runs the real fetch after reading the dry-run size.
- Credit line text must be exact as the licence requires.

## Approach

## Receipts

## Deviations

## Questions

## Next
