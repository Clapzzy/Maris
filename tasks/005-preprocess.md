# 005-preprocess

**Title.** Radar preprocessing: dB ranges, 3 channels, land and coast mask, tiles
**Size.** M
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
