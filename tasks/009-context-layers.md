# 009-context-layers

**Title.** Context layers: cables, pipelines, EEZs, ports, zones, ignore list
**Size.** M
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
