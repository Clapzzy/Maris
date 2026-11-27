# 004-grd-lab

**Title.** Whole GRD download from EODATA S3 and calibration to sigma0, runnable on the CDSE lab
**Size.** M
**Status.** fix: inspection findings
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

1. Add guarded S3 product selection/download and pinned dependencies; tiny fake-S3 fixture tests prove selection, cache reuse, and safe paths. Run `make check`.
2. Add sparse calibration LUT interpolation, blockwise DN calibration and GCP warp; a 200 × 300 fixture proves three hand-calculated values, nodata, VV/VH order and corners. Run `make check`.
3. Complete CLI, atomic outputs, quicklook, memory/runtime summary and successful-write-only raw cleanup; offline integration tests prove provenance, failure preservation and cleanup. Run `make check`.
4. Record receipts and exact deploy/background commands for one catalogue scene; no full-scene downloads or lab jobs in-session.

## Receipts

- Increment 1: `make check` — exit 0, 129 passed (S3 selection, paging, cache reuse, path guards and interrupted-download fixture tests).
- Increment 2: `make check` — exit 0, 133 passed (three hand-calculated sigma0 values, live-format XML, four GCPs, warped bounds, 10 m resolution, VV/VH order and nodata). NumPy 2.5/rasterio emitted upstream masked-array deprecation warnings.
- Increment 3: `make check` — exit 0, 141 passed (fresh-process offline CLI, PNG/TIFF/summary provenance, measured RSS, failed-run raw preservation, cache retry, successful cleanup, output/lock guards and mislabelled/missing-component failures). Upstream NumPy/rasterio deprecation warnings remain; no tests skipped or weakened.
- Fresh-process 200 × 300 fixture: peak RSS **282.914 MiB**, runtime **0.383 s**, **242,698 bytes** downloaded from fake S3, **306,871-byte** sigma0 TIFF. Summary records process-lifetime high-water RSS including imports; full-scene peak has not been measured. Calibration uses bounded blocks; GDAL cache 128 MiB, warp budget 64 MiB, one warp thread.
- Fixture summary and PNG retained at `/home/jorobg/Coding/Maris/.hk/scratch/004-grd-lab/fixture-evidence/`. PNG inspected: correct VV/VH axes and provenance; synthetic sigma0 exceeds the configured 0 dB display maximum, so the image saturates white as expected. Pixel-value tests establish calibration independently. These synthetic outputs are not real scene detections or pitch metrics.
- CLI `python -m maris.grd --help` and `git diff --check` — exit 0. The complete cached live calibration XML also parses: 27 vectors, 648 samples/vector, lines 0–17358, pixels 0–25854. All repository fixtures total 31,035 bytes.
- Live: one S3 listing and one 1,016,400-byte calibration XML GET at the allowed EODATA endpoint; original cached in `$MARIS_DATA/raw/grd/fixture-source/`; a small excerpt is the parser fixture. No measurement data downloaded.

## Deviations

- Mechanical `config.yaml` addition: GRD resolution, block/memory limits, S3 timeouts and quicklook settings. Required by the pipeline's editable-settings contract.
- No other area changes. `requirements-lab.txt` adds matplotlib only; numpy, rasterio, boto3 and PyYAML use the existing geo environment. Matplotlib is not in the supplied geo inventory; no additional live lab package probe was run.

## Questions

None. GCP georeferencing and sigma0 calibration are implemented as requested; terrain correction and thermal-noise removal are explicitly marked as not applied in the TIFF, summary and quicklook.

## Next

Command center: commit through `hk`, then deploy the committed branch, upload the existing catalogue and start one full-scene job. The lab job environment must already supply `CDSE_S3_ACCESS_KEY` and `CDSE_S3_SECRET_KEY`; no credentials are embedded in these commands. `MARIS_DATA` is persistent storage, while downloaded and intermediate GRDs use lab scratch outside `mystorage`.

```sh
scripts/hk lab deploy 004-grd-lab
scripts/hk lab put /home/jorobg/Coding/Maris/data/scenes.json mystorage/maris-data/scenes.json
scripts/hk lab bg grd-20261120-034729 'MARIS_DATA="$PWD/../maris-data" conda run --no-capture-output -n geo python -m maris.grd --scene S1C_IW_GRDH_1SDV_20261120T034729_20261120T034754_010415_014D09_59F7.SAFE --workdir "$HOME/maris-grd-raw" --delete-raw'
```

Inspect `mystorage/maris-data/runs/S1C_IW_GRDH_1SDV_20261120T034729_20261120T034754_010415_014D09_59F7.SAFE/grd.summary.json` and `grd.png` after the job. Full-scene downloads, lab deployment and background jobs were not run in-session.
