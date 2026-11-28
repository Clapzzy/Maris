# 041-sar-classifier

**Title.** Ship-type classifier for radar chips, trained on public Sentinel-1 data on the A5000
**Size.** M
**Status.** ready
**Area.** maris/classify.py, requirements-classify.txt, tests/test_classify.py, data/train/ (untracked)
**Secrets.** none

## Goal
For dark vessels (no AIS) we only have radar. Train a small CNN that labels a Sentinel-1 chip as cargo / tanker / fishing / other, with an honestly measured accuracy, so the app can say "probably a tanker (radar model, 78% on held-out data)".

## Acceptance
- Increment 1 (probe; write findings here): find a public Sentinel-1 ship-type chip dataset downloadable without registration: OpenSARShip / OpenSARShip 2.0 (Sentinel-1, AIS-labelled types), FUSAR-Ship (Gaofen-3, only if nothing Sentinel-1 is available), others. Record URL, licence, size, classes and counts, polarisation, pixel spacing, chip format. Stop and write a Question if nothing usable is reachable.
- Increment 2: `python -m maris.classify prepare` builds train/val/test splits by source scene (no scene in two splits), chips rendered like ours (VV and VH dB, the same stretch as runs/<scene>/chips), classes merged to cargo / tanker / fishing / other with counts reported. `python -m maris.classify train` (ResNet-18 or similar, ImageNet init, 64–128 px chips) runs on one GPU in under 45 minutes and writes `data/models/classify/<run>/model.pt` + `metrics.json` (per-class precision/recall, confusion matrix, test-set accuracy).
- `python -m maris.classify apply --scene S` adds `type_model`, `type_model_score` to a copy of the scene's ships (from detect chips), never overwriting inputs.
- Runs on the A5000: provide `scripts/a5000_classify.sh` that rsyncs code + prepared data to `a5000:maris/` (venv `~/maris/venv` with torch 2.9.1+cu128; uv at `~/maris/bin/uv` for missing packages, never replacing torch), trains on GPU 1, copies the model back. Your sandbox cannot ssh: give the exact `scripts/hk job start` command.
- Tests with a tiny synthetic dataset and a fake model. make check green.
