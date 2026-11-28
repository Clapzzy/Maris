# 039-xview3-investigate

**Title.** Why xView3 fires on speckle after recalibration, and settings that fix it
**Size.** S
**Status.** merged d6f85e9c
**Area.** maris/xview3_trial.py (settings/normalisation only), config.yaml (xview3 keys), docs/research/detector-comparison.md, tests/test_xview3*.py
**Secrets.** none

## Goal
On the recalibrated S1D_..._0FF7 (004 fix: affected VV swath keeps *uncorrected* sigma0, see grd.summary.json "partial" thermal-noise flags), xView3 proposes 3,139 candidates (53 on the old calibration). Crop check (tasks/006-cfar.inspect.md, last section): xView3-only additions are empty speckle; the hybrid also removes real CFAR ships. On A1F4 everything agrees (5 ships). Find the cause and the fix, or conclude xView3 must not be used on such rasters.

## Acceptance
- Hypotheses to test, each with numbers: (a) tile size: A5000 used 256 px tiles with 64 px overlap vs the original solution's tile/stride (read third_party/xview3_selim inference code); (b) normalisation: (dB+40)/15 on uncorrected-noise pixels; compare the dB histogram of affected vs unaffected swaths; (c) the noise-guard pixels should be masked for learned detectors (as nodata) rather than passed raw; (d) threshold choice (is_vessel/score).
- Work on CPU-sized windows locally (sandbox has no GPU): pick 4 windows of 1024×1024 px around the hybrid-only clusters and 4 around confirmed ships (coordinates in the inspect file and .hk/scratch/033/review-3 comparison.json in the 033 worktree); run the r34 model on CPU for each setting.
- Deliver: the setting(s) that remove the speckle detections while keeping the real ships, as config defaults; a short section in docs/research/detector-comparison.md with the evidence; the exact A5000 command to re-run both scenes with the new settings.
- make check green.

## Approach
1. Fixer increment 1 (of at most 3): merge local `main` without committing; resolve identical-history conflicts and retain all task 039 code, tests and evidence.
2. Neither task 039 review nor inspect file exists in this checkout or its available history; do not invent missing findings.
3. Inspect the merge result against both parents; retain main's later task/label updates and this branch's partial-noise policy and experimental candidate.
4. Run the xView3 fixture suite and `make check`; record exits and leave the merge for the command center to commit.
5. Add a failing regression test before any blocker/major code fix if inspection reveals one; stay within the three-increment budget.

## Receipts
- Fixer increment 1: `make check` exit 0; **1,219 passed**, 142.91 s; scratch `fixer-increment-1-make-check.log`. Existing xView3 tiny-fixture regressions all retained and green.
- Fixer merge regression: scratch `verify-main-merge.py` exit 1 before restoration (`fixer-merge-before.log`), exit 0 afterward (`fixer-merge-after.log`). Scratch `git merge --no-commit --no-ff -X ours origin/main` exit 0, no unresolved index entries; only main's five later files change relative to the original branch (before this task's status update).
- Fixer `git diff --check`: exit 0. No source code, defaults, test expectations, data, model weights or external services changed.
- Increment 1: `make check` exit 0; **1,204 passed**, 121.01 s; scratch `increment-1-make-check.log`.
- Increment 2: `make check` exit 0; **1,213 passed**, 123.58 s; scratch `increment-2-make-check.log`.
- Increment 3: `make check` exit 0; **1,219 passed**, 121.30 s; scratch `increment-3-make-check.log`.
- CPU r34: seven settings × eight 1024px windows; each setting exited 0. Results: scratch `windows.json`, `<setting>-<window>.json`, `evidence.summary.json`.
- Handoff fixture dry-run/refusal: exit 0; scratch `handoff-fixture.log` (two 8×8 fixture scenes, no SSH/inference). Candidate config passed `load_settings`.
- Actual 0FF7 quality guard: exit 0; `infer_scene` raises the intended use-CFAR error before weights/GPU; source stat unchanged. Scratch `real-quality-guard.json`.
- Final targeted normalization/quality suite: exit 0; **26 passed**; scratch `final-targeted.log`.
- `git diff --check`: exit 0.

## Findings
- Upstream tiles are 3584/704 (stride 2880), not A5000's 256/64. CPU 256/512/1024 trials left 26/22/21 candidates in four speckle windows; larger context did not cure the false alarms.
- Affected versus applied 0FF7 VV medians were -12.75 versus -9.58 dB (different locations); this does not isolate a thermal-floor cause. VH-invalid fractions in the four speckle windows were 94.1%, 35.4%, 41.1%, 32.5%.
- Masking skipped VV swaths removes all sampled speckle candidates but also both selected ships in those swaths. At 1024px, score gates 0.75/0.90/0.95/0.99 leave 14/7/1/0 speckle adds and 2/1/0/0 selected ship centres passing the add rule.
- An experimental 1024/256, (dB+35)/15, add gate 0.9 hybrid passes these same tuning windows (four CFAR keeps, zero speckle adds); one keep score is only 0.534. It is not independently validated or adopted as a default.
- Conservative outcome: `reject_uncorrected_noise: true` rejects known incomplete inputs before model loading; keep CFAR on 0FF7. No validated fix for standalone xView3 on this raster. Unknown historical metadata is reported as unknown; actual A1F4 root tag says applied.
- Full evidence and limitations: docs/research/detector-comparison.md, task 039 section. `test_set_file: null`; no held-out accuracy claim.

## Deviations
- Fixer finding M1 — **fixed (file content)**: rewritten-main add/add conflicts in the comparison document and this task retain the task 039 versions. Restored main's `docs/now.md`, `labels/incoming/README.md`, and task files 040/041/042 unchanged; these five out-of-area changes are required by the requested merge.
- Fixer finding M2 — **not fixed (branch ancestry), environment limitation**: actual `git merge --no-commit --no-ff main` exits 128 because `/home/jorobg/Coding/Maris/.git/worktrees/039-xview3-investigate/ORIG_HEAD.lock` is read-only. No merge metadata was recorded in this worktree. A shared local clone at scratch `fixer-main-merge/` has the resolved, uncommitted merge; `-X ours` reproduces it with exit 0. Command center must record the merge outside this sandbox after hk snapshots these files.
- Fixer review coverage — neither `tasks/039-xview3-investigate.review.md` nor `.inspect.md` exists in the checkout or available Git history. No supplied blocker/major code finding exists to fix; no source/default/test changes were invented. Existing tiny xView3 fixtures cover the retained behaviour. Scratch `verify-main-merge.py` checks both parents: exit 1 before restoration, exit 0 after (five main files restored, seven 039 files preserved exactly).
- Added two tiny hand-authored fixtures and extended their README under `tests/fixtures/xview3_trial/`, supporting the required fixture tests outside the named source-file area. Total repository fixtures: 161,431 bytes.
- Only upstream architecture is vendored, so read the already cached upstream inference/normalization files in 031 scratch. Reused its existing CPU-capable torch runtime; no dependencies installed or changed.
- Did not run unsupported 3584px inference or full-scene GPU jobs. Tested seven bounded settings on all eight selected 1024px windows; A5000 validation is an explicit command-center handoff. CPU FP32/crop phase results are not claimed to reproduce the 3,139 full-scene candidates.

## Questions
No product question. Recommendation: command center records the prepared merge outside this read-only Git sandbox, then retains CFAR/default rejection pending independent experimental validation.

## Next
After hk automatically snapshots this fixer session, command center must record the merge from its writable Git environment (the exact resolution was tested in scratch; no commit or job was started here):

```bash
git -C /home/jorobg/Coding/Maris-wt/039-xview3-investigate merge --no-commit --no-ff -X ours main
```

Let hk record the pending merge and run `scripts/hk check 039-xview3-investigate` before integration. Main tested here is `948f681`; re-review if main has moved. The remaining original experimental handoff is optional:

The original three investigation increments are green. Command center may validate the experimental override (both scenes, sequentially; no job started here):

```bash
scripts/hk job start xview3-039-diagnostic --mem 9G -- \
  /home/jorobg/Coding/Maris/.venv/bin/python \
  /home/jorobg/Coding/Maris/.hk/scratch/039-xview3-investigate/rerun-a5000-diagnostic.py \
  --output /home/jorobg/Coding/Maris/data/experiments/039-a5000-diagnostic-20261128
```

The handoff uses scratch `diagnostic-config.yaml` (1024/256, db_offset 35, hybrid_add_threshold 0.9, reject_uncorrected_noise false); stages fresh data roots; links only cached inputs/models; refuses existing output roots. It does not replace the shared CFAR outputs or repository defaults. Inspect complete-scene crops and original CFAR ships before changing production policy.
