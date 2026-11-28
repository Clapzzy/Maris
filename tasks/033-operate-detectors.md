# 033-operate-detectors

**Title.** Run the detector comparison end to end (local + A5000) and write the result
**Size.** M
**Status.** ready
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
