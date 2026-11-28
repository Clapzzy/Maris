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

noise.xml is synthetic DN power noise: R(r,c)=4+r/100+c/50, multiplied
by Z(r)=1+r/100 for columns 0..149 and Z(r)=2+r/100 for columns 150..299.
At (50,75), noise=6*1.5=9 and sigma0=(144-9)/16=8.4375.
At (150,225), noise=10*3.5=35 and sigma0=(576-35)/64=8.453125.
Nonpositive corrected DN power becomes NaN with a reason and separate count; input DN=0 remains source nodata.
Legacy range-only noiseVectorList/noiseLut is tested with the same R and Z=1.

cdse-noise-excerpt.xml preserves the header and exact first three samples from
the first two noiseRangeVectors and first noiseAzimuthVector of:
s3://eodata/Sentinel-1/SAR/IW_GRDH_1S/2026/11/24/S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7.SAFE/annotation/calibration/noise-s1d-iw-grd-vv-20261124t040437-20261124t040502-005604-00abdb-001.xml
Counts and the azimuth vector's last row/column are shortened to the excerpt.
Original metadata cached under MARIS_DATA/raw/grd/fixture-source/<product>/.
The fix session made one product listing and six XML GETs (6,310,310 bytes)
at https://eodata.dataspace.copernicus.eu; no measurement TIFF GETs.


swath-step-noise.xml is a 4 × 30 synthetic annotation with three swaths.
IW1 has R=100+column+row and Z=1+row/3; IW2 has R=1,000,000, Z=1;
IW3 has R=200, Z=1. Sparse samples stop short of the internal joins, so
column 9 at row 3 must be (100+9+3)*2=224, column 10 is 1,000,000,
and column 20 is 200. ESA MPC-0392 §6.3.2.2 restricts range interpolation
to each swath and extrapolates to its edges; adjacent swaths must not bleed.


implausible-noise.xml uses A=1000 and DN=100 in the test (sigma0=0.01).
Three swaths annotate power 1000, 100000 and 1000000: -30, -10 and 0 dB
noise/A². The -20 dB guard accepts only IW1; its corrected sigma0 is 0.009,
while IW2/IW3 retain 0.01 with an explicit skipped-correction reason. The VH
variant uses 1000 everywhere and must remain fully corrected independently.
An IW1 DN=1 pixel becomes NaN with a below-noise reason; DN=0 is source nodata.
The original hand-arithmetic tests explicitly set a 20 dB plausibility limit,
since A≈2 is intentionally unphysical. Offline CLI fixtures scale their A by
1000, preserving the same DN/noise subtraction while putting noise/A² below
the physical guard. These are synthetic values, not pitch accuracy metrics.
