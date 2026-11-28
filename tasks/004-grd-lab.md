# 004-grd-lab

**Title.** Whole GRD download from EODATA S3 and calibration to sigma0, runnable on the CDSE lab
**Size.** M
**Status.** merged 002faf87
**Area.** maris/grd.py, requirements-lab.txt, requirements.txt, tests/test_grd.py, tests/fixtures/grd/
**Secrets.** CDSE_S3_ACCESS_KEY, CDSE_S3_SECRET_KEY

## Goal

Whole-sea runs need whole scenes, more than the Sentinel Hub quota allows. Download the full GRD next to the archive on the lab, calibrate it, and keep only `sigma0.tif`.

## Acceptance

- `python -m maris.grd --scene <product name>` downloads the product's `measurement/*.tiff` and `annotation/calibration/*.xml` and `annotation/*.xml` files (not the whole SAFE) from `s3://eodata/<S3Path from scenes.json>` at endpoint `https://eodata.dataspace.copernicus.eu` with boto3, into `--workdir` (default `$MARIS_DATA/raw/grd/`).
- Calibrates DN to sigma0 with the calibration LUT (sigma0 = DN² / A², bilinear interpolation of the sparse LUT over lines and pixels), georeferences with the GCPs from the measurement TIFF, warps to EPSG:4326 at about 10 m, and writes `$MARIS_DATA/runs/<scene>/sigma0.tif` (VV, VH linear, nodata NaN), `grd.summary.json` (bytes downloaded, seconds, output size) and `grd.png`. `--delete-raw` removes the downloaded files after a successful write.
- No SNAP: numpy, rasterio, GDAL warp via rasterio. Memory: process in blocks so a full scene fits in 16 GB (the lab's limit); state peak memory measured on the fixture in the summary.
- `requirements-lab.txt` lists what the lab's `geo` kernel lacks (boto3 is present there).
- Tests: a synthetic 200 × 300 DN image with a 3 × 3 calibration LUT and 4 GCPs; expected sigma0 values computed by hand at three pixels; georeference corners checked.
- Next: the exact `hk lab deploy` and `hk lab bg` commands for one scene.

## Approach

1. Resume WIP 4ae53df: retain the two green increment receipts; finish only increment 3 within the original three-increment budget.
2. Measure existing exact-zero counts by band and annotation-defined IW sub-swath; compare calibrated noise with ESA NESZ and trace the VV anomaly using cached metadata (no measurement download or full rerun).
3. Increment 1: regression for nonpositive corrected power; replace silent zero with NaN and a recorded reason/count, preserving source nodata; run `make check`.
4. Increment 2: isolate range interpolation within each azimuth/swath rectangle, including one-sided extrapolation at swath joins; prove on a discontinuous synthetic annotation; run `make check`.
5. Increment 3: guard implausible annotated noise per swath, retain calibrated signal with explicit skipped-correction provenance, and test independent polarisation decisions; run `make check`. Record dispositions and exact move-aside/recalibration command.

## Receipts

- Fixer increment 3 (final): `make check` — **exit 0, 1078 passed**, 83.20 s. Full log: `/home/jorobg/Coding/Maris/.hk/scratch/004-grd-lab/fix-increment-3-check-final.log`. Completes the original three-increment budget; increments 1–2 receipts retained below. Only existing upstream warnings; no tests skipped or weakened. `git diff --check` — exit 0.

- Resumed increment 3 regression **failed before** against `4ae53df^` (expected `partial`, old implementation reported `applied`); exit 1. Log: scratch `fix-increment-3-before.log`. The WIP implementation already contains the guard; this session completes its validation and integration.
- Initial resumed GRD checks: **3 failed, 29 passed** because the old block tracer counted sparse LUT assessment probes as image blocks. Replaced it with tracing of successfully written windows; all per-pixel coverage and independent column-value assertions remain. Targeted recheck: **32 passed**, exit 0.
- First increment 3 `make check`: **exit 2, 1 failed, 963 passed**, 75.94 s (`fix-increment-3-check.log`). The newly merged scene-ID integration fixture used A≈2 with the physical -20 dB default; supplied its existing hand-arithmetic fixture with the same test-only 20 dB limit as the GRD unit fixtures. Its exact (100−4)/4 and canonical-tag assertions are unchanged; both calibrated/warped cases pass.
- Cached XML assessment with the actual configured -20 dB guard: VV IW1 **applied** (maximum -21.7589 dB), IW2 **skipped** (-11.7120 dB), IW3 **skipped** (+11.2546 dB); VH all **applied** (maxima -23.9476, -25.8220, -22.3799 dB). Receipt: scratch `final-noise-assessment.json`, exit 0, no network requests.
- Read-only comparison of existing rasters at (29.8 E, 45.12 N): pre-correction VV **0.0537769981**, current corrected VV **0.0**; VH **0.0021577983 → 0.0012166348**. Together with the excessive VV annotated noise, this isolates destruction of valid VV signal to subtraction/zero-clipping; source measurements are not available for a new full-scene calibration here.
- Exact recalibration wrapper: scratch `recalibrate.sh`, `sh -n` and tiny temporary-file smoke test — **exit 0**. Verified archival precedes invocation, exact scene/CLI arguments, preservation of other step outputs, and refusal when a GRD lock exists. The full-scene job was not launched.

- Fixer increment 2: discontinuous-swath regression **failed before** (109 expected vs 333,405 from cross-swath blending); `make check` — **exit 0, 1076 passed**, 88.98 s. Full log: scratch `fix-increment-2-check.log`. Range interpolation/extrapolation now uses only samples within the applicable swath rectangle.

- Fixer increment 1: three regressions **failed before** the fix (old zero-clipping, missing reason/counts); `make check` — **exit 0, 1075 passed**, 83.42 s. Full log: scratch `fix-increment-1-check.log`. Nonpositive residuals are NaN; source nodata and residual counts are separate in TIFF tags and summary.

- 28 Nov 13:25 inspection audit (existing corrected raster, read-only): **VV 141,682,505 / 426,282,992 finite pixels = 33.236725% exact zero; VH 9,827,382 / 426,282,992 = 2.305366%**. Annotation-defined swaths, assigned using the annotation GCPs and nearest-neighbour TPS warp onto the existing output grid:

  | Band | IW1 zero / finite (%) | IW2 zero / finite (%) | IW3 zero / finite (%) |
  | --- | --- | --- | --- |
  | VV | 0 / 143,936,130 (0%) | 8,591,792 / 149,244,431 (5.756859%) | 133,090,534 / 133,102,054 (99.991345%) |
  | VH | 2,722,765 / 143,936,130 (1.891648%) | 2,249,686 / 149,244,431 (1.507384%) | 4,854,891 / 133,102,054 (3.647495%) |

  Denominator excludes NaN outside the footprint; counts include all finite land/sea pixels, not a sea-only sample. At swath edges, warp resampling and assignment account for the small difference between the all-pixel count and the sum of swath counts. Reproduces both reported samples: (29.8,45.12) VV=0, VH=0.001216635; (30.6,45.2) VV=0.020803312.
- Audit script and full JSON: `/home/jorobg/Coding/Maris/.hk/scratch/004-grd-lab/audit_zero_regions.py`, `zero-region-audit.json` (exit 0). Uses existing raster and six cached XMLs only; **zero network/data-download requests**. Original raw measurements were deleted (`delete_raw_requested=true` in the old summary).
- Root cause: matched VV source noise values themselves are excessive in IW2/IW3, then `max(DN²-noise,0)` destroys the signal. Sparse-grid median noise/A²: VV IW1 **−25.85 dB**, IW2 **−14.77 dB**, IW3 **+5.12 dB**; VH **−26.58, −28.67, −29.46 dB**. Full ranges in audit JSON. This rules out a polarisation swap or missing azimuth factor (factors are about 1.00–1.14); it does not prove the physical source of the bad annotation. ESA's [thermal denoising note v2.2, §3.1 and §6.6](https://sentiwiki.copernicus.eu/__attachments/1673968/DI-MPC-TN-MPC-0392%20-%20Thermal%20Denoising%20of%20Products%20Generated%20by%20Sentinel-1%20IPF%202024%20-%202.2.pdf) gives the −22 dB NESZ requirement (the IW profile varies below it), and documents RFI-contaminated noise estimates causing excessive subtraction. **RFI contamination is the supported inference here, not a verified instrument diagnosis.**

- Fix increment 1: noise regression tests failed before implementation (six failures: missing parser and unguarded/no-op correction); `make check` — exit 0, **262 passed**. Covers modern range × azimuth DN power subtraction, legacy range-only XML, clipping/nodata, matching polarisation/acquisition time, already-corrected rejection, recorded live-format samples, and corrected TIFF/summary provenance. Existing upstream warnings only.
- Fix metadata probe: one S3 listing and six XML GETs, **6,310,310 bytes**, for the inspected S1D scene; cached in `$MARIS_DATA/raw/grd/fixture-source/<product>/`. No measurement TIFFs fetched. Both annotations say `thermalNoiseCorrectionPerformed=false`; noise has 26 range vectors and three azimuth vectors with inclusive column spans 0–8902, 8903–17719, 17720–26090, covering rows 0–16692.

- Increment 1: `make check` — exit 0, 129 passed (S3 selection, paging, cache reuse, path guards and interrupted-download fixture tests).
- Increment 2: `make check` — exit 0, 133 passed (three hand-calculated sigma0 values, live-format XML, four GCPs, warped bounds, 10 m resolution, VV/VH order and nodata). NumPy 2.5/rasterio emitted upstream masked-array deprecation warnings.
- Increment 3: `make check` — exit 0, 141 passed (fresh-process offline CLI, PNG/TIFF/summary provenance, measured RSS, failed-run raw preservation, cache retry, successful cleanup, output/lock guards and mislabelled/missing-component failures). Upstream NumPy/rasterio deprecation warnings remain; no tests skipped or weakened.
- Fresh-process 200 × 300 fixture: peak RSS **282.914 MiB**, runtime **0.383 s**, **242,698 bytes** downloaded from fake S3, **306,871-byte** sigma0 TIFF. Summary records process-lifetime high-water RSS including imports; full-scene peak has not been measured. Calibration uses bounded blocks; GDAL cache 128 MiB, warp budget 64 MiB, one warp thread.
- Fixture summary and PNG retained at `/home/jorobg/Coding/Maris/.hk/scratch/004-grd-lab/fixture-evidence/`. PNG inspected: correct VV/VH axes and provenance; synthetic sigma0 exceeds the configured 0 dB display maximum, so the image saturates white as expected. Pixel-value tests establish calibration independently. These synthetic outputs are not real scene detections or pitch metrics.
- CLI `python -m maris.grd --help` and `git diff --check` — exit 0. The complete cached live calibration XML also parses: 27 vectors, 648 samples/vector, lines 0–17358, pixels 0–25854. All repository fixtures total 31,035 bytes.
- Live: one S3 listing and one 1,016,400-byte calibration XML GET at the allowed EODATA endpoint; original cached in `$MARIS_DATA/raw/grd/fixture-source/`; a small excerpt is the parser fixture. No measurement data downloaded.

## Deviations

- Inspection finding 1 (missing thermal noise removal) — **fixed**: modern range × per-swath azimuth noise and legacy range-only noise are subtracted before sigma0 calibration. Swath-local interpolation/extrapolation prevents blending at joins. Invalid source samples stay NaN; nonpositive residuals now become NaN with `nonpositive_noise_residual_pixels` and an explicit reason, rather than silent zero. This supersedes the inspection's original zero-clipping suggestion.
- VV zero-region blocker — **fixed in code; full-scene confirmation pending**: matched VV IW2/IW3 noise/A² is implausible, independently of VH. A configured per-region plausibility guard retains DN²/A² in those regions and records their bounds, measured noise level, skipped status and reason in summary/band tags; the overall status is `partial` and quicklook panels name skipped swaths. **Retained data there is uncorrected sigma0, not a repaired noise estimate.** Accepted regions remain corrected. Synthetic regression checks independent VV/VH decisions, exact values, NaN counts and absence of zero output. No physical RFI diagnosis is claimed.
- Inspection finding 2 (real-scene VV line diagnosis/visual clearance) — **not-fixed-with-reason**: the original raw measurements were deleted and long scene downloads/reruns belong to command-center jobs. All 27 cached VV calibration vectors are identical; full-column tests verify the hand-calculated curve and every successfully written pixel exactly once through LUT rows and 32/64/128-row block boundaries. No demonstrated calibration/block seam remains to change. Recommend the rerun below and retaining raw measurements for any remaining line investigation.
- Inspection finding 3 (noise status/block ranges) — **fixed**: summary records actual correction status, per-swath decisions, per-polarisation calibration-quality counts and every half-open processed block row range. Those quality counts refer to measurement-space pixels before warp, not resampled output pixels. TIFF tags and quicklook state partial/skipped correction honestly.
- Mechanical edit outside the assigned area: **one test-only config assignment in `tests/test_scene_id.py`**, required by the newly merged GRD integration fixture's unphysical A≈2 scale. No expected values or assertions were relaxed. WIP already adds `grd.noise_max_nesz_db` to `config.yaml`; no additional config or dependency changes in this continuation. The scratch recalibration script is outside tracked source and contains no credentials.

## Questions

None requiring user input. Recommendation: command center runs the job below and verifies both panels, the reported sample and the VV line near 45 N before reusing downstream products. Terrain correction is still not applied.

## Next

Run from this fixed worktree. This exact command starts a command-center job, passes the existing CDSE credentials by name, **moves the three existing GRD outputs into a fresh `grd-before-noise-guard.XXXXXX/` directory first**, then recalibrates the same canonical scene. It preserves every other step's files and retains raw measurements (no `--delete-raw`). Those downstream files still reflect the previous calibration and need regeneration before comparison/pitch use. The script refuses an active `.grd.lock`. No whole-scene work or real-output move was run in this session.

```sh
cd /home/jorobg/Coding/Maris-wt/004-grd-lab
MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/hk job start grd-recal-20261124 --mem 12G --env CDSE_S3_ACCESS_KEY,CDSE_S3_SECRET_KEY -- sh /home/jorobg/Coding/Maris/.hk/scratch/004-grd-lab/recalibrate.sh /home/jorobg/Coding/Maris/.venv/bin/python
```

Lab alternative: command center commits through `hk` before deploying (deploy archives committed code). The same tested script moves aside existing lab outputs before recalibration; credentials must already be supplied in the lab environment.

```sh
scripts/hk lab deploy 004-grd-lab
scripts/hk lab put /home/jorobg/Coding/Maris/data/scenes.json mystorage/maris-data/scenes.json
scripts/hk lab put /home/jorobg/Coding/Maris/.hk/scratch/004-grd-lab/recalibrate.sh mystorage/maris-recalibrate.sh
scripts/hk lab bg grd-recal-20261124 'MARIS_DATA="$PWD/../maris-data" sh "$PWD/../maris-recalibrate.sh" conda run --no-capture-output -n geo python'
```

Inspect `runs/S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7/{grd.summary.json,grd.png,sigma0.tif}` under the chosen data directory. Expect overall `thermal_noise_removal=partial`, VV IW2/IW3 skipped explicitly, VV IW1/VH fully corrected, and nonpositive residuals recorded as NaN with counts. Check VV at (29.8 E,45.12 N) is positive (previous uncorrected value ≈0.053777; exact equality after warp is not promised), count zero/NaN by band, and inspect any remaining VV line. If it remains, compare a measurement-space VV column against DN², annotated noise and corrected sigma0 before attributing a physical cause.
