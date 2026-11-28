# 003-sh-fetch

**Title.** Sentinel Hub fetch of calibrated VV/VH for a hotspot at a scene time
**Size.** S
**Status.** merged 5befe09a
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
1. Increment 1: pad the acquisition window by the configured one second; add a
   failing fractional-time request regression, then run `make check`.
2. Increment 2: query/cache CDSE Catalog using the same bbox/window, accept
   converted item ids, refuse no matches before Process, and log matched ids.
   Prove HTTP contract, empty refusal and offline replay; run `make check`.
3. Increment 3: return dataMask, reject empty covered tiles/empty mosaics and
   invalid existing outputs; prove failures on tiny fixtures, run `make check`.
4. Preserve shared raw/run data. Leave the covered-scene live rerun as an exact
   command for the command center, with a fresh output root to avoid overwrite.

## Receipts
- Current increment 3: `make check` — exit 0; 555 passed, 1242 third-party
  deprecation warnings, 21.93 s; no skips or weakened tests. Full output:
  `/home/jorobg/Coding/Maris/.hk/scratch/003-sh-fetch/fixer-increment-3.check.log`.
- Current increment 3: ten regressions — pytest exit 1 before fixes (10 failed);
  mask/empty-data fixes then passed all 121 fetch/scene-id tests (exit 0).
  Red and targeted logs: assigned scratch `fixer-increment-3.{red,targeted}.log`.
- Prepared live command dry preflight — exit 0; saved real S1C scene,
  14.00% scene coverage, grid `[8109,7793]`, 16 tiles, padded window
  `2026-11-24T15:59:31.351190Z/2026-11-24T15:59:58.350122Z`.
  No authentication/network, raw downloads or run outputs. Fixture total
  80,040 bytes, below 1 MB; `git diff --check` — exit 0.
- Current increment 2: three Catalog regressions — exit 1 before fixes;
  `make check` — exit 0, 545 passed (1012 deprecation warnings), 21.45 s.
  Full output: `.hk/scratch/003-sh-fetch/fixer-increment-2.check.log` in main repo.
- Current increment 1: fractional-time regression — exit 1 before the fix;
  `make check` — exit 0, 542 passed (980 existing deprecation warnings), 20.60 s.
Historical receipts (before this fixer session):
- Fixer increment (28 Nov): before fixes,
  `python -B -m pytest -q tests/test_fetch_s1.py::test_http_failure_includes_server_body_without_caching`
  — exit 1 (HTTP error body missing); then
  `python -B -m pytest -q tests/test_fetch_s1.py::test_process_contract`
  — exit 1 (`LINEAR_POWER` missing). Both confirmed red before their fixes.
- Fixer increment: `make check` — exit 0; 242 passed in 10.83 s (763 existing
  NumPy/rasterio/affine deprecation warnings; no skips or weakened tests).
- Live diagnostic 1: 2 x 2 Process request returned HTTP 400 with body
  `{"error":{"status":400,"reason":"Bad Request","message":"Invalid script! No such unit:'LINEAR'","code":"COMMON_EXCEPTION"}}`.
  Saved verbatim in `tests/fixtures/fetch_s1/invalid-units.json`.
- Live diagnostic 2: same 2 x 2 grid with `LINEAR_POWER` returned a validated
  EPSG:4326, 2-band FLOAT32 TIFF (939 bytes); 0.026666667461395264 PU reported;
  cached under `$MARIS_DATA/raw/sh/`. Diagnostic allowance used: 2 of 6 POSTs.

- Exact requested CLI, first attempt: exit 2 after seven successful cached tiles
  and one HTTP 429 (`RATE_LIMIT_EXCEEDED`); server body reached the CLI. After a
  45-second cooldown, the identical CLI completed with exit 0 in 13.044 s,
  reused seven tiles and fetched the remaining nine. No automatic retry code
  or changed bbox/time was introduced.
- Completed `fetch.summary.json`: size `[8109,7793]`, bbox
  `[27.9,42.9,28.9,43.6]`, estimated requests 16, requests made 9, cache hits 7,
  reported PU / PU this successful attempt `245.87949341176412`, complete true,
  valid pixel counts `{"VV":0,"VH":0}`, total pixels `63193437`.
  All 16 cached tile response metadata report `642.836902702954` PU combined
  across the two attempts; the summary correctly accounts for its own attempt.
  Total live Process POSTs this session: 19 = two diagnostics + sixteen successful
  run tiles + one throttled run request. The diagnostic allowance used is 2/6.
- Read every block of the real TIFF: exit 0; two FLOAT32 VV/VH bands, EPSG:4326,
  requested bounds/size, NaN nodata, correct product/acquisition tags, no infinities
  or negative finite values, and independently recounted zero valid pixels.
  Inspected the 800 x 769 transparent quicklook and verified its provenance.
  The catalogue footprint intersects only `0.00009577243216825904` of this bbox
  (0.009577%); this does not by itself establish why even that corner is missing.
- Exact CLI repeated after completion: exit 0, existing identical outputs reused,
  no network requests or writes. `git diff --check` — exit 0. All fixture files
  total 42,828 bytes (under 1 MB).

Previous implementation receipts (before this fixer session):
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
- FIXED — inspection's empty-raster blocker: Process/Catalog now use the same
  scene interval padded by exactly one configured second. The real saved S1C
  OData start is `2026-11-24T15:59:32.351190Z`; inspection's SH datetime is
  `2026-11-24T15:59:32Z`, outside the previous interval. Product/acquisition
  provenance is unchanged. Existing IW/DV/HIGH filters were already correct;
  there was no product-id filter to remove and none was added.
- FIXED — missing Catalog preflight: one CDSE STAC search with matching bbox,
  time window and SDK-confirmed IW/DV/HIGH filters runs before Process. Empty
  matches fail before Process/output creation. Converted item ids are accepted
  and listed in `sentinelhub_catalog_item_ids`; Catalog counts and cached input
  paths are separate from Process/PU counts. Immutable cached search responses
  permit credential-free rebuilding, alongside the Process cache.
- FIXED — silent no-data: Process responses explicitly include dataMask as the
  third band. Only VV/VH are mosaicked, mask=0 becomes NaN, and valid zero
  values remain zero. A fully Catalog-covered tile lacking positive data in
  either band fails; a wholly empty/zero-only mosaic also fails even with
  partial Catalog coverage. No successful run outputs are published; raw
  responses remain available for diagnosis. Existing empty rasters are refused
  read-only rather than accepted as completed runs.
- NOT FIXED WITH REASON — real sea/coast quicklook verification: no live calls
  or paid requests were made in this fixer session. AGENTS.md rule 14 assigns
  the full live rerun to the command center. Next supplies the exact job command
  with a fresh MARIS_DATA; both existing all-empty runs are preserved.
- NOT FIXED WITH REASON — a verbatim recorded Catalog HTTP fixture was not
  available locally. `catalog.json` reconstructs the item id/datetime reported
  by inspection with explicitly synthetic geometry/properties; README states
  this limitation. Request/body, converted ids, fractional-time boundaries,
  empty refusal and offline replay are verified at the mock HTTP boundary.
- Outside code area: only this required task log, check logs under assigned
  scratch, and a fresh data root containing one unmodified real saved scene
  record from `scenes.2026-11-27.json` for the next command. Config change is
  limited to `sentinelhub.time_padding_seconds`; requirements are unchanged.
- Historical HTTP fixes remain: `LINEAR_POWER` and server error bodies are
  preserved, as are existing retry behavior and immutable raw responses.

## Questions
- None required for the code fixes. The S1C rerun scene is marked
  `in_ais_window: false`; use it for fetch/visual validation only, not AIS
  matching or pitch evaluation. A nonempty live result is not yet verified.

## Next
From this worktree, the command center runs the following job (do not run it
inside an agent session). Fresh data root already contains the real scene
record copied from `scenes.2026-11-27.json`; its bbox covers 14.00% of the scene
footprint, above the configured 10% minimum. No output or raw response in the
existing shared runs was changed.

```bash
scripts/hk job start sh-dev2-fixed --env SH_CLIENT_ID,SH_CLIENT_SECRET -- env MARIS_DATA=/home/jorobg/Coding/Maris/data/sh-fetch-003-inspection-fix-1128T085327 python -m maris.fetch_s1 --scene S1C_IW_GRDH_1SDV_20261124T155932_20261124T155957_010481_014F2A_BA35 --bbox 27.9 42.9 28.9 43.6 --time 2026-11-24T15:59:40Z
```

Expect 16 Process tiles plus one Catalog search (excluding OAuth), with the
matched converted SH item id in `fetch.summary.json`. Inspect `sigma0.tif`
positive pixel counts and `fetch.png` for sea and the Varna–Balchik coast. If a
covered tile is empty, the command fails with its immutable cache path and
publishes no outputs; preserve the evidence. Repeating this exact command uses
completed identical outputs read-only, or cached responses after interruption.
