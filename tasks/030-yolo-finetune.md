# 030-yolo-finetune

**Title.** Fine-tune YOLO on public Sentinel-1 ship labels, on this PC's GPU
**Size.** M
**Status.** merged 75f7c8a0
**Area.** maris/yolo_train.py, requirements-yolo.txt, tests/test_yolo_train.py, data/train/ (untracked)
**Secrets.** none

## Goal

Founder wants YOLO to get a fair chance. Trial 024: the pretrained MeWan YOLOv8n (mixed-SAR training) finds the 3 large ships on S1C_..._A1F4 Burgas Bay but misses both small ones that CFAR finds (tasks/006-cfar.inspect.md). The likely fix is fine-tuning on Sentinel-1 IW GRD ship labels. Our own hand labels (task 026) are the held-out TEST set and must never be used for training.

## Acceptance

- Increment 1 (data): find a public Sentinel-1 ship-detection dataset downloadable without registration from GitHub, Zenodo, Hugging Face or the authors' pages: LS-SSDD-v1.0 (Sentinel-1, 15 large scenes, ~6k ships), SAR-Ship-Dataset (Gaofen-3 + Sentinel-1), SSDD, or xView3-SAR if reachable without an account. Record URL, licence, size, image format and stretch, label format, which images are Sentinel-1. Download the best one (< 10 GB) to `data/train/<name>/`. Write the findings into this file.
- Increment 2 (code): `python -m maris.yolo_train prepare` converts it to an ultralytics dataset (640 px tiles, grayscale 3-channel) using the SAME radiometric rendering as `maris.yolo_trial` (VV 10*log10 clipped [-25,0] dB → uint8) when the source is calibrated sigma0; if the source is already 8-bit, document the mismatch and add a histogram-matching option. `python -m maris.yolo_train train --model yolov8s.pt|<MeWan best.pt> --epochs N` writes `data/models/yolo_ft/<run>/best.pt` and a summary (mAP50 on the dataset's own val split, epochs, minutes, GPU). Must run inside 8 GB VRAM (RTX 3060 Ti): batch and imgsz chosen accordingly; optional `--device` for a larger GPU later.
- Tests with a tiny synthetic dataset and a fake trainer (no torch in the main suite). `make check` green.
- Your sandbox has no GPU: give the command center the exact `scripts/hk job start yolo-ft --mem 10G -- ...` commands for prepare and a first 30-minute training run.

## Decided by the command center

- Never train on data/labels/ or dist/labelkit/ (held-out test set).
- Keep everything in `.venv-yolo` (024 worktree pattern); do not add torch to the main .venv.

## Approach

1. Inspect public LS-SSDD/SAR dataset sources; select an anonymous download under 10 GB and record provenance, licence, sensor, stretch and split.
2. Increment 1: add dataset acquisition/inspection support and a tiny metadata fixture; download only if short, otherwise leave the exact bounded job command. Run `make check`.
3. Increment 2: implement `prepare`, preserved source splits, 640 px grayscale tiles, sigma0 rendering reuse and optional histogram matching; prove boxes, split isolation and rendering on a hand-calculated fixture. Run `make check`.
4. Increment 3: implement lazy isolated training adapter, conservative GPU settings, validation/provenance summary and fake-trainer tests; supply exact prepare and 30-minute job commands. Run `make check` and stop.

## Receipts

- Increment 1: `make check` → **exit 0**, 968 passed (52.18 s); includes 4 new inventory/extraction/split/held-out protection tests. Download checksum verified; extracted inventory saved to shared data.
- Increment 2 first `make check` → **exit 2**, 948 passed then float64 TIFF/uint8 rejection surfaced Pillow's unsupported-format exception. Fixed the TIFF reader to validate dtype explicitly with rasterio; test expectation unchanged. Receipt: `/tmp/030-increment2-check.log`.
- Increment 2 second `make check` → **exit 2**, 949 passed then histogram fixture detected linear interpolation instead of the specified discrete inverse CDF. Changed matching to choose the first target level reaching each quantile (hand fixture unchanged); targeted tests **9 passed**, exit 0. Receipt: `/tmp/030-increment2-check-rerun.log` and `/tmp/030-increment2-targeted.log`.
- Increment 2 final `make check` → **exit 0**, 973 passed (66.48 s). Receipt: `/tmp/030-increment2-check-final.log`. Includes hand-calculated tile labels, RGB/edge padding, negative chips, fixed VV sigma0/nodata, histogram matching and CLI/no-overwrite checks.
- Increment 3 targeted tests: **20 passed**, exit 0 (1.13 s), fake trainer and fake CUDA/Ultralytics only; real adapter rejects the main interpreter before importing torch. Both job scripts pass `bash -n`; prepare/train CLI help and `git diff --check` pass. Receipt: `/tmp/030-increment3-targeted-final.log`.
- Increment 3 final `make check` → **exit 0**, **984 passed**, 2,677 existing/deprecation warnings (56.09 s). Receipt: `/tmp/030-increment3-check.log`. All 3 increments complete; no further implementation increments, commits, pushes, servers or GPU jobs started.

## Implementation and GPU handoff

- `prepare` defaults to the downloaded source and `prepared-vv/`, preserving the mirror's train/valid/test split and selecting only VV. Images are tiled/padded to 640 px, RGB with identical channels, without rescaling geometry. Empty label files stay as backgrounds; source rounding overshoot ≤0.00001 is clipped and counted (observed maximum 0.000005), larger errors rejected. `manifest.json` records source images/labels, their hashes, parent scene numbers and tile windows. `dataset.yaml` contains only local paths/names, no upstream download hook.
- `--radiometry sigma0` requires bounded single-band float VV power and reuses `yolo_trial.render_tile` with config ranges checked equal. Default uint8 retains its unknown stretch. Optional `--histogram-reference /absolute/path/under/data/train/reference.json` takes `{"counts": [256 nonnegative histogram counts]}` from **training-only or unlabelled VV rendered using the fixed trial dB mapping**; never use Maris held-out scenes/labels. Matching uses a fixed discrete inverse-CDF target for every split; reference path/hash is recorded. Baseline job uses passthrough, not an invented reference histogram.
- Training accepts a **local** `yolov8s.pt` or MeWan `.pt`; never downloads weights. Main environment remains unchanged. Real adapter requires interpreter prefix `.venv-yolo`, disables sync/integrations/auto-install, supplies a bundled local fallback font, requires an explicit CUDA index, and caps the torch allocator to 7 GiB. Defaults: batch 2, imgsz 640, workers 0, RAM cache off, AMP off (avoids a probe checkpoint download), grayscale colour jitter off. Config/CLI can change batch/device for another GPU. Epoch callback enforces requested N even though Ultralytics time mode otherwise overrides it.
- Output: `data/models/yolo_ft/<run>/best.pt`, `train.summary.json` plus native `fit/` logs/weights. Summary explicitly revalidates the saved **best** checkpoint on `split=val`, includes mAP50, actual/requested epochs, training/total minutes, GPU/VRAM, model/dataset/manifest hashes, source/rendering provenance and validation manifest filter. Failures get `train.failure.json`; existing run/data outputs are refused. Prepared YAML/layout/manifest are checked before training so added files or held-out paths cannot silently enter a split.
- No real prepare sweep, CUDA test or training started in-session. 8 GiB fit is a conservative configuration and allocator cap, **not a measured GPU receipt**. The 30-minute time budget is soft: epoch completion/setup/final validation add time. Unknown checkpoint pretraining and shared parent scenes further limit validation claims; this task produces no Maris test accuracy.

## Dataset findings (increment 1)

- Selected anonymous [Hugging Face LS_SSDD_small_single mirror](https://huggingface.co/datasets/MyAuroralPlace/LS_SSDD_small_single/tree/5478a3f287fdee0ca80897931af2af9a614d26bf). Direct archive: `https://huggingface.co/datasets/MyAuroralPlace/LS_SSDD_small_single/resolve/5478a3f287fdee0ca80897931af2af9a614d26bf/LS_SSDD_small_single.zip`.
- Downloaded **365,618,696 bytes** in 7.5 seconds to shared `data/train/ls_ssdd_small_single/LS_SSDD_small_single.zip`; SHA-256 `92d7582b2f3c50b1f6df2950f5bb1b39598abe696a5ff6ca3f2d02db4e192a36` matches the Hugging Face LFS digest. Images/labels extracted to `source/`; helpers and serialized caches excluded. Inspection receipt: `source.summary.json`.
- Licence: archive `data.yaml` declares **CC BY 4.0**; [original authors' repository](https://github.com/TianwenZhang0825/LS-SSDD-v1.0-OPEN) has **Apache-2.0**. Mirror attribution metadata names a different Roboflow project from the archive helper; its lineage/licence declaration is not independently authenticated. Retain upstream attribution and mirror revision; do not claim this is the full official release.
- All selected filenames end `_VV`; companion `_VH` images are excluded. Per the [authors' paper](https://www.mdpi.com/2072-4292/12/18/2997), LS-SSDD uses Sentinel-1 IW GRD. Mirror images inspected are 640×640 grayscale `L` JPEG, uint8 (0–255), with **undocumented radiometric stretch**, not calibrated sigma0. Labels are YOLO normalized `class cx cy width height`, class 0=ship.
- Mirror counts: 4,466 total images (VV+VH); selected VV **1,563 train / 447 validation / 223 test**. No identical VV chip ID crosses splits. All 15 parent-scene numbers occur in every split: preserve the mirror's own validation split but report that it is **not scene-independent**. Product names, dates and georeferencing are unavailable; never invent them.
- This is a smaller derivative, not the full 9,000-chip release; selected VV chips contain 6,200 labelled boxes and **no pure-background chips**. It is suitable for a bounded exploratory fine-tune; only Maris task-026 held-out evaluation can substantiate a Black Sea improvement. No pitch precision/recall is produced here.
- Rejected the other anonymous [sunyue123/lsssdd mirror](https://huggingface.co/datasets/sunyue123/lsssdd): archive directory inspection found only scenes 11–15 (official test portion), unsuitable as a full training source. The original author repository currently links an external radar data portal rather than a direct archive. No account, external credential or paid service used.

## Deviations

Mechanical edits outside area: `config.yaml` gains `yolo_train` rendering, tiling, rounding tolerance and conservative training defaults; added `tests/fixtures/yolo_train/{cases.json,README.md}` (hand calculations, no binary data). Scratch holds two handoff scripts. Dataset is the anonymously reachable LS-SSDD derivative described above, with no pure-background chips; not the full official release. No dependency versions changed or packages installed; existing isolated requirements suffice.

## Questions

None blocking. Recommendation: run the two jobs below in sequence on the GPU host, inspect dataset/VRAM receipts, then evaluate the resulting checkpoint through the separate held-out accuracy workflow before any pitch claim.

## Next

All three increments are green; implementation stops here. Command center runs these from this worktree, **preparation first, wait for success, then training**. Both scripts set the shared MARIS_DATA and cd to this worktree; scripts never start jobs themselves.

```bash
scripts/hk job start yolo-ft-prepare --mem 10G -- bash /home/jorobg/Coding/Maris/.hk/scratch/030-yolo-finetune/prepare-yolo.sh
scripts/hk job start yolo-ft --mem 10G -- bash /home/jorobg/Coding/Maris/.hk/scratch/030-yolo-finetune/train-yolo.sh
```

The prepare script creates `.venv-yolo` if missing, installs pinned binary packages from PyPI and runs:

```bash
.venv-yolo/bin/python -m maris.yolo_train prepare --source /home/jorobg/Coding/Maris/data/train/ls_ssdd_small_single/source --output /home/jorobg/Coding/Maris/data/train/ls_ssdd_small_single/prepared-vv --radiometry uint8
```

The first training job uses the existing local MeWan checkpoint and runs:

```bash
.venv-yolo/bin/python -m maris.yolo_train train --dataset /home/jorobg/Coding/Maris/data/train/ls_ssdd_small_single/prepared-vv/dataset.yaml --model /home/jorobg/Coding/Maris/data/models/yolo_trial/mewan-yolov8n-sar-best.pt --run ls-ssdd-vv-mewan-30m --epochs 100 --minutes 30 --batch 2 --device 0
```

Expected receipt: `/home/jorobg/Coding/Maris/data/models/yolo_ft/ls-ssdd-vv-mewan-30m/train.summary.json`; checkpoint beside it as `best.pt`. For a yolov8s comparison, provide an already-downloaded local `yolov8s.pt` and a fresh `--run`; existing outputs remain protected.
