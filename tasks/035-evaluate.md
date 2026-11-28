# 035-evaluate

**Title.** One command turns returned labels into a slide-ready detector comparison
**Size.** S
**Status.** merged 2dc52c1f. Evening fixture repair is in the working tree. All 28 evaluator tests pass; the full check encountered a sandbox restriction in the recording test.
**Area.** maris/evaluate.py, tests/test_evaluate.py, tests/fixtures/evaluate/
**Secrets.** none

## Goal
Teammates are labelling ships in ArcGIS (task 026 kit). When their files land in `data/labels/incoming/` (zips of shapefiles or GeoJSON from Drive "Returned labels"), we need the accuracy table for the pitch within minutes, for every detector we have.

## Acceptance
- `python -m maris.evaluate --incoming data/labels/incoming [--methods cfar,xview3,hybrid,yolo-ft]`: unzips into a temp dir, runs `maris.labelkit collect` per scene (scene from the kit manifest/filenames), then `maris.accuracy` per scene × method using each method's detection file (detect.geojson for cfar; the tagged xview3/hybrid/yolo outputs: find them by the naming used in tasks 024, 031, 032), never overwriting outputs (tagged output names).
- Writes `dist/evaluation/accuracy.md` (one table: method × precision, recall, F1 overall and by size class, TP/FP/FN, scenes, number of labelled ships, labelled area km²) and `accuracy.json`, plus a short "what this does not show" line (areas labelled, single annotator).
- Prints rejected label features with reasons; missing method outputs are listed, not fatal.
- Tests on fixtures with hand-counted expectations. make check green.

## Approach
1. Discover scene/area ownership from returned or local kit manifests and filenames; safely unpack into temporary directories and collect each scene in isolation. Tiny GeoJSON/zip fixtures prove grouping, rejection reasons and no shared-label overwrite.
2. Resolve CFAR and tagged xView3/hybrid/fine-tuned YOLO artifacts, validate their provenance, and run the existing accuracy scorer through isolated compatible inputs. Hand-counted fixtures prove per-method counts, sizes, missing/ambiguous outputs and preservation.
3. Aggregate counts (micro metrics), union labelled areas per scene, and publish a single comparison table plus JSON and tagged scene reports without replacement. CLI fixtures prove metrics, area, caveats, source paths and rerun refusal.
Run `make check` after each increment; no real-scene inference, external requests or shared-data mutations.

Evening fixture repair (one increment). Reproduce the rejected-feature failure, isolate the synthetic evaluator tests from the checkout's label kits, retain their existing diagnostic assertions, then run the module and `make check`.

## Receipts
- Evening `make check` exited 2 after 915 passes (100.59 s). In `tests/test_record_demo.py::test_recording_arguments_and_server_lifecycle`, Node received `listen EPERM` on `127.0.0.1`. The suite stops at its first failure. Local log at `/tmp/maris-035-evening-fixture-check.log`.
- Evening fixture repair reproduced the rejected-feature test failure (exit 1). A checkout label kit conflicted with the synthetic manifest before feature validation ran. After passing test-local kit paths, the named test passed (exit 0, 1 passed) and `.venv/bin/python -B -m pytest -q tests/test_evaluate.py` passed (exit 0, 28 passed). The rejection still checks the source filename, feature index and invalid-class reason.
- Increment 3 `make check`: **exit 0, 1,165 passed** (123.55 s), `check-3.log`. All three increments are green; stopped at the requested increment budget.
- Increment 3 targeted CLI/report suite: **exit 0, 28 passed** (2.52 s), `targeted-3b.log`; includes a real module subprocess, zipped populated/empty shapefiles, hand-counted micro metrics and areas, missing-only results, rejection/publication refusal, mixed-model refusal and original-data preservation.
- CLI `--help` and `git diff --check`: **exit 0**. Logs are under `/home/jorobg/Coding/Maris/.hk/scratch/035-evaluate/`. No real label evaluation or detector metrics claimed.
- Increment 2 rerun `make check`: **exit 0, 1,151 passed** (121.23 s), `check-2b.log`. Hand-counted method/size metrics, separate variants, standard hybrid dispatch, missing outputs, empty predictions and original provenance checks pass.
- Increment 2 first `make check`: **exit 2, 1 failed / 416 passed** (55.68 s), `check-2.log`: detector glob also selected other detector families. Narrowed the standard-output glob; targeted evaluate suite **exit 0, 14 passed** (0.99 s), `targeted-2.log`. Full rerun in progress.
- Increment 1 `make check`: **exit 0, 1,143 passed** (125.69 s); scratch `check-1.log`. Six new fixture cases cover multi-scene ingestion, zip safety, rejection diagnostics, filename lookup and held-out split enforcement.

## Deviations
- No edits outside the assigned implementation/test/fixture area except this required task update. No dependencies, external requests, shared data, inference jobs, commits or servers changed.
- Existing `accuracy_scene` only accepts CFAR/YOLO at a fixed input path. The wrapper validates original detector provenance, aliases only temporary method fields, calls that scorer, and restores original method/source provenance in persistent tagged reports under `dist/evaluation/scenes/`; shared run/label files are untouched.
- Multiple saved variants get separate table rows rather than silently choosing a tag or pooling models. A fresh `--out` is required for reruns. `--kits` can locate original manifests when returned files omit them; this worktree's handoff uses the main checkout's existing kit directory.

## Questions
None.

## Next
No implementation increments remain. When returned labels are ready, run from this worktree (default output: `dist/evaluation/accuracy.md` and `accuracy.json`):

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -B -m maris.evaluate --incoming /home/jorobg/Coding/Maris/data/labels/incoming --kits /home/jorobg/Coding/Maris/dist/labelkit
```
