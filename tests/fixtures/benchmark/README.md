The fixture describes a 12×16 WGS84 xView3 validation scene generated in a temporary
folder by tests. No radar data is checked in. Hand expectations: 10^(-10/10)=0.1,
10^(-20/10)=0.01; 192 pixels minus 12 land pixels minus one missing VV pixel leaves
179 sea pixels. Pixel (row=2,col=2) is centred at (29.00025,42.99975).
HIGH/MEDIUM vessels score as ships; the non-vessel and LOW rows are neutral.

scoring.json is an independent hand-counted assignment. Six labels are separated
by about 813 m (well beyond the 50 m gate). Two ships are detected, two missed,
two detections are false alarms, and two detections match neutral labels. Thus
precision=recall=F1=1/2. Deliberately incorrect detected lengths on matched ships
verify that label lengths take priority. Shore boundaries 2 and 20 km belong to
the middle bin; matching precedes both stratifications.

large_scene.json records the WGS84 output dimensions of real scene
0157baf3866b2cf9v (native VV 28760×24644 at 10 m, bathymetry 575×493 at
500 m). Two float32 sigma0 bands require 5,730,283,584 uncompressed bytes.
The test reuses the ingest creation profile with sparse empty tiles to check
that GDAL actually selects a BigTIFF header without allocating gigabytes.
The separate 3×4 bathymetry fixture is generated in the test; each cell covers
4×4 VV pixels, and two sea columns yield 2×4×12 = 96 sea pixels.
