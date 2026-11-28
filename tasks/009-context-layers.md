# 009-context-layers

**Title.** Context layers: cables, pipelines, EEZs, ports, zones, ignore list
**Size.** M
**Status.** merged 3e9fa593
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
3. Approved increment 3: fetch only AOI-filtered Marine Regions EEZs for BGR/ROU/UKR/RUS/GEO/TUR from geo.vliz.be, cache raw responses, clip and simplify under 1 MB with licence/attribution; test hand-calculated fixture geometry and offline build, run `make check` and finish.
All builds validate inputs before replacing generated outputs; incoming researcher files replace placeholders for their layer.

## Receipts

- Increment 3, final `make check` → exit 0: **704 passed**, 1,384 existing dependency deprecation warnings, 38.90 s. Includes hand-calculated EEZ clipping/hole/area/simplification fixtures, request/cache/overwrite/truncation/size checks, six-state offline CLI build with metadata, and app map integration. Stopped implementation after this green check.
- Increment 3, second `make check` → exit 2: 127 passed, then the offline map test still expected the old `EEZs [no cached features]` legend. Update it to require the populated `EEZs` layer.
- Increment 3, first `make check` → exit 2: 123 passed, then the app fallback test still expected the replaced EEZ placeholder to be empty. The app also marked every fallback input as a placeholder. Mechanically remove that unconditional flag and require six real, attributed, approximate EEZs in the integration assertion.
- Increment 1: `make check` → exit 0, 53 passed (five-format fixtures, schemas, provenance, geometry validation; existing AIS tests green).
- Increment 2: `make check` → exit 0, 56 passed (build CLI, exact placeholder counts and coordinates, PNG/summary, incoming replacement, failed-build preservation).
- Final verification after removing the invalid candidate endpoint: `make check` → exit 0, 56 passed in 1.29 s. Increment 3 remains pending; this is a recheck of increments 1–2.
- EEZ access investigation: six requests/attempts total, all to `www.marineregions.org` (including one failed web-tool capabilities attempt); zero requests to other hosts, zero full dataset downloads. `/geoserver/MarineRegions/wfs` returned 404. The official map at https://www.marineregions.org/eezmapper.php names `https://geo.vliz.be/geoserver/` for its layers. https://www.marineregions.org/download_file.php?name=World_EEZ_v12_20231025_gpkg.zip returned an HTML form requiring name, organisation, email and agreement. No form was submitted.

- Increment 3 data receipt: the AOI-filtered WFS query returned exactly six features; raw response is cached under `/home/jorobg/Coding/Maris/data/raw/context/` (17,812,843 bytes). `data_sources/eez.geojson` is 264,474 bytes, all `data_sources/` files total 274,265 bytes, and all fixtures remain under 1 MB. Each EEZ includes CC BY 4.0, Flanders Marine Institute attribution, exact request URL, raw SHA256, clipping/simplification metadata and original country/name/claim fields. `--build` is offline; `--download-eez` makes one request for an uncached query, caches raw data, and refuses differing existing staged files.
- Increment 3 network receipt: four requests/attempts in this session (two failed web-tool opens, one successful WFS schema request, one successful AOI-filtered WFS GetFeature request), plus the six prior attempts = ten total against the task budget of twenty. Only `geo.vliz.be` and `www.marineregions.org` were contacted; no global dataset download or identity form submission.

## Deviations

- Mechanical integration outside the assigned area: removed `or fallback` from the placeholder flag in `maris/app_data.py`, since the bundled EEZ layer is now real; updated two assertions in `tests/test_app_data.py` to require the six real, attributed, approximate features and populated EEZ map layer. Existing explicit placeholders retain their labels.
- No dependencies added, no shared context outputs overwritten, no commits, servers or background jobs started. Only increment 3 was implemented in this session.

## Questions

- None outstanding. The current prompt explicitly authorized `geo.vliz.be` and the real EEZ replacement, resolving the previous host question. Marine Regions' overlapping Ukraine/Russia claim is preserved in the source name, boundary type and sovereign ISO3 list.

## Next

The final check is green. The command center can publish the offline context artifacts with:
`MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.context --build`

No further download is required. The committed source replacement is `data_sources/eez.geojson`; researcher files in `context/incoming/eez/` continue to take precedence. The command center handles committing through `hk`.
