# 035-evaluate

**Title.** One command turns returned labels into a slide-ready detector comparison
**Size.** S
**Status.** ready
**Area.** maris/evaluate.py, tests/test_evaluate.py, tests/fixtures/evaluate/
**Secrets.** none

## Goal
Teammates are labelling ships in ArcGIS (task 026 kit). When their files land in `data/labels/incoming/` (zips of shapefiles or GeoJSON from Drive "Returned labels"), we need the accuracy table for the pitch within minutes, for every detector we have.

## Acceptance
- `python -m maris.evaluate --incoming data/labels/incoming [--methods cfar,xview3,hybrid,yolo-ft]`: unzips into a temp dir, runs `maris.labelkit collect` per scene (scene from the kit manifest/filenames), then `maris.accuracy` per scene × method using each method's detection file (detect.geojson for cfar; the tagged xview3/hybrid/yolo outputs: find them by the naming used in tasks 024, 031, 032), never overwriting outputs (tagged output names).
- Writes `dist/evaluation/accuracy.md` (one table: method × precision, recall, F1 overall and by size class, TP/FP/FN, scenes, number of labelled ships, labelled area km²) and `accuracy.json`, plus a short "what this does not show" line (areas labelled, single annotator).
- Prints rejected label features with reasons; missing method outputs are listed, not fatal.
- Tests on fixtures with hand-counted expectations. make check green.
