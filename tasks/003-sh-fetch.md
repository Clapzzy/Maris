# 003-sh-fetch

**Title.** Sentinel Hub fetch of calibrated VV/VH for a hotspot at a scene time
**Size.** S
**Status.** ready
**Area.** maris/fetch_s1.py, config.yaml (sentinelhub keys), requirements.txt, tests/test_fetch_s1.py, tests/fixtures/fetch_s1/
**Secrets.** SH_CLIENT_ID, SH_CLIENT_SECRET

## Goal

The fastest route to a real scene for the Sat 09:00 gate: ask Sentinel Hub on CDSE for a hotspot box already calibrated and orthorectified, at 10 m.

## Acceptance

- `python -m maris.fetch_s1 --scene <product name> --hotspot bg_ro_coast` (or `--bbox W S E N --time ISO`) uses the Process API on CDSE (`https://sh.dataspace.copernicus.eu`, token from `https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token`, client credentials from the environment), collection Sentinel-1 IW GRD, the acquisition window of that scene only, backscatter coefficient sigma0, orthorectified, VV and VH as FLOAT32 linear values, at 10 m in EPSG:4326 (resolution in degrees from 10 m at the box's latitude).
- Large boxes are split into requests of at most 2500 × 2500 px and mosaicked; writes `$MARIS_DATA/runs/<scene>/sigma0.tif` (2 bands VV, VH, nodata NaN; the contract task 005 reads), `fetch.summary.json` (requests made, processing units reported in response headers if present, bbox, size) and `fetch.png` quicklook. Responses are cached under `$MARIS_DATA/raw/sh/` by request hash so a rerun costs nothing.
- Budget per run: at most 40 requests; print the estimated request count before sending and stop if it is over the budget unless `--force`.
- Tests mock the HTTP layer with a recorded small TIFF response; the split and mosaic geometry is checked by hand.
- After merge the command center runs it live on the first hotspot pass inside the AIS window from `scenes.json`.

## Approach

## Receipts

## Deviations

## Questions

## Next
