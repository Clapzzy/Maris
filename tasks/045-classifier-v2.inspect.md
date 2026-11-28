# OpenSARShip classifier benchmark inspection

Inspected on 28 November 2026 at 20:10 EET from checkout `4f53ed8`, using the saved OpenSARShip manifests and confusion matrices.

**V2 passes the task's benchmark gate.** It gains 0.2347 in balanced accuracy (required gain 0.10) and 0.1863 in macro-F1 (required gain above zero). Always predicting cargo gets 170 more chips correct overall. Black Sea performance remains unmeasured.

| Run and predictor | Correct / test chips | Accuracy | Balanced accuracy | Macro-F1 |
|---|---:|---:|---:|---:|
| V1 classifier | 260 / 434 | 59.91% | 0.4091 | 0.3060 |
| V1 always cargo | 383 / 434 | 88.25% | 0.2500 | 0.2344 |
| V2 classifier | 599 / 1,032 | 58.04% | 0.5680 | 0.4710 |
| V2 always cargo | 769 / 1,032 | 74.52% | 0.3333 | 0.2847 |

Cargo was the most common **training** label in both runs. Each row uses its own run's test split. V1 tested four classes on three scenes. V2 tested three classes on seven different scenes, so the scores cannot isolate an effect of changing the classifier. Sources are the [V1 metrics](../data/models/classify/opensarship-v1-041/metrics.json) and [V2 metrics](../data/models/classify/opensarship-v2-045/metrics.json).

| Check | Result | Evidence |
|---|---|---|
| Split integrity | PASS | V2 has 5,618 train, 1,000 validation and 1,032 test chips across 31, 7 and 7 scenes. In each version, every pair of splits has zero shared scene IDs and zero shared recorded image hashes. Both test manifests and preparation summaries match the SHA-256 digests in their run metrics. |
| V2 class policy | PASS | Test labels include 769 cargo, 196 tanker, 59 other and 8 fishing. The 30-chip threshold merges fishing into other, giving 67. Manifest labels agree with the recorded mapping and class counts across all three splits. |
| Geographic transfer | UNMEASURED | OpenSARShip uses Chinese port scenes with AIS-derived type labels. One of seven V2 test scenes supplies 399 of 1,032 chips. Vessel-level independence and Black Sea accuracy cannot be established from these manifests. |

### Reproduce from the repository root

This reads the saved JSON files. The diagonal gives correct classifications, each row total gives actual class support, and each column total gives predicted support.

```sh
python - <<'PY'
import json
from collections import Counter
from hashlib import sha256
from itertools import combinations
from pathlib import Path

for run, folder in [("v1-041", "prepared"), ("v2-045", "prepared-v2-045")]:
    base = Path("data/train/opensarship") / folder
    metrics = json.loads(Path(f"data/models/classify/opensarship-{run}/metrics.json").read_text())
    for name, key in [("test.json", "test_set_sha256"), ("prepare.summary.json", "prepare_summary_sha256")]:
        assert sha256((base / name).read_bytes()).hexdigest() == metrics[key]
    splits = {s: json.loads((base / f"{s}.json").read_text()) for s in ("train", "val", "test")}
    for a, b in combinations(splits.values(), 2):
        for key in ("scene_id", "image_sha256"):
            assert {r[key] for r in a}.isdisjoint(r[key] for r in b)
    classes = metrics["classes"]
    counts = Counter(r["label"] for r in splits["test"])
    majority = Counter(r["label"] for r in splits["train"]).most_common(1)[0][0]
    baseline = [[counts[actual] * int(c == majority) for c in classes] for actual in classes]
    for name, matrix in [("model", metrics["confusion_matrix"]), ("baseline", baseline)]:
        actual = list(map(sum, matrix))
        assert actual == [counts[c] for c in classes]
        predicted = list(map(sum, zip(*matrix)))
        correct = [matrix[i][i] for i in range(len(classes))]
        accuracy = sum(correct) / sum(actual)
        balanced = sum(t / a for t, a in zip(correct, actual)) / len(classes)
        macro_f1 = sum(2 * t / (a + p) for t, a, p in zip(correct, actual, predicted)) / len(classes)
        print(run, name, sum(correct), sum(actual), accuracy, balanced, macro_f1)
PY
```
