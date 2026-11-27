# 004-grd-lab

**Title.** Whole GRD download from EODATA S3 and calibration to sigma0, runnable on the CDSE lab
**Size.** M
**Status.** merged 3318c1fd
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

1. Parse legacy and modern range/azimuth noise XML, subtract DN power noise before calibration, require matched noise components and mark outputs honestly. Hand-calculated tiny fixtures first fail, then prove range/azimuth interpolation, clipping, nodata and provenance. Run `make check`.
2. Add exact per-block row ranges to the summary; a synthetic VV column crossing LUT lines and block edges proves continuous values and one visit per row. Check cached real-scene metadata for the reported line; record limits and an exact preserved-output rerun command. Run `make check`.

## Receipts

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

- Inspection finding 1 — **fixed**: modern range × per-swath azimuth noise and legacy range-only noise are subtracted from DN² before sigma0 calibration; corrected power is clipped at zero, source nodata stays NaN. Matched noise XMLs are required and already-corrected inputs are rejected. Full-scene visual confirmation remains in Next.
- Inspection finding 2 — **not-fixed-with-reason (real-scene line diagnosis/visual clearance)**: no measurement TIFF is cached here and the prompt forbids downloading it in-session. All 27 VV calibration vectors are numerically identical (all samples and pixel coordinates), ruling out a calibration-LUT line discontinuity for this scene. Synthetic full-column tests prove continuity through LUT rows and all 32/64/128-row block boundaries, including partial final blocks; every pixel is processed exactly once. There is no demonstrated block seam to change. The cause of the observed line remains unconfirmed until the corrected full-scene rerun; retain the measurement cache for that investigation.
- Inspection finding 3 — **fixed**: summary records `thermal_noise_removal=applied`, the noise method, and the actual half-open row range of every successfully written 2-D block for each polarisation, in row-major order. TIFF tags and quicklook also state correction status.
- Fix changes stay in the assigned area plus this required task update. No dependencies added or changed. The original mechanical `config.yaml` addition remains part of the original implementation; no config edits in this fix session.

## Questions

None requiring user input. Recommendation: command center runs the exact job below, verifies both panels and the VV line near 45 N, and keeps the raw files until that check passes. Terrain correction is still not applied.

## Next

Command center: commit through `hk`, deploy, upload the existing catalogue, and run the inspected **S1D 2026-11-24** scene. The new `grd-noise-check` data directory preserves existing run outputs; the job retains raw measurements for the VV-line investigation. If that new output already exists, preserve it and choose another new directory (the CLI refuses overwrites). Credentials must already be supplied to the lab job environment; no credentials are embedded below.

```sh
scripts/hk lab deploy 004-grd-lab
scripts/hk lab put /home/jorobg/Coding/Maris/data/scenes.json mystorage/maris-data/scenes.json
scripts/hk lab bg grd-noise-20261124 'MARIS_DATA="$PWD/../maris-data/grd-noise-check" conda run --no-capture-output -n geo python -m maris.grd --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7.SAFE --catalogue "$PWD/../maris-data/scenes.json" --workdir "$HOME/maris-grd-raw"'
```

Inspect `mystorage/maris-data/grd-noise-check/runs/S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7.SAFE/grd.summary.json` and `grd.png`. Expect noise removal applied, no VH swath/azimuth bands and no full-width VV line. If the line remains, compare a measurement-space VV column against its DN², noise and corrected sigma0 before attributing it to a burst or external interference. Full-scene processing, lab deployment and jobs were not run in-session.
