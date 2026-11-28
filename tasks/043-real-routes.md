# 043-real-routes

**Title.** Real subsea cable and pipeline routes instead of straight-line placeholders
**Size.** S
**Status.** ready
**Area.** maris/context.py (cables/pipelines sources only), data_sources/cables*, data_sources/pipelines*, data_sources/README.md, tests/test_context.py
**Secrets.** none

## Goal
Every risk reason ("1.4 km from the Balchik–Poti cable") depends on cable and pipeline geometry, which is still a straight-line placeholder (`source: placeholder`). Replace it with real public routes inside the AOI (config.yaml bbox) so the distances judges see are defensible.

## Acceptance
- Cables: TeleGeography's public submarine cable map data (e.g. the cable-geo GeoJSON used by submarinecablemap.com; find the current public endpoint, no login) clipped to the AOI: name, owners if given, ready-for-service year, source URL, fetched_at. Expect at least the Black Sea cables that land in Bulgaria, Romania, Georgia, Turkey, Ukraine, Russia (e.g. KAFOS, Caucasus Cable System, Georgia–Russia); list what was found and what is missing.
- Pipelines: OpenStreetMap via Overpass (`man_made=pipeline` with `location=underwater` or `seamark:type=pipeline_submarine`, `substance=gas|oil`) within the AOI: TurkStream and Blue Stream at least; name, operator, substance, source, osm ids. If OSM lacks one, keep the placeholder for that one only, clearly labelled.
- Committed under data_sources/ (< 2 MB, simplified to ~50 m tolerance), licences in data_sources/README.md (TeleGeography terms as published; OSM ODbL). `maris.context --build` uses them offline; `--refresh-routes` re-fetches.
- Note any change in licence/attribution text needed in the app's source line.
- Tests on fixtures. make check green. Give the exact command to rebuild context and to re-run risk on both scenes (outputs refuse overwrite: use maris.run --force risk).
