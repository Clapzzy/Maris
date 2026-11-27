# 005-preprocess

**Title.** Radar preprocessing: dB ranges, 3 channels, land and coast mask, tiles
**Size.** M
**Status.** merged 05e46b90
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

1. Add fixed-range sigma0-to-RGB conversion and strict scene/input validation; test hand-calculated dB and invalid pixels on a tiny fixture; run `make check`.
2. Add metric coast buffering, raster sea masks, and cached OSM land download/clip CLI; test a fixture polygon and local ZIP without network; run `make check`.
3. Add windowed scene CLI, padded edge tiles, corner CSV, provenance summary and outlined quicklook; test the hand-counted 1500 × 1500 scene end to end; run `make check`.
Use VV−VH in dB with a configurable fixed 0..30 dB range. Invalid pixels are excluded from the sea mask; masked RGB pixels are zero. Edge tiles retain native pixels and pad beyond the scene with zero.
Refuse existing outputs to avoid overwriting data. Keep the long OSM download as a command in Next.

## Receipts

- Increment 1: `make check` exit 2 (31 passed, one fixture arithmetic error: VH −30 dB scales to round(2 × 255 / 27) = 19, not 85). Corrected the hand calculation without changing the scaling.
- Increment 1: `make check` exit 0; 45 passed.
- Increment 2: `make check` exit 2; 47 passed, fixture setup error (pyogrio raw writer requires explicit geometry type). Added the fixture's Polygon type.
- Increment 2: `make check` exit 0; 50 passed. Metric buffer independently checked against WGS84 geodesic points; ZIP/cache/clip tests used local synthetic data only.
- Increment 3: `make check` exit 0; 59 passed in 2.46 s. Actual scene subprocess verifies 1500 × 1500 mask counts, three bright points, eight retained tiles at hand-calculated offsets, exact native pixels/padding, all CSV corners, provenance in rasters/PNGs/CSV/summary, quicklook outline, and overwrite refusal.
- Final `git diff --check` exit 0. Only upstream rasterio/affine/NumPy deprecation warnings remain. No real-data processing or live archive download was run; download CLI exercised with a local cached ZIP. Dependencies installed into the shared venv and pinned in requirements.txt.

## Deviations

- No edits outside the assigned area and this required task record.
- Explicit choices for unspecified details: VV−VH uses unclipped dB scaled over fixed 0..30 dB; edge tiles are zero-padded with sea fraction over the full 640² PNG; CSV corners bound source pixels only, with actual width/height recorded.
- The large synthetic scene uses zero buffer for exact hand-counted mask/tile expectations; a separate rectangle/geodesic fixture verifies the configured 500 m buffer. Preprocessing requires a raster within the configured AOI because land.gpkg is AOI-clipped.

## Questions

None.

## Next

From `/home/jorobg/Coding/Maris-wt/005-preprocess`, command center starts the deferred long download (one GET maximum, raw cache reused; existing land outputs are refused):

```bash
scripts/hk job start preprocess-landmask -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.landmask --download --config /home/jorobg/Coding/Maris-wt/005-preprocess/config.yaml
```

When task 004 supplies a real scene, run `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.preprocess --scene <official-product-name>` as a command-center job for large rasters. No job was started in this session.
