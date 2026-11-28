# 045-classifier-v2

**Title.** Ship-type classifier v2: both OpenSARShip archives, honest baseline, only shipped if it beats it
**Size.** M
**Status.** merged ad29a33a
**Area.** maris/classify.py, scripts/a5000_classify.sh, config.yaml (classify keys), tests/test_classify.py
**Secrets.** none

## Goal

Run opensarship-v1-041 on the A5000 (data/models/classify/opensarship-v1-041/metrics.json): test accuracy 0.599 on 434 chips, but 383/434 are cargo, so always answering "cargo" scores 0.882. Best validation epoch was epoch 1. The model is worse than the majority baseline and must not be used. OpenSARShip_2.zip (913 MB, already at data/train/opensarship/OpenSARShip_2.zip, same site) roughly doubles the data. Make a classifier that measurably beats the baseline, or report plainly that it cannot.

## Acceptance

- prepare accepts both local archives (OpenSARShip_1.zip and OpenSARShip_2.zip; keep the URL allow-list, add the _2 URL https://opensar.sjtu.edu.cn/openSAR/OpenSARShip_2.zip). Scene-level split as now, across both archives; report class counts per split.
- metrics.json gains: majority-class baseline accuracy, balanced accuracy, macro-F1, and the same for the baseline. Pick the class set by data: if a class has < 30 test chips, merge it ("tanker" stays separate only if it has enough; else cargo/tanker → "merchant"), and record the merge.
- Training: class-balanced sampling or loss, stronger augmentation (flips, small rotations, speckle-like noise), and early stopping on balanced accuracy (not raw accuracy). Same A5000 launcher; GPU 1 free.
- Gate: `classify.ship` is used by maris.shiptype only if test balanced accuracy beats the baseline's by ≥ 0.10 and macro-F1 beats it; otherwise shiptype keeps today's AIS/size typing and the summary says why. Write the gate result into metrics.json.
- Tests on tiny synthetic archives for both layouts, the merge rule, the baseline metrics and the gate. `make check` green.
- Give the exact `hk job` command for the A5000 run; the command center runs it.

## Decided by the command center

- Do not change maris/shiptype.py behaviour beyond reading the gate.
- Report Black Sea domain shift as unmeasured (OpenSARShip is Chinese ports).

## Approach
1. Fix increment 1: identify every malformed real scene XML; add fixture regressions that fail first, then narrowly repair known encoding/entity defects with provenance. Run `make check`.
2. Fix increment 2: exclude otherwise unparseable scene XML with archive/member/reason in `prepare.summary.json`; fixture proves no silent drop and untouched valid scenes. Run `make check`.
3. No third fix increment needed: both-archive real prepare and manifest/checksum validation succeeded after increment 2.
4. Prepare both real archives into scratch without modifying raw inputs; validate manifests and report class counts, repairs/exclusions, and the exact A5000 command. Update findings, receipts and Next.

## Receipts
- Fix increment 2 final — `make check`: exit 0; **1393 passed** (148.76 s), log `/tmp/045-classifier-v2-fix2.log`. `bash -n scripts/a5000_classify.sh` and final `git diff --check`: exit 0. Two fix increments used; third unnecessary.
- Fix increment 2 — regression first: 2 prepare tests failed on unrepairable XML (Ship.xml and metadata XML). After repair, all 54 classifier tests pass, including exact exclusion provenance, attempted repairs, hand-counted remaining splits, persisted summary, and fail-closed standalone inventory.
- Real prepare — exit 0, 17.93 s; both real archives consumed through checksum-identical read-only scratch copies (the existing training-path guard requires inputs and output under one data root). Original archives were read only; SHA-256 verified before and after. Scratch root: `/home/jorobg/Coding/Maris/.hk/scratch/045-classifier-v2/real-prepare-xml-fix`. Command: `/home/jorobg/Coding/Maris/.venv/bin/python -m maris.classify prepare --data /home/jorobg/Coding/Maris/.hk/scratch/045-classifier-v2/real-prepare-xml-fix --source /home/jorobg/Coding/Maris/.hk/scratch/045-classifier-v2/real-prepare-xml-fix/train/source --output /home/jorobg/Coding/Maris/.hk/scratch/045-classifier-v2/real-prepare-xml-fix/train/prepared`.
- Real prepared dataset — `load_prepared` verified every manifest, image checksum, class mapping and scene separation. 45 of 48 candidate scenes retained (31 train, 7 validation, 7 test), 23 repaired, 3 explicitly excluded. Archive 1 contributes 2877 chips; archive 2 contributes 4773. Artifacts: `train/prepared/prepare.summary.json`, `prepare.log`, `validation.json`, `source-provenance.json` under the scratch root above.
- Final class counts (cargo / tanker / other): train **4131 / 1072 / 415** (5618 total); validation **657 / 275 / 68** (1000); test **769 / 196 / 67** (1032). Fishing merges into other (test fishing=8 <30); tanker remains separate (196 test chips). Original fishing counts train/validation/test: 78/9/8. No training or performance claim.
- Fix increment 1 — regression first: 2 XML fixture tests failed with `ET.ParseError`; after repair all 52 classifier tests pass. `make check`: exit 0; 1391 passed (150.81 s), log `/tmp/045-classifier-v2-fix1.log`.
- Increment 1 — `make check`: exit 0; 1342 passed (157.19 s). Tiny fixtures cover both official nested ZIP layouts, scene isolation, merge thresholds and both allow-listed URLs. Read-only archive indexes: 22 + 26 usable ZIP scenes, no duplicates.
- Increment 2 — `make check`: exit 0; 1352 passed (145.00 s), log `/tmp/045-classifier-v2-increment2.log`. Hand-calculated baseline/model metrics, gate boundaries, balanced early stopping, per-visit augmentation and merged-head fake training pass. No CUDA training started.
- Increment 3 preliminary full check — `make check`: exit 0; 1363 passed (158.41 s), log `/tmp/045-classifier-v2-increment3.log`. Before completion, a real archive-2 spot-check exposed a terminal `<\ShipList>` typo; the fix and its regression require the final full check below.
- Archive-2 bounded read-only smoke: smallest nested scene (840050 bytes) now parses 13 labelled chips with a recorded terminal-tag repair; one real chip renders in memory. No raw files or prepared data changed.
- Increment 3 final — `make check`: exit 0; 1364 passed (154.37 s), log `/tmp/045-classifier-v2-increment3-final.log`. Covers legacy/failed gates without predictor loading, dynamic merchant heads, AIS precedence, cached-output/detection integrity, both-archive launcher preparation, and archive-2 XML regression. `bash -n scripts/a5000_classify.sh` and `git diff --check`: exit 0. All three increments complete; stopped after this green run.

## Deviations
- **Fixed — live blocker:** the reported line 13119, column 13 is `OpenSARShip_2.zip:OpenSARShip2/S1A_IW_GRDH_1SDV_20150708T095424_20150708T095449_006718_008FE4_6186.zip:Ship.xml`. Its UTF-8 declaration disagrees with GB-family callsign bytes `A3 AD` (U+FF0D fullwidth hyphen). Strict UTF-8 fails; strict GB18030 decoding plus the existing terminal-tag repair succeeds, with both repairs recorded. No replacement decoding or raw edits.
- **Fixed — remaining malformed scene handling:** tolerant parse tries strict XML, declared encoding / likely GB18030, the known terminal tag, and bare ampersands while preserving valid entities, comments and CDATA. Remaining syntax errors exclude the entire scene only when prepare supplies a persisted ledger; ordinary inventory still fails. `excluded_scenes` records official scene/acquisition, archive/member, reason including line/column, and attempted repairs. Semantic validation errors still fail.
- **Fixed by recorded exclusion — malformed Ship.xml scenes, all in archive 2:**
  - `S1A_IW_GRDH_1SDV_20150918T095428_20150918T095453_007768_00ACD0_1804`: UTF-8/GB bytes first fail at 103:13; after decoding/tag repair, bare `<` in `<Name>JIA GANG TUO 8    <</Name>` still fails at **30504:28**.
  - `S1A_IW_GRDH_1SDV_20151129T095423_20151129T095448_008818_00C950_61E7`: same bare `<` in Name at **100:28**, after terminal-tag repair.
  - `S1A_IW_GRDH_1SDV_20160608T095427_20160608T095452_011618_011C31_1A44`: same bare `<` in Name at **38:28**, after encoding/tag repair attempts.
- Full per-XML scan (including all 26 existing terminal-tag defects) is `/home/jorobg/Coding/Maris/.hk/scratch/045-classifier-v2/xml-diagnostics.json`; final exclusion reasons and repair provenance are in the scratch `prepare.summary.json`. No review/inspect findings files existed for this fixer run.
- Fix scope: `maris/classify.py`, `tests/test_classify.py`, three tiny XML fixtures and their README, plus this task. Launcher/config changes were unnecessary. Fixture tree remains 728 KB (<1 MB). No dependencies, network calls, GPU jobs, raw-data edits, model writes or commits. Scratch archive copies are read-only and checksum-matched because cross-root hardlinks are unavailable.
- Minimal `maris/shiptype.py` gate-reader integration was necessary because the base did not consume classifier output at all. It reads only cached results, preserves AIS/xView3 precedence, and changes size fallback only for a passing gate with matching detection identity/geometry; no inference or fetching occurs there.
- Added `tests/fixtures/classify/v2.json` and extended the fixture README with hand calculations (fixtures remain below 1 MB). No dependency changes, network requests, data/model overwrites, commits, servers or GPU jobs.
- Rare fishing/other labels pool into `other`; if that pool is still below minimum support it absorbs the smallest remaining group, with every mapping recorded. A resulting single class fails the gate. Baseline class is chosen from training frequencies, never test predictions.
- Archive 2 has a malformed terminal `<\ShipList>` tag. Added a narrowly bounded in-memory correction, per-scene repair provenance and a synthetic regression that still rejects interior XML damage; raw archives remain untouched.

## Questions
- None. A5000 performance is pending the explicitly assigned command-center job; no claim that v2 beats the baseline. OpenSARShip Chinese ports → Black Sea domain shift remains unmeasured.

## Next
Run from this worktree (GPU 1; requires the existing v1 ImageNet weight cache):
```bash
scripts/hk job start sar-classifier-045 --mem 9G -- env PYTHON=/home/jorobg/Coding/Maris/.venv/bin/python \
  bash /home/jorobg/Coding/Maris-wt/045-classifier-v2/scripts/a5000_classify.sh --data /home/jorobg/Coding/Maris/data \
  --prepare --run opensarship-v2-045
```
Local scratch proof is complete (counts and exclusions above). Command center should rerun this exact job command; the previous attempt failed before creating prepared/model outputs. This prepares both local archives into `data/train/opensarship/prepared-v2-045` and returns artifacts into `data/models/classify/opensarship-v2-045`. Inspect `metrics.json` → `shipping_gate` and the recorded baseline/merge. If it fails, keep existing AIS/xView3/size typing; the cached classifier and shiptype summaries explain why. No v1 output is replaced.
