# 049-benchmark-shore-fp

**Title.** benchmark: real shore distance for false positives, cached reruns, checkpoint provenance
**Size.** S
**Status.** ready
**Area.** maris/benchmark.py, tests/test_benchmark*.py
**Secrets.** none

## Goal

dist/benchmark/xview3.md (6 xView3 validation scenes, run 20:10–22:17 Sat) puts every false positive in "Shore Unknown distance" (cfar 2082, xview3 432, hybrid 314), so every shore bin shows precision 1.000. That is false and could reach a slide. We next run the same benchmark over 9 scenes (3 more being ingested now: xv3_9b89b9dcce7dc85ev, xv3_590dd08f71056cacv, xv3_8204efcfe9f09f94v), so this must be fixed first and the rerun must not repeat 2 hours of inference.

## Acceptance

- False positives get a real distance from shore (the "georeferenced distance raster for FP" path, or the same shore source TP/FN use); "Unknown distance" FP count is near zero and every leftover unknown has a stated reason in the summary JSON. Fixture test with an FP at known distance.
- `maris.benchmark run` reuses saved per-scene method outputs (data/runs/xv3_*/methods) when inputs and config are unchanged, so rescoring the 6 finished scenes takes minutes, not hours; a `--force` reruns inference. State in the result the exact command for a 9-scene report into a fresh `--out`.
- The report footnote names where the xView3 checkpoints used here came from (repo/docs/model files already in this repo or data/models) and says whether their training used the xView3 validation split, citing the source; if the source does not say, write "not verified" (the current wording) and say so in the result. Do not browse the web.
- `make check` green.

## From the build plan

Accuracy numbers on slides come only from code-generated held-out evaluation.

## Decided by the command center

- Do not run inference on real scenes or touch the A5000; the command center runs the 9-scene benchmark after merge. You may rescore the 6 finished scenes from saved outputs into a scratch --out to prove the fix (report the new shore-bin rows).
- Do not change matching (50 m one-to-one) or label mapping (ship/unsure/platform); the per-scene label counts were verified against validation.csv (1518 ships).
- Also silence the NumPy 2.5 DeprecationWarning at maris/benchmark.py:397 (it floods the job log).

## Approach

## Receipts

## Deviations

## Questions

## Next
