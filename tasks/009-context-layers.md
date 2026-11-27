# 009-context-layers

**Title.** Context layers: cables, pipelines, EEZs, ports, zones, ignore list
**Size.** M
**Status.** merged 197b306c
**Area.** maris/context.py, data_sources/ (small committed placeholder files under 1 MB), config.yaml (context keys), tests/test_context.py, tests/fixtures/context/
**Secrets.** none

## Goal

Risk, alerts and the map need the infrastructure and the borders. The domain researchers have routes and zones files, not yet shared; build the loaders now with placeholders so their files drop in later.

## Acceptance

- `python -m maris.context --build` writes `$MARIS_DATA/context/{cables,pipelines,eez,ports,zones,ignore}.geojson`, each with a fixed schema: cables/pipelines (name, owner if known, source), eez (country ISO3, name), ports (name, country), zones (kind = `thin_ais` or `war_affected`, name), ignore (name, kind = platform/buoy/wind, radius_m). Plus `context.summary.json` (feature counts and sources per layer) and `context.png` (all layers on one map of the AOI).
- Inputs: any of GeoJSON, KML, KMZ, GPX or CSV with lon/lat columns dropped into `$MARIS_DATA/context/incoming/<layer>/`; each file is normalised into its layer, with the file name kept as `source`.
- Until the researchers' files arrive, committed placeholders in `data_sources/` mark themselves `source: placeholder`: the Balchik–Poti cable as a straight line, TurkStream and Blue Stream as approximate lines, the Galata platform (43.18 N, 28.27 E is an approximation; mark it so), ports of Varna, Burgas, Constanta, Istanbul, Odesa, Novorossiysk, Batumi, Poti as points. The map must say "placeholder" for these.
- EEZs: `--download-eez` fetches the Marine Regions EEZ boundaries for BGR, ROU, TUR, GEO, UKR, RUS (marineregions.org, at most 20 requests); write the exact command in Next if it is a long download.
- Tests: each input format normalises to the schema; placeholder flag preserved.

## Approach

1. Implement strict WGS84 layer schemas and GeoJSON/KML/KMZ/GPX/CSV loaders; test hand-written tiny fixtures, provenance and invalid inputs; run `make check`.
2. Add labelled placeholder files, config keys, build CLI, summary and AOI quicklook; test counts, replacement by incoming files and placeholder labels; run `make check`.
3. Add Marine Regions EEZ download with a bounded request budget and raw caching; test using local responses, validate the CLI, run `make check` and finish.
All builds validate inputs before replacing generated outputs; incoming researcher files replace placeholders for their layer.

## Receipts

- Increment 1: `make check` → exit 0, 53 passed (five-format fixtures, schemas, provenance, geometry validation; existing AIS tests green).
- Increment 2: `make check` → exit 0, 56 passed (build CLI, exact placeholder counts and coordinates, PNG/summary, incoming replacement, failed-build preservation).
- Final verification after removing the invalid candidate endpoint: `make check` → exit 0, 56 passed in 1.29 s. Increment 3 remains pending; this is a recheck of increments 1–2.
- EEZ access investigation: six requests/attempts total, all to `www.marineregions.org` (including one failed web-tool capabilities attempt); zero requests to other hosts, zero full dataset downloads. `/geoserver/MarineRegions/wfs` returned 404. The official map at https://www.marineregions.org/eezmapper.php names `https://geo.vliz.be/geoserver/` for its layers. https://www.marineregions.org/download_file.php?name=World_EEZ_v12_20231025_gpkg.zip returned an HTML form requiring name, organisation, email and agreement. No form was submitted.

## Deviations

- Increment 3 and `--download-eez` are not implemented: the published WFS host is outside the task's named `marineregions.org` host. Removed the experimentally configured, known-404 candidate endpoint; no unusable downloader is advertised.
- No edits outside the assigned area except this required task record. No dependencies added, no shared data overwritten, no commits or background jobs started.

## Questions

- May increment 3 use `geo.vliz.be`, the Marine Regions WFS host linked by the official map, within the original 20-request total budget (14 attempts remain in this task)? Recommended: yes; permit only that additional host, cache raw responses under `$MARIS_DATA/raw/`, test with fixtures, and leave the actual download as a command-center job. AGENTS.md §7 says to stop when a new external service is needed; §13 restricts network access to hosts named by the task. The alternative same-host download requires identity fields not supplied in the prompt.

## Next

After host authorization, resume increment 3 only: verify WFS type/fields, implement bounded cached EEZ downloads for BGR/ROU/TUR/GEO/UKR/RUS, add local-response tests and run `make check`. Then record the exact command-center job command for the real download; do not download all EEZ data in-session.

Available now (offline placeholder build):
`MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.context --build`
