# 006-cfar

**Title.** CFAR ship detector with length estimate and quicklook
**Size.** S
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
