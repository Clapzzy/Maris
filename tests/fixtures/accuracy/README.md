# Hand-scored ships

`hand.json` describes synthetic positions at longitude 29, latitude 43–43.12,
not a real held-out dataset and never evidence of detector quality for a pitch.
Rows are separated by 0.01 latitude degrees (over 1 km). Co-located positions
are zero metres apart. One extra detection 0.0001 degrees north (about 11.12 m)
of the first label must remain a false positive. The exact match wins the pair,
so false-positive size attribution does not depend on an assignment tie.
The second label is a tiny rectangular Polygon centred at its stated position.

By inspection there are five pairs, four spare detections and three missed
labels: P = 5/9, R = 5/8, F1 = 10/17. Label length wins over conflicting detector
length. The fifth pair uses detection length because its label has no length.
The 25 m and 100 m labels are both medium. The missed label with no length and
the spare detection with no length are unknown; their size is never guessed.

| Class | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| <25 m | 2 | 1 | 1 | 2/3 | 2/3 | 2/3 |
| 25–100 m | 2 | 1 | 0 | 2/3 | 1 | 4/5 |
| >100 m | 1 | 1 | 1 | 1/2 | 1/2 | 1/2 |
| Unknown | 0 | 1 | 1 | 0 | 0 | 0 |

Expectations are hand counts, independent of the evaluator. No denominator
means an undefined metric (`null` in JSON, `—` in the slide table).

`competition.json` gives a right triangle with legs about 44.48 m and 44.73 m,
hypotenuse about 63.08 m. Its two cross pairs are both within 50 m. Minimising
raw distances before rejecting out-of-gate pairs would lose a true positive.
The expected cross pairs come from the triangle, not the matching code.

`mixed_splits.json` has two exactly detected ships over 1 km apart, one train
and one test. Either split has TP=1, FP=0, FN=0 and precision/recall/F1=1;
the other ship's pair is excluded. The nearby-ship regression also checks a
detection exactly on a train label and about 22 m from a test label: global
matching assigns train, leaving one test miss and no false positive.

## Input and report contract

Use `$MARIS_DATA/runs/<official product name>/detect.geojson`. It must be a
WGS84 longitude/latitude FeatureCollection with `scene_id`, `acquisition_time`
(timezone required) and optional `acquisition_end`. All supplied provenance
on collections/features must agree with the official product name.
Detections are Points and declare `properties.method` (`cfar` or `yolo`),
or inherit the collection's `method`. A `detect.summary.json`, when present,
is checked for matching scene/time/method and recorded among the inputs.
For an empty detection collection, a collection method or matching detector
summary is required so that a zero-detection score cannot misidentify a model.

Labels use the same collection provenance and Point or Polygon box geometry;
the evaluator uses the centre of Polygon bounds. Optional `properties.length_m`
is positive metres; absent/null means unknown. IDs are optional but supplied
IDs must be unique. `split` is required on the label collection or on every
feature; supported values are `test`, `validation`, `val`, `train`. A feature
cannot contradict a collection split. The default is to select `test`, and
missing declarations are never assumed to mean held out. A deliberately empty
label file still declares its split and scene. Hungarian matching uses all
scene detections and all labels before selecting the requested split. Only
selected-split pairs and missed labels are scored; pairs from other splits
are excluded. Detections unmatched globally count as false positives (including
duplicate detections near a label already paired to another detection).
Precision needs complete labels for that scene, rather than a partial sample.
The evaluator trusts the author's split declaration; it cannot audit training.

The report records each TP/FP/FN, source feature index/ID, accepted distance,
size class and length source. The `unknown` class preserves missing lengths.
`detection_count` counts scored detections (TP+FP); `detections_file_count`
counts all input detections and `excluded_detection_count` counts pairs from
other splits. `label_count` counts selected labels; source indices refer to
the original files, including when a split is selected.
Precision is TP/(TP+FP), recall TP/(TP+FN), F1 2TP/(2TP+FP+FN).
`accuracy_<method>.json` retains full precision; Markdown displays three decimals.
`accuracy.summary.json` omits individual assignments for the pipeline inspector.
Train output is marked `training_score: true` and explicitly marked in Markdown;
`allow_train` is also printed in the CLI JSON. No existing output is overwritten,
including a prior generic summary from a different method or split. Use a fresh
run directory when changing the evaluated detector output.

No hand labels currently exist in the shared data directory in this worktree's
test session. These fixtures verify the evaluator only; they provide no real
Black Sea precision or recall and must not be used as pitch accuracy numbers.
