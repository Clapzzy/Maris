- **blocker — [maris/risk.py:143](/home/jorobg/Coding/Maris-wt/008-matching/maris/risk.py:143):** Any `not_observable` feature emitted by matching causes risk scoring to raise `ValueError`, stopping downstream alerts. This confirms the task’s recorded blocker. Smallest fix: exclude this category before validation and neighbour construction, report the excluded count, and add a matching-to-risk regression.

- **major — [maris/match.py:151](/home/jorobg/Coding/Maris-wt/008-matching/maris/match.py:151):** Applying the distance gate after assignment can discard feasible matches and inflate spoofing counts. With equatorial offsets in kilometres, radar at `(0,0),(1.5,0)` and 80-m AIS at `(0,0),(0,1.5)`, Hungarian chooses distances `0 + ≈2.121`; rejection leaves one match and one suspected spoofer, although two 1.5-km matches exist. Smallest fix: penalize out-of-gate edges before assignment sufficiently to prioritize maximum feasible pair count, then minimize distance; add this hand-calculated fixture.

- **major — [maris/match.py:97](/home/jorobg/Coding/Maris-wt/008-matching/maris/match.py:97):** Mask scene/time tags are never checked. A valid mask copied from another pass can silently change observable, dark and spoofing counts while outputs claim the requested scene. Smallest fix: pass scene metadata into mask validation and reuse `preprocess.validate_tags(..., required=True)`; add a mismatched-scene fixture.

The requested `8c12739f69c8c7f1e40c7705c8f5f401e17ebd2c..HEAD` diff is **empty**, because HEAD equals that commit; the working tree is clean. These are existing-code findings from checking the task’s implementation area, not regressions attributable to that range.

Checked and found right:

- Haversine calculations convert degrees to radians and return metres; configured gates and length thresholds use metres. Matching performs no dB/linear arithmetic.
- Timestamp validation normalizes timezone-aware values to UTC, checks detection product times and AIS row/metadata agreement, and preserves subsecond AIS targets.
- Accepted pairs are one-to-one and within the gate; matched AIS is not emitted again. Mask sampling transforms coordinates into the raster CRS and handles bounds and nodata.
- Fixture categories, competition outcomes and distance expectations are independently specified or hand-calculated. No training or claimed precision/recall appears here; fixtures do not establish real-world accuracy.
- Counts derive from emitted features; missing context and heuristic interpretation are disclosed. The function-based implementation is reasonably lean; no unnecessary framework or dead-code finding.
- No suites were run and no files were changed.