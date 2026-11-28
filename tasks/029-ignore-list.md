# 029-ignore-list

**Title.** Ignore list of fixed offshore structures from EMODnet and OpenStreetMap
**Size.** S
**Status.** merged 90208344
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

## Approach

1. Add fixture-driven EMODnet/OSM parsing, AOI clipping, 200 m deduplication and provenance-preserving ignore schema; run `make check`.
2. Add bounded, cached `--refresh-ignore` fetching and offline build reporting with fixture CLI/cache tests; run `make check`.
3. Fetch the real AOI subset, replace the bundled placeholder, document licences/missing names, verify offline build and dataset schema; run `make check`.
Keep matching/risk unchanged; put endpoints, thresholds and limits in config.yaml.
Use only EMODnet WFS and OSM Overpass; cache raw responses in shared data.

## Receipts

- Increment 1: `make check` exited 2 twice (235 passed, 1 failed): new tests displaced existing EEZ assertions; restored them to their original test. An overlapping initial check also exited 2 for the same displacement.
- Increment 1 final `make check`: exit 0; 786 passed (44.94 s).
- Increment 2 `make check`: exit 2 (collection error from a stray patch token in a new assertion); corrected.
- Increment 2 final `make check`: exit 0; 790 passed (37.87 s).
- Increment 3 targeted context checks: exit 0; 41 passed (1.52 s).
- Isolated offline CLI: `MARIS_DATA=/home/jorobg/Coding/Maris/.hk/scratch/029-ignore-list/offline-review .venv/bin/python -m maris.context --build` exited 0; summary/map and 23 platform positions produced.
- Source evidence: 7 EMODnet records and 606 OSM elements fetched; 28 retained source records deduplicated into 23 platforms; bundled file 56,105 bytes; all fixtures 109,104 bytes. Counts by other kinds: zero.
- Real raw replies, WFS discovery/schema and licence metadata: `/home/jorobg/Coding/Maris/data/raw/context/ignore-discovery/`. Collection fetched_at: 2026-11-28T09:38:15.856943+00:00. Initial Overpass GET returned HTTP 406; POST succeeded. Refresh implementation uses POST, without retries.
- Increment 3 final `make check`: exit 0; 792 passed (50.38 s).

## Deviations

Mechanical edits outside the named area: config.yaml adds ignore endpoints/thresholds/limits; data_sources/README.md documents source licences, selection and refresh workflow. No match.py or risk.py changes; existing 500 m radius retained.

Fixed-structure selection excludes explicitly mobile drilling units and OSM points within the configured dedup distance of EMODnet mobile records (3 EMODnet + 4 OSM records). No invented coordinates or aliases.

## Questions

None pending. Sources do not identify Galata, Kavarna, Lebada or Midia by name. The Bulgarian EMODnet BG01 record remains GAS PLATFORM at its published position; do not relabel it as Galata.

## Next

No implementation work remains. Command center: review the changes and build shared offline artifacts from this worktree:

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data .venv/bin/python -m maris.context --build
```
