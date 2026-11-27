# 003-sh-fetch

**Title.** Sentinel Hub fetch of calibrated VV/VH for a hotspot at a scene time
**Size.** S
**Status.** merged 1caf634b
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
1. One fixer increment: preserve the server's Process HTTP error body and add a
   regression that fails against the current error handling.
2. Reproduce the 400 with a small request (up to six diagnostic Process POSTs),
   record the body, and add a failing request-contract regression before fixing it.
3. Keep the correction within fetch_s1 and its fixtures/tests; run `make check`.
4. Run the exact requested bbox/time CLI to completion, separately from the
   diagnostic allowance, using immutable `$MARIS_DATA/raw/sh/` caching.
5. Inspect the real TIFF, quicklook and summary; report counts/PU/provenance and
   update each finding, receipts and the exact cache-only rerun command.

## Receipts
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
- FIXED — live HTTP 400: `LINEAR` was not a supported evalscript input unit.
  VV/VH now request `LINEAR_POWER`; sigma0 coefficient, orthorectification,
  scene interval, FLOAT32 output and 2500 px tile limit are unchanged.
- FIXED — hidden server diagnostics: every Process HTTP exception now includes
  the UTF-8 response body (replacement decoding for invalid bytes), without
  caching the failed response. The real 400 fixture verifies this path.
- No review/inspect files exist in this worktree, so there are no additional
  review findings to classify.
- No edits outside the assigned area except this required task log. No config
  or dependency changes were needed.
- User explicitly requested executing the bbox command in-session, overriding
  the general long-job handoff. The up-to-six diagnostic POST allowance is
  separate from the explicitly requested complete 16-tile run.
- NOT FIXED WITH REASON — successful live TIFF contains no valid radar pixels.
  The saved catalogue footprint barely intersects the user-specified bbox. The
  exact command and its server responses have been preserved; neither broadening
  the time range to another acquisition nor overwriting/relabeling the run would
  be an honest fix. Further scene-availability/coverage work needs a separately
  scoped acquisition/bbox/output decision. Stopping under AGENTS.md rule 7
  because the visible result is empty and changing this run would overwrite data.
- RECOVERED — transient HTTP 429 on the full run: cooldown and immutable-cache
  resume completed the command; automatic retry/rate-limit policy is unchanged.
- Earlier TIFF fixtures remain explicitly synthetic; the new 400 body is real.

## Questions
- The exact command succeeded but its raster has zero valid pixels. Should HQ
  verify Sentinel Hub availability for the scene and select a bbox well inside
  its footprint for a separate run? **Recommended: yes; preserve this run and
  its summary, check a tiny covered area first, and use a separate output root
  for any changed bbox/time.** Do not feed this empty raster into the pitch.
  This is not evidence of zero ships. Remaining diagnostic allowance was not
  spent after finding the empty completed output.
- The catalogue also marks this scene `in_ais_window: false`; do not represent it
  as an AIS-covered matching/evaluation scene.

## Next
Review the completed, honest summary before choosing any further paid fetch:

```bash
cat /home/jorobg/Coding/Maris/data/runs/S1D_IW_GRDH_1SDV_20261125T155129_20261125T155154_005626_00ACA7_80F6.SAFE/fetch.summary.json
```

The exact requested command was run to completion (and then confirmed read-only):

```bash
python -m maris.fetch_s1 --scene S1D_IW_GRDH_1SDV_20261125T155129_20261125T155154_005626_00ACA7_80F6.SAFE --bbox 27.9 42.9 28.9 43.6 --time 2026-11-25T15:51:40+00:00
```

Outputs are under the shared `$MARIS_DATA/runs/<scene>/`: `sigma0.tif`,
`fetch.summary.json`, `fetch.png`; raw successful responses are immutable under
`$MARIS_DATA/raw/sh/`. No outputs were overwritten, no services/servers started,
and no commits or pushes made. Config and requirements are unchanged.
