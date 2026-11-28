# 039-xview3-investigate

**Title.** Why xView3 fires on speckle after recalibration, and settings that fix it
**Size.** S
**Status.** ready
**Area.** maris/xview3_trial.py (settings/normalisation only), config.yaml (xview3 keys), docs/research/detector-comparison.md, tests/test_xview3*.py
**Secrets.** none

## Goal
On the recalibrated S1D_..._0FF7 (004 fix: affected VV swath keeps *uncorrected* sigma0, see grd.summary.json "partial" thermal-noise flags), xView3 proposes 3,139 candidates (53 on the old calibration). Crop check (tasks/006-cfar.inspect.md, last section): xView3-only additions are empty speckle; the hybrid also removes real CFAR ships. On A1F4 everything agrees (5 ships). Find the cause and the fix, or conclude xView3 must not be used on such rasters.

## Acceptance
- Hypotheses to test, each with numbers: (a) tile size: A5000 used 256 px tiles with 64 px overlap vs the original solution's tile/stride (read third_party/xview3_selim inference code); (b) normalisation: (dB+40)/15 on uncorrected-noise pixels; compare the dB histogram of affected vs unaffected swaths; (c) the noise-guard pixels should be masked for learned detectors (as nodata) rather than passed raw; (d) threshold choice (is_vessel/score).
- Work on CPU-sized windows locally (sandbox has no GPU): pick 4 windows of 1024×1024 px around the hybrid-only clusters and 4 around confirmed ships (coordinates in the inspect file and .hk/scratch/033/review-3 comparison.json in the 033 worktree); run the r34 model on CPU for each setting.
- Deliver: the setting(s) that remove the speckle detections while keeping the real ships, as config defaults; a short section in docs/research/detector-comparison.md with the evidence; the exact A5000 command to re-run both scenes with the new settings.
- make check green.
