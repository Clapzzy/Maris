# 013-accuracy

**Title.** Detector accuracy: precision and recall by ship size against hand labels
**Size.** S
**Status.** ready
**Area.** maris/accuracy.py, tests/test_accuracy.py, tests/fixtures/accuracy/
**Secrets.** none

## Goal

The only accuracy number that goes on a slide, computed honestly on held-out Black Sea labels.

## Acceptance

- `python -m maris.accuracy --scene <scene> --labels $MARIS_DATA/labels/<scene>.geojson [--split test] [--method cfar|yolo]` matches detections to labels one-to-one (Hungarian) within 50 m (config); labels as points or boxes (box centre).
- Reports precision, recall and F1 overall and by size class (<25 m, 25–100 m, >100 m, by label length if present else detection length, state which), counts of true positives, false positives and misses; writes `accuracy_<method>.json` and a markdown table `accuracy_<method>.md` ready for a slide, naming the labels file and its split.
- Refuses to score on the train split unless `--allow-train` (printed in the output).
- Tests: hand fixtures with known TP/FP/FN per size class; expected numbers computed by hand.

## Approach

## Receipts

## Deviations

## Questions

## Next
