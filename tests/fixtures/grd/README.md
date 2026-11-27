The synthetic recipe in image.json creates a 200 × 300 uint16 raster in the test's
temporary directory, with four WGS84 GCPs at the outer raster corners. No binary
data is committed. calibration.xml has 3 × 3 sparse samples of
A(line,pixel) = 2 + line/100 + pixel/50. Thus bilinear interpolation gives:

- (0,0): DN=10, A=2, sigma0=100/4=25.
- (50,75): DN=12, A=4, sigma0=144/16=9.
- (150,225): DN=24, A=8, sigma0=576/64=9.
- DN=0 at (199,299) is nodata. VH uses DN twice VV, so VH sigma0 is four times VV.

The independent geographic corners are west=28, south=42.98, east=28.036,
north=43 degrees. Warp bounds may expand by one output pixel when rounding.

cdse-calibration-excerpt.xml preserves adsHeader and the first two vectors' first
three pixel/sigmaNought samples, with adjusted counts, from this live S3 object:
s3://eodata/Sentinel-1/SAR/IW_GRDH_1S/2026/11/20/S1C_IW_GRDH_1SDV_20261120T034729_20261120T034754_010415_014D09_59F7.SAFE/annotation/calibration/calibration-s1c-iw-grd-vv-20261120t034729-20261120t034754-010415-014d09-001.xml

Downloaded once on 2026-11-27 from https://eodata.dataspace.copernicus.eu (one
listing, one GET; 1,016,400 bytes). Original cached under MARIS_DATA/raw/grd/fixture-source.
This excerpt tests actual CDSE XML field names; the synthetic LUT supplies the
independently calculated numeric calibration oracle. Neither is a labelled ship
test set and neither supplies pitch precision/recall.
