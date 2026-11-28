# 030-yolo-finetune

**Title.** Fine-tune YOLO on public Sentinel-1 ship labels, on this PC's GPU
**Size.** M
**Status.** ready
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
