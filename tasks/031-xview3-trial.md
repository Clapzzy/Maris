# 031-xview3-trial

**Title.** xView3 winning model on our Sentinel-1 scenes, compared with CFAR
**Size.** M
**Status.** ready
**Area.** maris/xview3_trial.py, requirements-xview3.txt, tests/test_xview3_trial.py, third_party/ (vendored inference code, untracked if large)
**Secrets.** none

## Goal

Founder's call (28 Nov 12:35): try the xView3 dark-vessel models before YOLO fine-tuning. xView3 (DIU + Global Fishing Watch, 2021–22) trained on ~1,000 Sentinel-1 IW GRD scenes (VV+VH) for exactly our task. Several top solutions published code and weights. If one runs on our scenes on this PC's RTX 3060 Ti (8 GB), it may beat CFAR on small ships and give length estimates and a vessel/non-vessel score.

## Acceptance

- Increment 1 (probe; write findings here): list the top xView3 solutions with public weights reachable without an account (GitHub releases, Zenodo, Hugging Face): at least selimsef/xview3_solution (2nd place; release `weights`, e.g. val_only_TimmUnet_resnet34_77_xview, Apache-2.0) and the 1st place (BloodAxe) solution if its weights are public. For each: licence, weight size, input channels (VV, VH, plus any ancillary bathymetry/wind/land layers the model expects and whether zeros are acceptable), normalisation (e.g. (dB+40)/15), pixel spacing (xView3 used 10 m GRD), tile size, outputs (centre, is_vessel, is_fishing, length), and GPU memory needed. Pick one that runs on 8 GB with only VV+VH (ancillary layers zero or synthesised, documented).
- Increment 2: `python -m maris.xview3_trial --scene SCENE_ID` (own venv `.venv-xview3` or reuse `.venv-yolo`'s torch, gitignored) reads `runs/<scene>/sigma0.tif` in windows only (peak RSS under 4 GB; whole-band reads crashed this machine), applies the model's normalisation, runs tiled GPU inference with overlap, keeps only detections on sea per `runs/<scene>/mask.tif`, and writes `detections_xview3.geojson` (lon/lat points, score, is_vessel, length_m, method `xview3:<model>`) and `detections_xview3.summary.json` (count, seconds, GPU, peak RSS).
- `python -m maris.xview3_trial compare --scene SCENE_ID`: same comparison as maris.yolo_trial compare (reuse its functions; do not copy them): vs CFAR `detect.geojson` within 150 m, vs AIS ≥1 km offshore, plus a 24-crop grid `xview3_compare.png`. Outputs never overwrite (use a --tag).
- Tests with a fake model (no torch in the main suite): windowing, normalisation, tile→geo, sea filter. `make check` green.
- Your sandbox has no GPU: give the exact `scripts/hk job start xview3 --mem 10G -- ...` command for S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 (Burgas Bay, CFAR = 5 ships, 4 AIS) and S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7.

## Decided by the command center

- Vendor only the minimal inference code needed (with its licence file); no training.
- Disk: keep venv + weights under 8 GB (105 GB free).
