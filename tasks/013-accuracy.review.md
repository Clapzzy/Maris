- **Major — [maris/accuracy.py:267](/home/jorobg/Coding/Maris-wt/013-accuracy/maris/accuracy.py:267): mixed splits produce invalid precision/F1.** Labels are filtered by split, but every scene detection is scored. With two correctly detected ships labelled `test` and `train`, evaluating `test` reports TP=1, FP=1 and precision=0.5. The excluded ship is incorrectly counted as a false positive. [tests/test_accuracy.py:157](/home/jorobg/Coding/Maris-wt/013-accuracy/tests/test_accuracy.py:157) explicitly preserves this behavior. **Smallest fix:** reject mixed-split scenes and require complete labels with one scene-level split; change that test to expect rejection. This is simpler than introducing spatial evaluation masks.

Checked and found right:

- Hungarian costs maximize valid pair count before minimizing distance; accepted pairs cannot exceed the configured gate. Each detection and selected label participates at most once.
- Longitude/latitude conversion, latitude-dependent longitude distance, metre units, and box-bounds centres are correct for Black Sea inputs. No dB/linear arithmetic enters this evaluator.
- Acquisition timestamps require timezones and are compared in UTC against the official product name.
- Precision, recall, F1, undefined denominators, inclusive 25/100 m boundaries, and label-first length attribution are correct.
- Fixture expectations are independently hand-counted: TP=5, FP=4, FN=3; P=5/9, R=5/8, F1=10/17. The competition fixture independently exercises gated assignment.
- Explicit train scoring requires opt-in and is marked in reports. Actual training exclusion remains an author-supplied assertion, not verified evidence.
- Output provenance and overwrite protection are sound. The implementation is reasonably lean; no material dead code or needless abstraction found.

Reviewed the requested diff, every named file, and relevant distance/time/detector helpers. No files changed or suites rerun; recorded test receipts were not independently verified.