# Offline CDSE Process response fixture

`invalid-units.json` records the real CDSE HTTP 400 body from the fixer's first
2 x 2 diagnostic request on 28 November 2026. It rejects the evalscript's
nonexistent `LINEAR` input unit. Sentinel-1 VV/VH linear power uses
`LINEAR_POWER`; `dataMask` uses `DN`. The HTTP error regression replays this body
and checks that it reaches the caller without being cached as a TIFF.

`response.json` records a **synthetic**, uncompressed 2 x 2 GeoTIFF HTTP response
as base64 (no live API call or processing units). It has EPSG:4326 bounds
10,20,12,22, two float32 bands in VV/VH order, and -9999 nodata.
The listed pixel values are hand-assigned linear sigma0: VV 0.01, 0.1, 0,
missing; VH 0.001, 0.01, 0, missing. The processing-unit header is synthetic.
Tests replay these bytes through the mocked HTTP boundary.

`scenes.json` copies the central S1D orbit-160 bg_ro_coast slice's name and
acquisition timestamps from the team's saved catalogue (25 November 2026,
17:51:29 Sofia). Its footprint is a synthetic rectangle matching the tiny mosaic
bbox, so the integration requests cover 100% of it; it is not a real scene
footprint. Its AIS coverage flag is false; this fixture claims no match.

The split fixture is a hand-defined 5 x 3 grid over [10,20,15,23], one degree
per pixel. A 2-pixel request limit yields six windows (2,2), (2,2), (1,2),
(2,1), (2,1), (1,1), ordered west to east then north to south.

`mosaic.json` records four synthetic 2 x 2 TIFF responses for a 4 x 4 grid
over [10,20,10.0003,20.0003]. The tile boundaries are 10.00015 longitude and
20.00015 latitude, computed by halving each side. VV and VH in each tile
multiply the response fixture's nonmissing values by its index 1,2,3,4.
The full expected mosaic is written literally in the test; no output of the
fetcher is used as an oracle. Each mock response reports 0.125 processing units.
