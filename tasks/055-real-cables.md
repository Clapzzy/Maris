# 055-real-cables

**Title.** Replace the hand-drawn Balchik–Poti placeholder with real Black Sea cable routes (TeleGeography)
**Size.** S
**Status.** open
**Area.** maris/context.py, data_sources/cables.geojson, config.yaml `context:` only, web/ credit line only, app.py credit line only, docs/data-sources.md, tests
**Secrets.** none

## Goal

Founder (Sun 10:25): use real cables so the demo is credible. Today cables.geojson holds one hand-drawn placeholder, and EMODnet's cable layers have nothing in the Black Sea (checked: 4 French SHOM features plus SEA ME WE2-S5). TeleGeography's public Submarine Cable Map GeoJSON (https://www.submarinecablemap.com/api/v3/cable/cable-geo.json, 756 kB, checked 10:28) contains 4 Black Sea systems: KAFOS, Caucasus Cable System, Georgia-Russia and Kardesa.

## Acceptance

- `maris.context` (or its routes fetch) can take TeleGeography as the cable source: keep only features with segments inside the Black Sea bbox (27.4 40.9 41.8 46.7), clipped to it. Properties: name, source "TeleGeography Submarine Cable Map", licence "CC BY-NC-SA 3.0", `approximate: true` (the routes are schematic), `placeholder: false`. Write data_sources/cables.geojson plus the provenance (URL, fetch time, sha256) the same way the pipelines bundle records it. The placeholder is no longer used. Move the old file aside; do not silently delete it.
- Rebuild data/context. context.summary.json names the 4 cables and has no placeholder cables and no missing expected names (add Kardesa to `routes_expected_names` if needed).
- Re-run only the downstream steps that read context (risk, alerts, then `python -m maris.viewmodel`) for A1F4 (S1D_…T042115…), 0FF7 (…T040437…) and 5C77 (S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77) with MARIS_DATA=/home/jorobg/Coding/Maris/data. Detection and matching must not change: prove that detect.geojson and match.geojson sha256 are unchanged. Report a before/after table per scene: low/medium/high counts and, for every medium/high ship, its nearest cable or pipeline and distance.
- Credits on the web page footer and in the Streamlit app: "Cable routes © TeleGeography Submarine Cable Map (CC BY-NC-SA 3.0), schematic". docs/data-sources.md gets the same line, and notes that a commercial product needs a licence.
- Do not change risk weights or thresholds. `make check` green.
