Inspected: main 962daf3 on S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7.SAFE, 28 Nov 00:15, by the command center (grd.png, grd.summary.json).

| Check | Result | Evidence |
| --- | --- | --- |
| Download and calibration run end to end on a full scene | PASS | job grd-dev exit 0, 1,749,014,458 bytes, about 5 min on the laptop |
| Geolocation | PASS | Danube delta coastline at about 29.5 E, 45.0 N in grd.png, sea to the east |
| VH free of sub-swath and azimuth noise patterns | FAIL | grd.png VH panel: vertical steps near 30.2 E and 31.3 E (sub-swath joins), horizontal bands near 45.0 N and 44.5 N; header says "no thermal-noise correction" |
| VV free of full-width artifacts | FAIL | grd.png VV panel: one bright horizontal line across the full swath at about 45.0 N |

Findings:
1. Thermal noise is not removed. Apply the standard Sentinel-1 correction from `annotation/calibration/noise-*.xml` (range noise vectors, and azimuth noise vectors where present, IPF ≥ 2.9): sigma0 = max(DN² − noise, 0) / A², interpolated over the same lines/pixels as the calibration LUT. Without it, CFAR and the VV−VH channel see the noise pattern as structure.
2. The full-width VV line at about 45.0 N: find its cause (calibration LUT interpolation between LUT lines, a burst boundary, or a block-processing seam in the blockwise code). Test: render sigma0 VV along one column across that latitude in the fixture-style unit test, and check the blockwise processing does not double-count or skip rows at block edges.
3. Add to grd.summary.json: whether noise removal was applied, and per-block row ranges processed.
Smallest fix: noise subtraction plus a block-seam test; rerun on this scene; the quicklook must show neither pattern.
