# 013-accuracy

**Title.** Detector accuracy: precision and recall by ship size against hand labels
**Size.** S
**Status.** merged a73c28c4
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

1. Add a two-ship test/train fixture and regression; confirm failure before fixing.
   In `maris/accuracy.py`, match all labels before filtering scored pairs/misses by split.
   Tests prove perfect split scores, global matching, original label indices and genuine FPs.
   Update report/fixture conventions and run `make check`; record the finding and next command.

## Receipts

- Fix increment 1, before implementation: `python -B -m pytest -q tests/test_accuracy.py -k 'two_correct_ships or split_filtering_follows or feature_split_selection'`
  — exit 1; all 4 regression cases failed on the original implementation.
- Fix increment 1: `make check` — exit 0; 601 passed, 980 dependency/deprecation warnings.
  Includes both two-ship split scores, nearby cross-split competition, genuine unmatched FPs,
  selected-split misses, size attribution, CLI reports and original indices/IDs.
- Fix final check: `git diff --check` — exit 0.
- Fix session: no network requests, dependency changes or shared-data writes.
- Original implementation receipts follow:
- Increment 1: `make check` — exit 0; 391 passed (928 existing dependency warnings).
- Increment 2: `make check` — exit 0; 402 passed (928 existing dependency warnings).
- Increment 3: `make check` — exit 0; 442 passed (928 existing dependency warnings).
- Final pre-check: `git diff --check` — exit 0; fixture tree 69,443 bytes (<1 MB).
- CLI fixture runs cover cfar/yolo reports, explicit train opt-in, per-feature split selection,
  provenance refusals, empty scenes and preservation of inputs/existing outputs.
- Hand fixtures prove size TP/FP/FN, label-first length attribution, undefined metrics,
  maximum valid pair count, minimum distance and inclusive 50 m gating.
- No network requests, dependency changes or shared-data writes. Shared data currently has
  no `labels/` directory; no real Black Sea accuracy number was computed.

## Deviations

- **Fixed — Astra major, mixed splits produce invalid precision/F1**
  (`tasks/013-accuracy.review.md`; `.hk/runs/1127T231043-6a7600/last.md`).
  Match all labels first, then score selected-split pairs/misses and globally unmatched
  detections. Exclude other-split pairs from counts, sizes, length sources and assignments.
  Added the two-ship test/train regression; each split now has TP=1, FP=0, FN=0 and P/R/F1=1.
  Per the fixer request, mixed splits remain supported instead of the review's suggested
  rejection. Reports document the rule, scored/input detection counts and excluded pairs.
- No unresolved blockers or majors were present in the supplied findings. Fix edits stay
  in the assigned area apart from this required task-file update.
- Original implementation mechanical edit: added `accuracy.max_distance_m: 50`,
  `small_length_m: 25`, `large_length_m: 100` to `config.yaml`; unchanged by this fix.

## Questions

None. Label format and metric conventions are documented in `tests/fixtures/accuracy/README.md`.

## Next

Fix complete after one increment; no further fix increments needed. Command center can review
the diff (including new `tests/fixtures/accuracy/mixed_splits.json`) and commit through `hk`.
Exact next review command:

```bash
git diff -- maris/accuracy.py tests/test_accuracy.py tests/fixtures/accuracy/ tasks/013-accuracy.md
```

For a real score, first provide complete held-out labels with explicit scene/time/split metadata
and the matching detector output; set `SCENE_ID` to that official product name (without `.SAFE`).
Then run exactly:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.accuracy --scene "${SCENE_ID:?Set official scene ID}" --labels "/home/jorobg/Coding/Maris/data/labels/${SCENE_ID}.geojson" --split test --method cfar
```

Outputs: `accuracy_cfar.json`, `accuracy_cfar.md`, `accuracy.summary.json` under the scene run.
Existing outputs are refused; the generic summary represents one method/split per run.
Synthetic fixture metrics must not appear as detector accuracy on slides.
