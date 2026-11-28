# 045-classifier-v2

**Title.** Ship-type classifier v2: both OpenSARShip archives, honest baseline, only shipped if it beats it
**Size.** M
**Status.** ready
**Area.** maris/classify.py, scripts/a5000_classify.sh, config.yaml (classify keys), tests/test_classify.py
**Secrets.** none

## Goal

Run opensarship-v1-041 on the A5000 (data/models/classify/opensarship-v1-041/metrics.json): test accuracy 0.599 on 434 chips, but 383/434 are cargo, so always answering "cargo" scores 0.882. Best validation epoch was epoch 1. The model is worse than the majority baseline and must not be used. OpenSARShip_2.zip (913 MB, already at data/train/opensarship/OpenSARShip_2.zip, same site) roughly doubles the data. Make a classifier that measurably beats the baseline, or report plainly that it cannot.

## Acceptance

- prepare accepts both local archives (OpenSARShip_1.zip and OpenSARShip_2.zip; keep the URL allow-list, add the _2 URL https://opensar.sjtu.edu.cn/openSAR/OpenSARShip_2.zip). Scene-level split as now, across both archives; report class counts per split.
- metrics.json gains: majority-class baseline accuracy, balanced accuracy, macro-F1, and the same for the baseline. Pick the class set by data: if a class has < 30 test chips, merge it ("tanker" stays separate only if it has enough; else cargo/tanker → "merchant"), and record the merge.
- Training: class-balanced sampling or loss, stronger augmentation (flips, small rotations, speckle-like noise), and early stopping on balanced accuracy (not raw accuracy). Same A5000 launcher; GPU 1 free.
- Gate: `classify.ship` is used by maris.shiptype only if test balanced accuracy beats the baseline's by ≥ 0.10 and macro-F1 beats it; otherwise shiptype keeps today's AIS/size typing and the summary says why. Write the gate result into metrics.json.
- Tests on tiny synthetic archives for both layouts, the merge rule, the baseline metrics and the gate. `make check` green.
- Give the exact `hk job` command for the A5000 run; the command center runs it.

## Decided by the command center

- Do not change maris/shiptype.py behaviour beyond reading the gate.
- Report Black Sea domain shift as unmeasured (OpenSARShip is Chinese ports).

## Approach

## Receipts

## Deviations

## Questions

## Next
