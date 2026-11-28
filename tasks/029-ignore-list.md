# 029-ignore-list

**Title.** Ignore list of fixed offshore structures from EMODnet and OpenStreetMap
**Size.** S
**Status.** ready
**Area.** maris/context.py (ignore layer only), data_sources/ignore*, tests/test_context.py, tests/fixtures/context/
**Secrets.** none

## Goal

Build-plan task 017. Gas platforms and other fixed structures return strong radar echoes and have no AIS, so without an ignore list they become "dark vessels" near pipelines: exactly the false alarm a judge would spot. `maris.context --build` already writes `ignore.geojson` (today one placeholder, Galata) and matching already honours it (category `ignored`).

## Acceptance

- Replace the placeholder with real positions inside the AOI (config.yaml bbox) from: EMODnet Human Activities "Offshore installations" (WFS at ows.emodnet-humanactivities.eu, layer platforms or the current equivalent; licence as published) and OpenStreetMap via Overpass (`man_made=offshore_platform`, `seamark:type=platform`, `seamark:type=light_vessel`, `man_made=lighthouse` offshore, `seamark:type=buoy_*` only if larger than 10 m is stated, skip ordinary buoys). Deduplicate within 200 m; keep name, operator if known, kind, source, source id.
- Commit the result under `data_sources/ignore.geojson` (< 1 MB) with a `fetched_at` and source/licence notes in `data_sources/README.md` (cite OSM ODbL and EMODnet). `maris.context --build` uses it offline; a `--refresh-ignore` flag re-fetches.
- Print the count by kind and list names; expected to include at least Galata, Kavarna and Lebada / Midia platforms if the sources have them (say which are missing, do not invent coordinates).
- Tests on fixtures: dedup, AOI clip, schema. `make check` green.

## Decided by the command center

- Do not change match.py or risk.py; the ignore radius stays as configured.
