# 024-yolo-trial

**Title.** YOLO trial: pretrained SAR-ship weights on the golden scene, on this PC's GPU, compared with CFAR and AIS
**Size.** M
**Status.** ready
**Area.** maris/yolo_trial.py, requirements-yolo.txt, tests/test_yolo_trial.py, .venv-yolo (untracked)
**Secrets.** none

## Goal

Founder's call (28 Nov 11:00): before choosing the detector (Sat 12:00 gate, YOLO only if it clearly beats CFAR), try YOLO on this PC. Find the best publicly downloadable pretrained SAR ship-detection weights, run them on the golden Sentinel-1 scene, and produce numbers and pictures that let the command center compare them with CFAR. Speed matters more than polish: a first result within about 45 minutes.

## Acceptance

- Increment 1 (probe, write findings into this file under Approach): candidate pretrained weights for SAR ship detection, YOLO family preferred (ultralytics-loadable .pt), ranked by domain match to Sentinel-1 IW GRD (10 m pixels, VV/VH): xView3-SAR (Sentinel-1 GRD), SAR-Ship-Dataset (Gaofen-3 + Sentinel-1), SSDD, HRSID, LS-SSDD-v1.0 (Sentinel-1, large scenes). For each: URL, licence, training data, input format expected (dB? 8-bit? which polarisation, which pixel spacing), file size. Download only from GitHub releases, Hugging Face, Zenodo or the dataset authors' pages. Pick one (two at most).
- Separate environment: `.venv-yolo` (gitignored) with CUDA torch + ultralytics, pinned in `requirements-yolo.txt`. Do not add torch to the main .venv or to `make check`. GPU: RTX 3060 Ti 8 GB (CUDA available via nvidia-smi).
- `python -m maris.yolo_trial --scene SCENE_ID --weights PATH` (run with .venv-yolo): reads `$MARIS_DATA/runs/<scene>/sigma0.tif` **in windows only** (never a whole band; peak RSS under 4 GB; the machine OOM-crashed at 01:15 on a whole-band read), converts each tile to the input format the weights were trained on (document the conversion), skips tiles that are all land per `$MARIS_DATA/context/land.gpkg` or the existing sea mask, runs inference on GPU with tile overlap and cross-tile NMS, and writes `runs/<scene>/detections_yolo.geojson` (points in lon/lat, confidence, bbox length in metres, same property names as CFAR's detections.geojson where they exist, `method: "yolo:<weights name>"`) and `detections_yolo.summary.json` (count, confidence histogram, tiles processed, seconds, GPU name, peak RSS).
- `python -m maris.yolo_trial compare --scene SCENE_ID`: compares `detections_yolo.geojson` with CFAR `detections.geojson` (if present) and with the AIS positions at scene time (`ais_lookup` output if present): counts, CFAR∩YOLO within 150 m, YOLO-only, CFAR-only, and recall against AIS ships within the scene footprint and at least 1 km from the coast (overall and for AIS length ≥ 50 m). Writes `yolo_compare.summary.json` and `yolo_compare.png`: a grid of 24 crops (sigma0 in dB, 1 km boxes), labelled YOLO-only / CFAR-only / both / AIS-missed, for the inspector to look at.
- Tests on a tiny synthetic raster with a fake model (no torch needed in the main suite): windowed reading, tile→geo coordinates, cross-tile NMS, compare counts. `make check` green.

## From the build plan

Detector decision rule: YOLO only if it clearly beats CFAR on our test set. Hand labels do not exist yet; AIS-at-scene recall for large ships is the reference available today.

## Decided by the command center

- Golden scene: S1C_IW_GRDH_1SDV_20261128T042050_20261128T042115_010532_0150E8_2931 (28 Nov 06:20 Sofia, Varna–Balchik, inside the AIS log). Its sigma0.tif is being produced now by job grd-gold; if it is not there yet, develop on S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 (sigma0.tif present, no AIS).
- Do not run CFAR or the pipeline steps yourself; do not modify maris/detect.py (another session is making it tiled). Integration as `detect --method yolo` comes later if YOLO wins.
- Disk: 35 GB free; keep weights and the venv under 8 GB total.
- Stop after inference + compare work on one scene; no training in this task.
