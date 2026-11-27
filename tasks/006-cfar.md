# 006-cfar

**Title.** CFAR ship detector with length estimate and quicklook
**Size.** S
**Status.** merged 999a4952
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

1. Add configurable linear-VV two-parameter CFAR using summed-area box filters, masked ring statistics and connected blobs in `maris/cfar.py`; add a seeded gamma fixture with five hand-specified ships (one land), independent ring arithmetic, size/connectivity and invalid-pixel tests; run `make check`.
2. Add `maris/detect.py` CLI reading merged `sigma0.tif`, `prep.tif`, `mask.tif`; validate alignment/provenance, write point GeoJSON, padded 64 px chips, red-circle quicklook and honest summary; test CLI outputs, coordinates, confidence, provenance, padding, empty scenes and overwrite refusal; run `make check`.
Use native linear VV from sigma0 (RGB is clipped); 8-connected blobs, geometric centroid, longest side of the minimum rotated pixel-footprint rectangle, and peak 10 log10(VV/ring mean) confidence.
Use the configured 10 m nominal pixel size and state it explicitly; no network, training or real-data job in this session. Stage outputs and refuse existing files.

## Receipts

- Increment 1: `make check` exit 0; 158 passed in 5.27 s. Seeded 192 × 192 gamma scene yields exactly four sea ships with expected centroids and lengths; hand-computed ring mean/std, 20 dB confidence, guard exclusion, land exclusion, invalid pixels, tiny blobs and 8-connectivity pass.
- Increment 2: `make check` exit 0; 185 passed in 6.06 s. Actual CLI subprocess verifies four detections, exact native pixel centres and nominal lengths, independently enumerated linear-power ring SNR, histogram, all output provenance, 64 × 64 native RGB chips including edge padding, red circles, unchanged inputs and rerun refusal. Empty scenes, downsampling, configuration validation, misaligned grids, wrong scene/time, nonbinary mask, existing/broken-symlink outputs and interrupted-publication cleanup pass.
- Final `git diff --check` exit 0. Only upstream rasterio/affine/NumPy deprecation warnings remain. No dependencies added, network calls, real-data runs, jobs, commits or pushes. Fixtures remain well below 1 MB; containers are generated only in pytest temporary directories.

## Deviations

- No edits outside the assigned area and this required task record.
- Clarified unspecified conventions: guard/background values are square radii (11 × 11 excluded guard inside 31 × 31 outer box); ring excludes land and invalid samples, requires 32 valid samples (configurable), and uses population standard deviation. Blobs use 8-connectivity and pixel-footprint centroids; length is the longest side of the minimum rotated pixel-footprint rectangle times the configured nominal 10 m sampling. Confidence is peak 10 log10(VV / local ring mean).
- Full-raster NumPy memory use is explicit in the summary; whole-scene memory and real-data accuracy are unbenchmarked. Synthetic counts validate implementation only and are not pitch precision/recall figures.

## Questions

None.

## Next

Implementation finished; stop after the second green increment. Command center sets `SCENE` to an official product name whose run already contains `sigma0.tif`, `prep.tif` and `mask.tif`, then starts the detector (not run here):

```bash
scripts/hk job start cfar-detect -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.detect --scene "${SCENE:?Set SCENE to an official preprocessed product name}" --method cfar --config /home/jorobg/Coding/Maris-wt/006-cfar/config.yaml
```

Use a hotspot first; outputs are refused if any detector artifact or `chips/` already exists. Real-data quality requires the separate labelled evaluation task; this detector has no trained model.
