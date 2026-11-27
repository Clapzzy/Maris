# 004-grd-lab

**Title.** Whole GRD download from EODATA S3 and calibration to sigma0, runnable on the CDSE lab
**Size.** M
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
