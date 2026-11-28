# 033-operate-detectors

**Title.** Run the detector comparison end to end (local + A5000) and write the result
**Size.** M
**Status.** merged 0ee31c98
**Area.** docs/research/detector-comparison.md, .hk/scratch/033/ (no code changes; file a Question if code must change)
**Secrets.** CDSE_S3_ACCESS_KEY, CDSE_S3_SECRET_KEY

## Goal

The command center (Claude) is out of usage. Finish the paused agenda in docs/now.md ("Agenda") yourself, using only existing CLIs and `scripts/hk job start` (memory caps; never kill processes by pattern; never touch other users' processes on the A5000).

## Acceptance

1. Wait for job xview3-032-validate (started 15:40) and record its result.
2. Recalibrate S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 with the merged 004 fix (command in docs/now.md Agenda step 1), then `python -m maris.run --scene <0FF7> --force preprocess`.
3. On both scenes (…A1F4 and …0FF7) run detect with methods cfar, xview3 (r34) and hybrid into separate tagged outputs (never overwrite), plus `scripts/a5000.sh <scene>` once to prove the A5000 path (GPU memory ~5 GB free per card: another user's llama server holds the rest; do not touch it).
4. Write docs/research/detector-comparison.md: per scene and method, count, overlap, AIS recall (≥1 km offshore), and 6–12 crop observations, with file paths as evidence. "Not checked" where you could not check.
5. If labels exist in the Drive "Returned labels" folder copy (data/labels/), run `maris.labelkit collect` and `maris.accuracy` per method; otherwise say none returned.

## Approach

1. Completed earlier: preflight/history and fixture checks (1131 passed). Command center has since fixed A5000 and recalibrated 0FF7; verify its current files without rerunning or overwriting them.
2. Preserve current CFAR baselines; stage isolated method-tagged data roots using official scene IDs; attempt local r34 inference and prepare safe local/A5000 job commands. Record GPU/job limitations honestly. Run `make check` with existing tiny detector fixtures.
3. Recompute available overlaps/offshore AIS using existing comparison helpers; generate fresh crop grids, inspect 6–12 panels, incorporate A5000 evidence as it lands, check incoming labels/evaluate if present, and rewrite the report. Run `make check` with existing comparison/evaluation fixtures, update receipts and Next, then stop.
Operational scripts/evidence only under `.hk/scratch/033/`; large outputs under shared data. No package/config/test changes; no SSH from this sandbox.

## Receipts

- Increment 3 `make check` — **exit 0, 1167 passed**, 3141 warnings, 101.29 s; `.hk/scratch/033/increment-3-make-check.log`. All three budgeted increments now checked green; no tests changed, weakened or skipped. Report remains explicit about missing local inference.
- Final comparison operation — **exit 0**, `.hk/scratch/033/review-4/comparison.json` plus fresh grids. Baseline hashes, source paths, detection hashes, final A5000 `last_exit=0`, and still-empty incoming labels verified; `.hk/scratch/033/evidence-verification.log`. No `maris.evaluate` run because no returned files exist.

- Current `xview3-032-validate` — **exit 0 at 2026-11-28T14:48:34Z**, both hybrid scenes and six-model A1F4 smoke complete. Full A1F4 count **5**, overlap **5**, AIS **4/4**, runtime 50.64 s, GPU reserved 1974 MiB, RSS 2375.34 MiB. Final state/log copied to `.hk/scratch/033/a5000-validation-final.{state.json,log}`. Final recomputation/crops: `.hk/scratch/033/review-4/comparison.json`; twelve current-raster observations documented. This supersedes earlier pending entries below.

- 0FF7 A5000 hybrid returned: **1503 detections; 109 proposals, 75 kept, 34 removed, 1428 added**, one-to-one ≤150m overlap **75**, 34 CFAR-only, 1428 hybrid-only. Zero AIS rows means recall undefined. Runtime 824.84 s, 315.99 s inference, 202 MiB GPU reserved, 1798.27 MiB RSS. Fresh hybrid crop grid inspected; weak/linear-texture additions need labels, not an accuracy claim. Updated comparison `.hk/scratch/033/review-3/comparison.json`; full-ensemble smoke/terminal exit was pending at that check; final exit 0 is recorded above.

- Existing 031 GPU overlay verified: torch **2.9.1+cu128**, timm **1.0.22**, **CUDA false, device count 0**. Both scene commands retried with that overlay — **exit 1**, `CUDA unavailable; run the trial as a command-center GPU job`. Hybrid overlay preflight — **exit 1**, before CFAR. This isolates the blocker to unavailable sandbox GPU access; no dependency installation or code fix is needed. `.hk/scratch/033/{local-overlay-gpu.log,local-attempts.json}`.
- Increment 3 comparison fixture smoke — **exit 0**: existing `tests/fixtures/xview3_trial/cases.json`/README hand expectations (overlap 1; overall recalls 2/3 vs 1/3; ≥50m recall 1/2). `.hk/scratch/033/comparison-fixture.log`. Recomputed current-baseline/offshore AIS comparisons with existing helpers; fresh crop grids in `.hk/scratch/033/review-2/`.
- Current A5000 validation restarted **2026-11-28T14:25:50Z**, evidence `.../.hk/scratch/032-xview3-detector/evidence-dmicvw_7/`. A1F4 hybrid returned: **5/5 proposals kept, 0 removed, 0 added**, count 5, overlap 5, recomputed AIS 3/4; 202 MiB GPU reserved. 0FF7 was still processing at that check; final completion is recorded above. Prior dependency failure is historical; launcher fixed by a607dca per command center.

- Increment 2 `make check` — **exit 0, 1167 passed**, 3141 warnings, 110.23 s; `.hk/scratch/033/increment-2-make-check.log`. Existing tiny detector/hybrid/A5000 fixtures exercised; no tests changed or skipped.

- Resume preflight: 0FF7 `grd.summary.json` now says `thermal_noise_removal: partial`; sampled VV at 29.8E,45.12N = **0.0537769981**, current CFAR count **109**. A1F4 baseline count **5**, but its historical summary lacks current guard keys. Baselines copied with SHA256 receipts to `/home/jorobg/Coding/Maris/data/experiments/033-operate-detectors-20261128-resume/baseline-cfar/`; shared artifacts untouched.
- Both local `maris.detect --method xview3 --ensemble r34` attempts — **exit 1**, `No module named 'torch'`; hybrid GPU preflight — **exit 1** before its expensive CFAR pass. `/dev/nvidia*` absent; `nvidia-smi` cannot communicate with driver. Shared `.venv` has no torch. No package installation attempted because it cannot supply a missing GPU device. Commands/logs: `.hk/scratch/033/local-attempts.json`.
- Resume capped-job probe `systemd-run --user --scope ... /usr/bin/true` — **exit 1**, user scope bus unavailable; `.hk/scratch/033/resume-systemd.log`. No SSH attempted in this resume.
- Stage operation — **exit 0**, five independent method-tagged roots prepared without replacement; `.hk/scratch/033/operate.py --stage`. Long local/remote commands are prepared for command-center hk jobs.

**Prior session history (before command-center repair/recalibration):**

- Existing `xview3-032-validate` finished **exit 1 at 2026-11-28T13:37:00Z** (started 13:35:46Z / 15:35 Sofia). A5000 `uv pip install` could not resolve constrained `torch==2.9.1+cu128` using only PyPI while installing `timm==1.0.22`; inference never ran. Source: `/home/jorobg/Coding/Maris/.hk/jobs/xview3-032-validate/{state.json,log}`; copied into `.hk/scratch/033/preflight-evidence.json`.
- Harmless `scripts/hk job start detector-033-preflight --mem 128M` returned a PID/exit 0 but the job immediately became `DEAD exit=None`, without a child log. Direct capped `systemd-run ... /usr/bin/true` — **exit 1**, user bus connection `No data available`, including with explicit existing bus address. No uncapped scene run substituted.
- Read-only A5000 GPU query via default `ssh` — **exit 255**, `Bad owner or permissions on /etc/ssh/ssh_config.d/20-systemd-ssh-proxy.conf`; this session never reached the remote host.
- Existing available detection GeoJSON counts/provenance agree with saved trial summaries. Historical A1F4 CFAR/xView3 counts 5/5, overlap 5, AIS proxy 3/4 vs 4/4; historical 0FF7 169/53, overlap 10, AIS denominator 0 (undefined recall). 0FF7 historical CFAR GeoJSON is currently absent. No historical metrics relabelled as fresh results.
- Ten existing crop panels visually inspected; observations and full evidence paths in `docs/research/detector-comparison.md`. No returned held-out labels in local `data/labels/`; the only file explicitly describes Codex tuning/inspection, so collect/accuracy was not run against it.
- Increment 1 `make check` attempt 1 — **exit 143**, interrupted before a pytest result (no assertion failure printed); `.hk/scratch/033/increment-1-make-check.log`. Retry — **exit 0, 1131 passed**, 3129 warnings, 91.32 s; `.hk/scratch/033/increment-1-make-check-retry.log`. No tests changed, skipped or weakened. This validates existing fixture behavior; it does not prove real inference or repair host connectivity.
- `git diff --check` — **exit 0**.

## Deviations

- No package/config/test changes, dependency installation, SSH, remote process operations, commits, servers or raw-data downloads. Task file updated as required; scratch operational scripts and derived evidence only. Current CFAR baseline artifacts preserved as hashed copies; shared original outputs unchanged.
- Recalibration/full pipeline and launcher repair were completed by command center before this resume; verified locally rather than repeated. This sandbox lacks NVIDIA devices and a user-systemd bus, so fresh standalone CFAR/local r34/local hybrid could not be completed here. Ready host job commands below replace those blocked operations; missing results are “Not checked.”
- Reused existing tiny fixtures/tests instead of adding out-of-area test files for an operations/docs-only task. Earlier first-session failed commands and test receipts above retained as history.

## Questions

- **Q1 resolved:** A5000 launcher repair merged (a607dca) and recalibration completed, as supplied by command center. No out-of-area code change remains requested.
- **Q2 — environment differs from requested local GPU access:** Can the command center execute the prepared local job on the host where the RTX 3060 Ti is exposed, using the existing 031 overlay? **Recommended answer: yes; run the first Next command.** This sandbox has no `/dev/nvidia*`; the correct CUDA runtime reports zero devices. Installing torch in the shared `.venv` will not solve device access. Long runs belong in capped hk jobs (AGENTS §14). No further permission is needed for the prepared operations; this is a host capability handoff.

## Next

From the **command-center host**, run the remaining local comparison sequentially (both scenes × CFAR/r34/hybrid; existing method roots are empty; no output replacement):

```sh
cd /home/jorobg/Coding/Maris-wt/033-operate-detectors
MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/hk job start detector-033-local --mem 10G -- sh /home/jorobg/Coding/Maris-wt/033-operate-detectors/.hk/scratch/033/local-job.sh
```

`xview3-032-validate` has exited 0 and released its global A5000 lock. Run standalone r34 on both scenes through the fixed launcher (GPU 0, 22,000 MiB allocator budget). Do not overlap with any subsequent A5000 launcher job; no remote process cleanup is authorized:

```sh
cd /home/jorobg/Coding/Maris-wt/033-operate-detectors
MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/hk job start detector-033-a5000-r34 --mem 10G -- /home/jorobg/Coding/Maris/.venv/bin/python -B /home/jorobg/Coding/Maris-wt/033-operate-detectors/.hk/scratch/033/operate.py --run xview3 --a5000
```

The wrapper expands, for each official scene, to `scripts/a5000.sh SCENE --method xview3 --ensemble r34 --data /home/jorobg/Coding/Maris/data/experiments/033-operate-detectors-20261128-resume/a5000-xview3-r34 --gpu 0 --gpu-mem 22000`. It records commands/exits in each isolated scene directory. The local wrapper uses `/home/jorobg/Coding/Maris-wt/031-xview3-trial/.venv-xview3/bin/python -m maris.detect --scene SCENE --method METHOD --ensemble r34` with one isolated `MARIS_DATA` per method.

When the remaining local/standalone-r34 outputs return, refresh counts, offshore AIS and crops into a **new** evidence directory, then update the report from its `comparison.json`:

```sh
cd /home/jorobg/Coding/Maris-wt/033-operate-detectors
/home/jorobg/Coding/Maris/.venv/bin/python -B .hk/scratch/033/compare.py --out .hk/scratch/033/review-after-local
```

If files arrive in `data/labels/incoming/`, evaluate each isolated method root (and `E` from the report for returned A5000 hybrid), with a fresh `--out` per root; `maris.evaluate` collects automatically. Example for the preserved CFAR baseline:

```sh
cd /home/jorobg/Coding/Maris-wt/033-operate-detectors
MARIS_DATA=/home/jorobg/Coding/Maris/data/experiments/033-operate-detectors-20261128-resume/baseline-cfar /home/jorobg/Coding/Maris/.venv/bin/python -B -m maris.evaluate --incoming /home/jorobg/Coding/Maris/data/labels/incoming --methods cfar --out /home/jorobg/Coding/Maris/data/experiments/033-operate-detectors-20261128-resume/evaluation-baseline-cfar
```

Do not score the Codex tuning JSON as a held-out returned set. No fourth implementation increment is authorized; remaining commands are command-center operations and evidence refreshes.
