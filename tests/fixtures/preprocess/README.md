All input powers, rectangles and expectations are synthetic, with no trained model.
Raster/GPKG/ZIP containers are created in pytest temporary directories; no binary data is committed.

`channels.json`: 10 log10 of powers, clip to [-25,0] and [-32,-5], then round
to nearest uint8; the difference uses unclipped dB and [0,30]. For example,
VV=0.01, VH=0.001 gives (-20,-30,10) dB, hence (51,19,85).

`land.geojson`: rectangle ending at 28°E, centred on 44°N. Independent WGS84
geodesic points at 400m and 600m east must lie inside/outside the 500m buffer.
At 0.005° longitude spacing, centres of columns 0..4 of the 4×8 test grid
are inside the buffer; columns 5..7 are sea. With no buffer columns 0..3 are land.

`scene.json` and `scene_land.geojson`: 1500×1500 at 0.0001° per pixel, a 640²
land block, three bright points, one NaN sea pixel. Zero buffer isolates the
exact tile arithmetic (the separate geodesic test checks the default 500m).
Stride = 640−64 = 576; origins = 0,576,1152 on both axes: nine candidates,
of which (0,0) has no sea and is skipped. Land = 409600 pixels, valid sea =
2250000−409600−1 = 1840399. Final edge widths/heights are 1500−1152 = 348.
Sea fractions divide by 640², including zero padding. First retained tile
has 576×640 sea pixels, hence 0.9 sea; bottom-right tile has 348²/640².
Corners describe the source footprint, excluding PNG padding.

`partial_aoi.json`: 12×8 at 0.01° per pixel, with AOI covering the eastern
six columns: 48/96 pixels. `land.geojson` excludes columns 6..7, rows 2..5
inside the AOI (8 pixels). Two NaNs, one outside and one inside the AOI,
leave 48−8−1 = 39 sea pixels. Four-pixel tiles without overlap retain
the middle and right tile columns, with fractions 4/16, 1, 4/16, 15/16.
