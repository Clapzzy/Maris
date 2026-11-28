# 032-xview3-detector

**Title.** xView3 as a pipeline detector (single model or ensemble), runnable locally or on the A5000
**Size.** M
**Status.** ready (start after fix 006 merges: both touch maris/detect.py)
**Area.** maris/detect.py (method xview3 only), maris/xview3_trial.py, config.yaml (xview3 keys), tests/test_xview3*.py, scripts/a5000.sh
**Secrets.** none

## Goal

Evidence so far (tasks/006-cfar.inspect.md): on Burgas Bay (A1F4) xView3 r34 finds the same 5 ships as CFAR with better positions (AIS 4/4 vs 3/4); on the western shelf (0FF7) xView3 gives 53 plausible targets where CFAR gives 169 (mostly speckle) and fine-tuned YOLO 4,340. xView3 is the lead detector candidate. Make it a first-class pipeline option so the demo can switch to it, and support the full xView3 2nd-place ensemble on a bigger GPU.

## Acceptance

- `python -m maris.detect --scene S --method xview3 [--ensemble r34|full]` writes the standard `detect.geojson` / `detect.summary.json` contract (same schema as CFAR, `method: "xview3:<models>"`, plus `score`, `is_vessel`, `length_m`), reusing maris.xview3_trial's windowed inference and sea filter (do not duplicate it). Outputs refuse overwrite as today; `maris.run --method xview3` works end to end (match, risk, alerts, app unchanged).
- Ensemble: download the other public weights from the same selimsef/xview3_solution GitHub release (record names, sizes, sha256 in config and the task file), average per-pixel heatmaps as the original solution does (cite its inference code), keep total weights under 3 GB. `--ensemble r34` stays the default (fits an 8 GB GPU).
- `scripts/a5000.sh SCENE [--ensemble full]`: rsync code + the scene's `sigma0.tif` and `mask.tif` to `a5000:maris/data/runs/<scene>/` (ssh host alias `a5000`, user gorobg, venv at `~/maris/venv` with torch 2.9.1+cu128 already installed, uv at `~/maris/bin/uv`), run detect there on a chosen GPU (`CUDA_VISIBLE_DEVICES`), copy back `detect.*` and delete the remote scene files afterwards (server has ~15 GB free). Both A5000s currently have ~18 GB held by another user's process: choose batch/tile sizes that fit in 5 GB unless `--gpu-mem` says more; never touch other users' processes.
- Tests with a fake model and fake ssh (no torch in the main suite). `make check` green.

## Decided by the command center

- CFAR stays the default method until the labelled test set decides.
