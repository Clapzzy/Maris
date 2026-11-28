# 042-xview3-benchmark

**Title.** Measure our detectors on expert-labelled xView3 validation scenes
**Size.** M
**Status.** ready
**Area.** maris/benchmark.py, tests/test_benchmark.py, tests/fixtures/benchmark/
**Secrets.** none

## Goal
The founder is registering for the xView3-SAR dataset and will place validation scenes and the validation label CSV under `data/train/xview3/` (layout as distributed: one folder per scene id with VV/VH GeoTIFFs in dB plus ancillary rasters; a validation.csv with detect_scene_row/column or lat/lon, vessel_length_m, is_vessel, is_fishing, confidence, distance_from_shore_km). That gives an accuracy number on expert labels, independent of our team's labels.

## Acceptance
- `python -m maris.benchmark ingest --xview3 data/train/xview3 --scene <id>`: converts one xView3 scene into our run-dir contract (runs/xv3_<id>/: sigma0.tif as linear power from the dB rasters, windowed only; a sea mask from the scene's shoreline/bathymetry rasters or our land.gpkg when the scene is inside our AOI; labels/xv3_<id>.geojson in our accuracy format with length_m, split=test, classes from is_vessel/confidence: HIGH/MEDIUM vessel → ship, non-vessel → platform/ignored, LOW → unsure).
- `python -m maris.benchmark run --scene xv3_<id> --methods cfar,xview3,hybrid`: runs each detector (local GPU or CPU for cfar; xview3/hybrid via the existing CLIs; give A5000 commands where a GPU is needed), then maris.accuracy per method; writes `dist/benchmark/xview3.md` with precision, recall, F1 by length class and by distance from shore (<2 km, 2–20 km, >20 km), plus counts and scenes used. Note in the table that xView3 models were trained on xView3 data (their validation split is the fairest available, but not independent of the model family).
- Works before the data exists: test on a tiny synthetic scene in xView3's layout. make check green. Document the exact layout you expect in the task file so the founder can check the download.
