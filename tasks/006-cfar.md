# 006-cfar

**Title.** CFAR ship detector with length estimate and quicklook
**Size.** S
**Status.** merged 3d9015fe
**Area.** maris/detect.py, maris/cfar.py, config.yaml (detect keys), tests/test_detect.py, tests/fixtures/detect/
**Secrets.** none

## Goal

The detector the demo is built on (decision D1): classic CFAR, no training, explainable to judges. YOLO later writes the same output.

## Acceptance

- `python -m maris.detect --scene <scene> --method cfar` reads `prep.tif` and `mask.tif` (task 005 contract; read the merged code for exact names) and detects on VV in linear power (undo the dB scaling, or read `sigma0.tif`) with a two-parameter CFAR: background ring mean + k × std, with a guard gap (defaults: guard 5 px, background ring to 15 px, k = 5, all in config), computed efficiently with box filters, not per-pixel loops.
- Connected bright pixels form one candidate; drop candidates under 3 px or outside the sea mask; length = longest axis of the blob × 10 m (state the pixel size used); confidence = peak SNR in dB.
- Writes `detect.geojson` (one point per ship: lon, lat, length_m, confidence, method `cfar`, pixel row/col, chip path), 64 × 64 px image chips as PNG under `chips/`, `detect.summary.json` (count, length histogram, parameters) and `detect.png` (quicklook with red circles).
- Tests: a synthetic sea-clutter image (seeded gamma noise) with 5 planted ships of known size and position, one on land: expect 4 detections at the planted pixels (±1 px), no detection on land, lengths within 1 pixel.

## Approach

1. Add halo-window CFAR with streaming boundary-component merging in `maris/cfar.py`; preserve whole-array statistics, centroids, lengths and confidence. Tiny seeded/hand-planted fixtures compare tiled and untiled results, including seam/corner and long blobs. Run `make check`.
2. Switch `maris/detect.py` to windowed reads and accumulated counts; configure tile size and a bounded GDAL cache. Regress with a large window-recording fake, CLI seam fixture and mask validation beyond the first tile. Audit preprocessing reads and test its bounded quicklook. Run `make check`.
3. Verify bounded memory with a synthetic raster subprocess under an address-space limit, document measured RSS and a full-GRD job command; run `make check`. No real-data long jobs here.
No 006-cfar review/inspection file exists; the supplied live OOM report is the finding of record.

## Receipts

- Fix increment 3: summary regression first failed on missing `peak_memory_mib`; after instrumentation and the memory probe, `make check` exit 0, 554 passed in 23.14 s. A fresh single-threaded subprocess processes 3,073 × 2,049 procedural pixels across 35 windows under a 2 GiB address-space limit, preserves the three independently specified ships (523/523/5 px), and records 152.371 MiB peak RSS in the standalone receipt. Largest read is 542 px per axis. Final `git diff --check` exit 0; all fixtures total 79,034 bytes.

- Fix increment 2: large-raster regression first failed at `mask.read(1)` without a window; preprocessing cache regression first failed at the uncapped GDAL default. After integration `make check` exit 0, 553 passed in 20.33 s. Full CLI runs with 64 px cores; the 40,000 × 30,000 recording fake accepts only 94 px halo reads, validates the 128 MB cache, and stops after several windows; a bad mask in a later tile publishes nothing. Preprocessing reads are all windowed or bounded by quicklook size.

- Fix increment 1: tiled regression first failed (missing tiled API); after implementation `make check` exit 0, 546 passed in 21.12 s. Three seeded-scene tile sizes and hand-planted edge/corner/long-blob cases match whole-array measurements to 1e-8; sea/valid counts exclude halo duplication.

- Increment 1: `make check` exit 0; 158 passed in 5.27 s. Seeded 192 × 192 gamma scene yields exactly four sea ships with expected centroids and lengths; hand-computed ring mean/std, 20 dB confidence, guard exclusion, land exclusion, invalid pixels, tiny blobs and 8-connectivity pass.
- Increment 2: `make check` exit 0; 185 passed in 6.06 s. Actual CLI subprocess verifies four detections, exact native pixel centres and nominal lengths, independently enumerated linear-power ring SNR, histogram, all output provenance, 64 × 64 native RGB chips including edge padding, red circles, unchanged inputs and rerun refusal. Empty scenes, downsampling, configuration validation, misaligned grids, wrong scene/time, nonbinary mask, existing/broken-symlink outputs and interrupted-publication cleanup pass.
- Final `git diff --check` exit 0. Only upstream rasterio/affine/NumPy deprecation warnings remain. No dependencies added, network calls, real-data runs, jobs, commits or pushes. Fixtures remain well below 1 MB; containers are generated only in pytest temporary directories.

## Deviations

- **Fixed — live blocker: full-band VV/mask allocations caused 11 GB RSS and OOM.** Detector now reads 512 × 512 cores with 15 px background halos (at most 542 × 542 samples per band), validates each mask window, and accumulates core-only counts. GDAL cache is capped at configurable 128 MB. Live boundary components retain only area, centroid sums, peak ratio and convex hull; completed fragments are merged before applying the area cutoff. No whole-scene pixel arrays or label rasters are allocated.
- **Fixed — boundary correctness required by the memory fix.** Seeded and hand-specified fixtures compare tiled/untiled centroids, lengths, pixel counts and confidence to 1e-8, including both diagonal corner directions, partial edge tiles, fragments individually below minimum area and blobs spanning several tiles. Floating-point ring sums can differ at roundoff level because integral images restart per tile.
- **Fixed — preprocessing memory audit.** Native reads were already windowed; quicklook RGB and `mask.read(..., out_shape=...)` are bounded to the configured 1000 px maximum, not native full-band arrays. Added an explicit 128 MB GDAL cache cap by reusing `grd.gdal_cache_mb`. This one context-manager change in `maris/preprocess.py` is outside the original area but explicitly authorized by the live-failure request; no preprocessing algorithm/config changes were needed.
- **Fixed — memory observability.** `detect.summary.json` now names the windowed mode/halo and reports process-lifetime peak RSS in MiB (including imports), using the same convention as GRD summaries. The synthetic 35-window probe measured 152.371 MiB RSS under a 2 GiB address-space limit; fixture source is procedural and creates no large data files.
- **Not fixed/verified here — full-GRD measured RSS below 3 GB.** The code fix and bounded-window regressions are complete; the full-scene measurement is deferred to the command-center job below under the long-work rule. Read-only header inspection confirms the affected scene is 28,618 × 21,167, block tiled, with all three inputs and no detector artifacts. The job has a 3,000,000,000-byte address-space cap to protect the session and records RSS in the detector summary.
- No 006-cfar review/inspection file was present; there are no additional supplied findings. Existing CFAR conventions and output/provenance/overwrite contracts remain in force. Synthetic counts are implementation tests, not pitch precision/recall. No dependencies, network calls, real-data processing jobs, commits, pushes or servers; fixture directory remains under 1 MB.

## Questions

None.

## Next

Stop after the third green fix increment. Command center starts the full-GRD memory verification from this worktree (not run in this session):

```bash
scripts/hk job start cfar-detect-windowed -- env MARIS_DATA=/home/jorobg/Coding/Maris/data PYTHONPATH=/home/jorobg/Coding/Maris-wt/006-cfar OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 /usr/bin/prlimit --as=3000000000 -- /home/jorobg/Coding/Maris/.venv/bin/python -B -m maris.detect --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 --method cfar --config /home/jorobg/Coding/Maris-wt/006-cfar/config.yaml
```

Accept the real-data memory check only when the job exits 0 and its `detect.summary.json` reports `peak_memory_mib` below 2861.023 (3 GB decimal), with expected scene provenance. Inspect `detect.png`/chips separately for real-data quality. Existing outputs remain refused; do not delete or overwrite another run's artifacts.
