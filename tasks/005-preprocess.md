# 005-preprocess

**Title.** Radar preprocessing: dB ranges, 3 channels, land and coast mask, tiles
**Size.** M
**Status.** merged fda1f14b
**Area.** maris/preprocess.py, maris/landmask.py, config.yaml (preprocess keys), requirements.txt, tests/test_preprocess.py, tests/fixtures/preprocess/
**Secrets.** none

## Goal

Every detector (CFAR tonight, YOLO tomorrow) and the labellers need the same prepared image: fixed dB ranges so all scenes look alike, sea only, cut into tiles.

## Acceptance

- Input contract: `$MARIS_DATA/runs/<scene>/sigma0.tif`, 2 bands (VV, VH) of linear sigma0, float32, EPSG:4326, nodata NaN. (Task 003 and 004 will write this; build against a synthetic fixture.)
- `python -m maris.preprocess --scene <scene>` writes `prep.tif` (3 bands uint8: VV clipped −25..0 dB, VH clipped −32..−5 dB, VV−VH scaled; fixed ranges from config, never per-image), `mask.tif` (1 = sea to keep), `tiles/` (640 × 640 PNG, 64 px overlap, no resampling) with `tiles.csv` (tile name, pixel offsets, lon/lat of its corners, sea fraction; tiles with under 5% sea are skipped), `preprocess.summary.json` and `preprocess.png` (a downsampled quicklook with the mask outline).
- Land mask: land polygons buffered by 500 m (config), from `$MARIS_DATA/context/land.gpkg`. `python -m maris.landmask --download` fetches OpenStreetMap land polygons (osmdata.openstreetmap.de, split, WGS84), clips them to the AOI and writes `land.gpkg`; it is a long download, so put the exact command in Next instead of running it. Tests use a small fixture polygon.
- Tests on a synthetic 1500 × 1500 scene with a known land block and three bright points: expected dB values, mask, tile count and offsets computed by hand.

## Approach

Fix pass (28 Nov):
1. Replace scene containment with intersection; rasterize AOI per window, retain native scene grid, and report pixel-centre AOI coverage separately from land/invalid counts. Tiny half-outside fixture proves mask, RGB, tiles, summary and empty-intersection refusal; `make check`.
2. Make quicklook reads explicitly windowed with bounded sampling; a reader guard rejects any unwindowed or oversized read and checks nearest-neighbour output against hand-selected pixels; `make check`.
No review/inspection finding files are present. Do not run the large live scene in this session; record its exact command under Next.

## Receipts

- Fix increment 1: new partial-AOI regression failed before the fix with the reported containment error (pytest exit 1).
- Fix increment 1: first `make check` exit 2 (457 passed; returned intersection tuple differed from its serialized JSON list). Fixed the summary to return a list; edge-touch fixture uses the exact affine-derived scene edge.
- Fix increment 1: `make check` exit 0; 658 passed in 33.28 s. Half-outside scene, mask/RGB/tiles, 50% AOI coverage, native grid and disjoint/edge-touch refusal checked. Log: `/tmp/005-preprocess-increment1-check.log`.
- Fix increment 2: new read guard failed before the fix at the unwindowed quicklook read (pytest exit 1).
- Fix increment 2: `make check` exit 0; 661 passed in 32.61 s. All preprocessing reads require windows no larger than the configured tile, including quicklook; hand-selected nearest pixels and mask outlines checked at three preview sizes. Log: `/tmp/005-preprocess-increment2-check.log`.
- Fix pass: `git diff --check` exit 0. No large scene processing, download or command-center job was started. Existing upstream deprecation warnings remain.

- Increment 1: `make check` exit 2 (31 passed, one fixture arithmetic error: VH −30 dB scales to round(2 × 255 / 27) = 19, not 85). Corrected the hand calculation without changing the scaling.
- Increment 1: `make check` exit 0; 45 passed.
- Increment 2: `make check` exit 2; 47 passed, fixture setup error (pyogrio raw writer requires explicit geometry type). Added the fixture's Polygon type.
- Increment 2: `make check` exit 0; 50 passed. Metric buffer independently checked against WGS84 geodesic points; ZIP/cache/clip tests used local synthetic data only.
- Increment 3: `make check` exit 0; 59 passed in 2.46 s. Actual scene subprocess verifies 1500 × 1500 mask counts, three bright points, eight retained tiles at hand-calculated offsets, exact native pixels/padding, all CSV corners, provenance in rasters/PNGs/CSV/summary, quicklook outline, and overwrite refusal.
- Final `git diff --check` exit 0. Only upstream rasterio/affine/NumPy deprecation warnings remain. No real-data processing or live archive download was run; download CLI exercised with a local cached ZIP. Dependencies installed into the shared venv and pinned in requirements.txt.

## Deviations

- Live blocker — **fixed**: full scenes may extend outside the AOI. Empty geometric intersections are refused before outputs; otherwise the native scene grid is preserved, outside-AOI mask/RGB values are zero, and only AOI sea pixels contribute to tile sea fractions. The regression scene is half outside the AOI.
- Coverage reporting — **fixed**: summary adds `aoi_bbox`, `intersection_bbox`, `aoi_covered_fraction`, `aoi_pixels` and `outside_aoi_pixels`. Coverage is the fraction of all scene pixel centres inside the AOI (including land/nodata); land/coast counts include only AOI pixels, while valid/invalid counts still cover the full scene.
- Windowed reads — **fixed**: quicklooks now read bounded native windows and select globally aligned nearest pixels. Main sigma0 reads and tile reads stay bounded; GDAL cache remains capped. `detect.py` was not edited.
- No review or inspection finding files exist; no additional blocker/major findings were available. Two fix increments used; the third was unnecessary.
- No edits outside the assigned area and this required task record.
- Explicit choices for unspecified details: VV−VH uses unclipped dB scaled over fixed 0..30 dB; edge tiles are zero-padded with sea fraction over the full 640² PNG; CSV corners bound source pixels only, with actual width/height recorded.
- The large synthetic scene uses zero buffer for exact hand-counted mask/tile expectations; a separate rectangle/geodesic fixture verifies the configured 500 m buffer. The former scene-containment restriction is superseded by AOI intersection masking.

## Questions

None.

## Next

From `/home/jorobg/Coding/Maris-wt/005-preprocess`, command center starts the deferred full-scene rerun. `context/land.gpkg` already exists; the scene directory currently contains only `sigma0.tif` and GRD outputs, so no preprocessing output needs removing:

```bash
scripts/hk job start preprocess-a1f4-aoi -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.preprocess --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --config /home/jorobg/Coding/Maris-wt/005-preprocess/config.yaml
```

Inspect `preprocess.summary.json` for `aoi_covered_fraction` and separate outside-AOI/land/sea counts, then view `preprocess.png`. No job was started in this session; preprocessing still refuses existing outputs.
