# 049-benchmark-shore-fp

**Title.** benchmark: real shore distance for false positives, cached reruns, checkpoint provenance
**Size.** S
**Status.** merged 3e6d0bbe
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

1. Increment 1: sample georeferenced shore rasters, falling back to local xView3 shoreline coordinates; record unknown reasons and regress known FP distances and scalar reads; `make check`.
2. Increment 2: validate cached detector inputs/config, add `--force`, and publish rescoring artifacts beneath each fresh report destination; regress cache hits, invalidation and reruns; `make check`.
3. Increment 3: cite local checkpoint provenance and unverified split overlap; regress report claims, rescore saved six-scene outputs into scratch, record shore rows and nine-scene command; `make check`.

## Receipts

- Increment 3: `make check` exit 0; 1478 passed (159.29 s), scratch `increment3-check.log`; targeted 49 passed. Final six-scene report reused 18/18 outputs in 18.57 s, zero unknown shore outcomes. Third increment green; implementation stopped.
- `git diff --check` exit 0 before the final full check. Repository fixtures total 181,226 bytes (<1 MB).
- Final read-only data preflight: all nine requested ingests exist; the local shoreline archive contains every requested scene. No new scene inference was attempted.
- Increment 2: `make check` exit 0; 1473 passed (161.72 s), scratch `increment2-check.log`; targeted 44 passed. Full fresh-report proof reused all 18 saved outputs in 18.13 s with subprocess execution forbidden, scratch `cache-proof.md`, `.summary.json`, `.scenes/`, and `cache-rescore-proof.log`.
- Increment 1: `make check` exit 0; 1464 passed (158.42 s), scratch `increment1-check.log`. Known raster/shoreline FP and unknown-reason fixtures pass; current scorer also passes with DeprecationWarning treated as an error.
- Read-only six-scene rescore: 18 method reports in 17.65 s, zero unknown FP; scratch `shore-rescore-increment1.json` and `.log`.

## Deviations

- No real-scene inference, A5000 access, network requests, package changes, jobs, commits, or shared-data overwrites. Real proofs wrote only under the assigned scratch path.
- The requested scoring warning is removed by reading a list of bands, avoiding rasterio’s NumPy 2.5 shape mutation; no warning filter was added to production code. Unrelated ingest/library warnings remain in the suite.
- New cache manifests compare resolved input/model paths, sizes and mtime/ctime, effective inference/render settings, and detector output signatures. Pre-manifest runs cannot prove historical byte identity: reuse checks recorded thresholds/provenance, input mtimes preceding inference, and current checkpoint SHA-256 receipts.
- Mechanical edit outside the named area: `config.yaml` adds `benchmark.shoreline_pixel_spacing_m: 10`; native xView3 shoreline coordinates and CSV labels share this grid.
- The downloaded scenes have no distance raster. Reuse the existing local `data/train/xview3/shoreline-validation.tar.gz` (no extraction, download, or new service); exact CSV distance agreement was checked on scene 0157baf3866b2cf9v. The archive contains ragged native row/column arrays; loading permits only NumPy array reconstruction globals.
- Fresh reports retain their per-scene scores under `<out-stem>.scenes/`; historical run-directory accuracy/summary files are preserved. A first scoring pass still populates missing run-directory contract files.

## Questions

None.

## Next

After merge and completion of all nine ingests, the command center starts this job
from the merged repository. This explicitly selects nine scenes, reuses the six
finished scenes with the original `--ensemble r34 --a5000` settings, and writes a
fresh report. No job or real-scene inference was started in this session.

```bash
cd /home/jorobg/Coding/Maris
scripts/hk job start xv3-benchmark-9-shore-fixed --mem 9G -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.benchmark run \
  --scene xv3_0157baf3866b2cf9v --scene xv3_2e80028071b89173v --scene xv3_377410f6ab9824dfv \
  --scene xv3_a1a21a222e244555v --scene xv3_b1844cde847a3942v --scene xv3_fc2f57371370c521v \
  --scene xv3_9b89b9dcce7dc85ev --scene xv3_590dd08f71056cacv --scene xv3_8204efcfe9f09f94v \
  --methods cfar,xview3,hybrid --ensemble r34 --a5000 --out /home/jorobg/Coding/Maris/dist/benchmark/xview3-9-shore-fixed.md
```

The third check is green. No additional implementation increment remains; only the command-center job above is next.

## Six-scene scratch rescore

| Method | Shore km | TP | FP | FN | Precision | Recall | F1 |
|---|---|---:|---:|---:|---:|---:|---:|
| cfar | <2 | 156 | 1627 | 312 | 0.087 | 0.333 | 0.139 |
| cfar | 2–20 | 178 | 357 | 180 | 0.333 | 0.497 | 0.399 |
| cfar | >20 | 442 | 98 | 250 | 0.819 | 0.639 | 0.718 |
| cfar | Unknown | 0 | 0 | 0 | — | — | — |
| xview3 | <2 | 230 | 166 | 238 | 0.581 | 0.491 | 0.532 |
| xview3 | 2–20 | 254 | 121 | 104 | 0.677 | 0.709 | 0.693 |
| xview3 | >20 | 643 | 145 | 49 | 0.816 | 0.929 | 0.869 |
| xview3 | Unknown | 0 | 0 | 0 | — | — | — |
| hybrid | <2 | 202 | 120 | 266 | 0.627 | 0.432 | 0.511 |
| hybrid | 2–20 | 204 | 117 | 154 | 0.636 | 0.570 | 0.601 |
| hybrid | >20 | 544 | 77 | 148 | 0.876 | 0.786 | 0.829 |
| hybrid | Unknown | 0 | 0 | 0 | — | — | — |

6 scenes, 1518 ship labels per method; unchanged global 50 m matching and label mapping.
Final report: scratch `xview3-six-shore-fixed.md`, `.summary.json`, and `.scenes/`; log `final-rescore.log`.
All 18 detector outputs reused in 18.57 s with subprocess execution forbidden.
The footnote identifies `val_only_TimmUnet_resnet34_77_xview`, release origin, local cache, SHA-256 and local source citations. Training on the xView3 validation split is **not verified** by these sources; no web lookup was made.
Unknown FP: CFAR 0/2082, xView3 0/432, hybrid 0/314.
