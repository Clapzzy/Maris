# 032-xview3-detector

**Title.** xView3 as a pipeline detector (single model or ensemble), runnable locally or on the A5000
**Size.** M
**Status.** merged af80a3a1
**Area.** maris/detect.py (method xview3 only), maris/xview3_trial.py, config.yaml (xview3 keys), tests/test_xview3*.py, scripts/a5000.sh
**Secrets.** none

## Goal

Evidence so far (tasks/006-cfar.inspect.md): on Burgas Bay (A1F4) xView3 r34 finds the same 5 ships as CFAR with better positions (AIS 4/4 vs 3/4); on the western shelf (0FF7) xView3 gives 53 plausible targets where CFAR gives 169 (mostly speckle) and fine-tuned YOLO 4,340. xView3 is the lead detector candidate. Make it a first-class pipeline option so the demo can switch to it, and support the full xView3 2nd-place ensemble on a bigger GPU.

## Acceptance

- `python -m maris.detect --scene S --method xview3 [--ensemble r34|full]` writes the standard `detect.geojson` / `detect.summary.json` contract (same schema as CFAR, `method: "xview3:<models>"`, plus `score`, `is_vessel`, `length_m`), reusing maris.xview3_trial's windowed inference and sea filter (do not duplicate it). Outputs refuse overwrite as today; `maris.run --method xview3` works end to end (match, risk, alerts, app unchanged).
- Ensemble: download the other public weights from the same selimsef/xview3_solution GitHub release (record names, sizes, sha256 in config and the task file), average per-pixel heatmaps as the original solution does (cite its inference code), keep total weights under 3 GB. `--ensemble r34` stays the default (fits an 8 GB GPU).
- `scripts/a5000.sh SCENE [--ensemble full]`: rsync code + the scene's `sigma0.tif` and `mask.tif` to `a5000:maris/data/runs/<scene>/` (ssh host alias `a5000`, user gorobg, venv at `~/maris/venv` with torch 2.9.1+cu128 already installed, uv at `~/maris/bin/uv`), run detect there on a chosen GPU (`CUDA_VISIBLE_DEVICES`), copy back `detect.*` and delete the remote scene files afterwards (server has ~15 GB free). Both A5000s currently have ~18 GB held by another user's process: choose batch/tile sizes that fit in 5 GB unless `--gpu-mem` says more; never touch other users' processes.
- Hybrid, two-stage (founder's call 28 Nov 15:10, after Sun et al., CISP-BMEI 2023, DOI 10.1109/CISP-BMEI60920.2023.10373385: CFAR proposes, a learned model classifies): `--method hybrid` runs CFAR for candidates and the xView3 model over the same windows, then keeps a CFAR candidate when the xView3 vessel heatmap/score within 100 m of it is above a configurable threshold, adds xView3-only detections above a higher threshold, and records per detection which stage kept it (`source`: cfar+xview3 | xview3 | cfar). Report counts kept/removed per rule in detect.summary.json. On A1F4 the 5 ships must stay; on 0FF7 report how many of CFAR's 169 survive.
- Tests with a fake model and fake ssh (no torch in the main suite). `make check` green.

## Decided by the command center

- CFAR stays the default method until the labelled test set decides.

## Approach
1. Fix remote dependency setup in `scripts/a5000.sh`: probe CUDA torch and package imports, install only missing requirements while preserving CUDA torch; fake-SSH regression tests fail first; run `make check`.
2. Default the A5000 runner to full ensemble with a 22,000 MiB cap for each free 24 GiB card; test both single-GPU selections, r34 override and unchanged detector default; run `make check`, check SSH and update the validation handoff.

## Receipts
- Fix increment 2 `make check` (`fix-check-2.log`): **exit 0, 1,137 passed**, 97.83s. Full default, six uploads, single GPU 0/1, explicit single-checkpoint r34, memory override and the detector CLI's r34 default are covered.
- Final `git diff --check`, `bash -n scripts/a5000.sh`, runner `--help`, and scratch validation `--fixture`: **exit 0**.
- Read-only `ssh -oBatchMode=yes -oConnectTimeout=10 a5000 true`: **exit 255**, `Bad owner or permissions on /etc/ssh/ssh_config.d/20-systemd-ssh-proxy.conf`. No remote job started; no process stopped.
- Fix increment 1 `make check` rerun (`fix-check-1b.log`): **exit 0, 1,135 passed**, 95.15s.
- Fix increment 2 red regression (`fix-2-red.log`): **exit 1, 3 failed**, reproducing r34-by-default on both GPU selections and the obsolete 4,800 MiB A5000 budget.
- Fix increment 1 red regression (`fix-1-red.log`): **exit 1, 5 failed / 9 passed** on the original runner; missing preflight, missing-only install, CUDA-index fallback and CPU-torch refusal are reproduced.
- Fix increment 1 first targeted run (`fix-1-targeted.log`): **exit 1, 5 failed / 9 passed**; corrected the fake bootstrap argument forwarding.
- Fix increment 1 first `make check` (`fix-check-1.log`): **exit 2, 1 failed / 1,045 passed**; corrected a fixture variable collision that hid the simulated missing dependency/install failure.
- Fix increment 1 targeted rerun (`fix-1-targeted-b.log`): **exit 0, 14 passed**; no torch/network in tests.
- Increment 1 `make check` (`check-1.log`): exit 2, duplicate `--ensemble` argparse flag; corrected.
- Increment 1 `make check` (`check-1b.log`): exit 2, 1,037 passed then new integration fixture helper unpack mismatch; corrected. The targeted follow-up also exposed the fixture's default 2km AIS gate; explicitly set 50m for its hand-calculated >150m separation.
- Increment 1 targeted xView3 pipeline tests (`targeted-1b.log`): exit 0, 3 passed; includes real match/risk/alerts/app loader.
- Logs: `/home/jorobg/Coding/Maris/.hk/scratch/032-xview3-detector/`.
- Increment 1 `make check` (`check-1c.log`): **exit 0, 1,108 passed**, 77.91s.

- Increment 2 targeted: **exit 0, 29 passed** (`targeted-2.log`).
- Increment 2 `make check`: **exit 0, 1,116 passed**, 80.13s (`check-2.log`).
- Isolated torch environment: **exit 0**, all six public checkpoints strict-load and produce four 32×32 heads on a 32px CPU fixture (`check-architectures.log`); no GPU or real-scene inference run.

- Increment 3 fake-SSH tests: **exit 0, 10 passed** (`targeted-3.log`); expanded xView3 suite **exit 0, 39 passed** (`targeted-3b.log`).
- `bash -n scripts/a5000.sh`, runner `--help`, and real-scene handoff `--fixture`: **exit 0**. No real SSH/GPU/scene job started.
- Increment 3 `make check`: **exit 0, 1,126 passed**, 89.86s (`check-3.log`).
- Final recheck after correcting hybrid length/position provenance and including rendering in runtime/RSS: **exit 0, 1,126 passed**, 89.92s (`check-3b.log`). All three increments are green; stopped at the requested increment budget.

## Deviations
- **Fixed — task 033 Q1 / installation blocker:** no review or inspect file exists in this worktree; the user's 15:37 failure report is the finding. The remote interpreter now imports torch and checks CUDA before installing anything, probes detector package imports, skips installation when all import, and installs only missing requirements. PyPI uses `torch==2.9.1`, which accepts the existing `2.9.1+cu128` build without upgrade/reinstall flags; only absent torch is installed from the cu128 index. Existing torch without CUDA fails before installing or computing. Fake SSH executes this bootstrap with fake imports/installer.
- **Fixed — updated A5000 ensemble/hardware finding:** runner defaults to full; `CUDA_VISIBLE_DEVICES` selects exactly one GPU per scene, tested on GPU 0 and GPU 1. A5000 cap is 22,000 MiB with batch1/256px tiles; explicit `--gpu-mem 4800` still works. The ordinary detect CLI keeps r34 and its local memory settings.
- **Mechanical handoff edit:** scratch `validate-real-scenes.py` now passes `--ensemble r34` explicitly for its two hybrid comparison runs; its independent full-ensemble smoke run and the exact job command are preserved. The fake-SSH r34 override test covers this invocation; its arithmetic fixture passes.
- **Not-fixed-with-reason — real validation rerun/results:** SSH fails locally on system configuration permissions before connecting, so the authorized job was not restarted here. The exact command is under Next. No new real-scene retention or memory-fit claims are made.
- Fixer edits stay in the requested area, plus this task file, the existing fake-SSH fixture and the existing scratch handoff. No external service, dependency pin, commit or data-output change was needed.
- Hybrid CLI dispatch was explicitly requested in Acceptance despite the older area label saying “method xview3 only”; CFAR math and defaults remain unchanged.
- Mechanical dependency edit: `requirements-xview3.txt` pins timm 1.0.22 and torchvision 0.24.1 for the isolated remote runtime; main `.venv` has no torch installed.
- New hand-calculated fixture `tests/fixtures/xview3_trial/hybrid.json` complements the existing tiny raster fixture; transport fixtures and fake SSH/rsync are under the same fixture directory.
- GPU inference, five-ship retention and 0FF7 survivor measurements remain for the command-center job, as required for long work; CPU architecture compatibility and transport behavior are verified.

## Questions
None. Task 033 Q1 is answered **yes** by the user's supplied failure receipt; the installation blocker is fixed. Run the following command from the command center with working SSH to collect real-scene evidence.

## Next
Two fixer increments are green; no third implementation increment is needed. SSH is unavailable in this session (see Receipts). Command center runs the same validation job command:

```sh
scripts/hk job start xview3-032-validate --mem 10G -- /home/jorobg/Coding/Maris/.venv/bin/python -B /home/jorobg/Coding/Maris/.hk/scratch/032-xview3-detector/validate-real-scenes.py
```

The handoff creates a fresh scratch evidence root, symlinks source rasters and cached models, runs explicit r34 hybrid on A1F4 and 0FF7, then full xView3 on A1F4 in an independent root. Each invocation uses one selected GPU (default 0, `--gpu 1` selects the other card), with the scenes run sequentially. Existing shared scene outputs are preserved. It writes `hybrid-validation.summary.json` and asserts all five A1F4 historical CFAR centres remain within 100m of retained CFAR centres. Read measured GPU/RSS fields before claiming memory fit or retention; no held-out metrics are claimed. The historical 0FF7=169 count remains separate from today's CFAR proposals.

Direct runner examples (require an output-free local run directory):

```sh
scripts/a5000.sh SCENE --gpu 0
scripts/a5000.sh SCENE --method hybrid --gpu 1
scripts/a5000.sh SCENE --ensemble r34 --gpu 1 --gpu-mem 4800
```

A5000 defaults: full ensemble, one selected GPU, 22,000 MiB torch allocator cap, batch1, 256px tiles/64px overlap. Both cards are available according to the user's update; no other user's processes were touched. The shared remote CUDA venv and weight cache persist; owned scene/work files are cleaned on success or failure. Working installed dependencies are reused; missing ones use repository pins and the public torch-version constraint. Existing remote scenes still refuse overwrite.

## Ensemble provenance

All checkpoints cached at `$MARIS_DATA/models/xview3_trial/`. Total **1,732,291,640 bytes**, below 3 GB.

| Name | Bytes | SHA-256 |
| --- | ---: | --- |
| `val_only_TimmUnet_nfnet_l0_99_xview` | 177598715 | `cdf825f3d6703e35e065334af77a98e4d2d017a32f620b0d3a136dfc6c782c66` |
| `val_only_TimmUnet_resnet34_77_xview` | 96924161 | `e8996b174d0e8f352a6e4a9f7bf84f3cf5dbcb418498b4cead403aa687b8fda8` |
| `val_only_TimmUnet_tf_efficientnetv2_l_in21k_77_xview` | 483907757 | `dd2bcea469d06cf6c496b7a0e943963d5a861aa1314937ddf9a3a705e75b5e25` |
| `val_only_TimmUnet_tf_efficientnetv2_l_in21k_99_last` | 483907757 | `3ee0bbd777294dfb5dccd400398204c60d79d126e6e1204a079a1cd40320a66a` |
| `val_only_TimmUnet_tf_efficientnetv2_m_in21k_99_last` | 224225497 | `66c652f2c5420edea9d90b3e51c2d670c132ec67de06e34aa03f41cd3172229d` |
| `val_only_TimmUnet_tf_efficientnet_b7_ns_77_xview` | 265727753 | `fdbd4e1813ce8219ab0b8c22616729bdb04fc7fe1e081b96b055ed644e7bec83` |

Source: [public weights release](https://github.com/selimsef/xview3_solution/releases/tag/weights). Equal per-pixel means after class sigmoid, before quantisation/components follow [upstream inference lines 60–77](https://github.com/selimsef/xview3_solution/blob/558c15a979f889851b86a797518268944866e820/inference/run_inference.py#L60-L77). No TTA. Main inference makes no network calls. Bounded public cache retrieval succeeded; API/source receipts and calculated hashes are in scratch.
