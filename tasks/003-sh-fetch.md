# 003-sh-fetch

**Title.** Sentinel Hub fetch of calibrated VV/VH for a hotspot at a scene time
**Size.** S
**Status.** fix: live HTTP 400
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
1. Increment 1: implement scene/time validation, CDSE sigma0 FLOAT32 VV/VH requests,
   the latitude-based 10 m grid, aligned <=2500 px splits, cached HTTP and SDK auth.
2. Test payloads and recorded tiny TIFFs offline; hand-check split bounds, pixel
   offsets, request hashes, cache reuse and the 40-request preflight; run `make check`.
3. Increment 2: stream tiles into the EPSG:4326 mosaic; add provenance, summary,
   small fixed-range quicklook and CLI with safe output publication.
4. Test the full CLI against mocked HTTP, exact mosaic pixels/nodata/georeferencing,
   cache-only reruns, failures and overwrite protection; run `make check`.
5. Leave the exact catalogue-selected Wed 25 Nov S1D/orbit-160 command for HQ;
   do not make live credentialed or processing-unit requests in this session.

## Receipts
- Increment 1: `make check` — exit 0; 144 passed in 3.79 s.
  Offline mocked HTTP TIFF, SDK-free cache replay, exact request payload,
  hand-computed tile bounds, 2500 px edge splits, 10 m latitude conversion,
  acquisition validation and budget refusal.
- Increment 2: `make check` — exit 0; 165 passed in 4.07 s.
  Exact 4 x 4 VV/VH mosaic values, EPSG:4326 transform, NaN nodata, zero-value
  preservation, TIFF/PNG provenance, summary/PU accounting, bounded quicklook,
  explicit bbox/time CLI, unchanged-output rerun, cache-only rebuild, interrupted
  fetch recovery, overwrite refusal and credential-error redaction.
- Targeted final fetch tests: `python -B -m pytest -q -x tests/test_fetch_s1.py`
  — exit 0; 40 passed. Both `make check` runs reported only third-party
  rasterio/affine and NumPy deprecation warnings; tests were not skipped/weakened.
- All `tests/fixtures/` files total 33,753 bytes. No live Process/OAuth calls,
  downloads, servers, commits or pushes. Full hotspot preflight: 18,542 x 35,623
  pixels, 120 Process requests, rejected without `--force` before authentication.

## Deviations
- No edits outside the assigned area except this required task log.
- HTTP TIFF recordings are explicitly synthetic, with hand-assigned pixels and
  georeferencing, stored as small base64 JSON fixtures; no paid recording was made.

## Questions
- None blocking. The requested Wed 25 Nov S1D orbit-160 pass has three catalogue
  slices intersecting bg_ro_coast, all marked `in_ais_window: false`. Use the
  central slice (17:51:29 Sofia) for fetch development as explicitly requested;
  do not represent it as an AIS-covered matching/evaluation scene.

## Next
After merge, from `/home/jorobg/Coding/Maris`, command center starts the long job:

```bash
scripts/hk job start sh-fetch-dev --env SH_CLIENT_ID,SH_CLIENT_SECRET -- python -m maris.fetch_s1 --scene S1D_IW_GRDH_1SDV_20261125T155129_20261125T155154_005626_00ACA7_80F6.SAFE --hotspot bg_ro_coast --force
```

`--force` explicitly allows the full hotspot's 120 requests beyond the default
40-request cap. The uncompressed 2-band mosaic is approximately 5.28 GB; writes
are tiled/compressed and streamed one request at a time. This live command was
not run; its fetch/CLI behavior was verified on the offline fixture. Identical
complete reruns are read-only; failed runs keep immutable cached responses and
publish no final files. Outputs: `sigma0.tif`, `fetch.summary.json`, `fetch.png`.
