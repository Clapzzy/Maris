# Synthetic ArcGIS kit

Tests build a 160×100 two-band raster at 29°E, 43°N with 0.001° pixels,
NaN nodata, and fixed linear powers. No real scene data is copied here.
VV powers 0.001, 0.01, 1 map to 1, 52, 255 under [-25, 0] dB.
VH powers 10^-3.2, 0.01, 10^-0.8 map to 1, 128, 255 under [-32, -8] dB.
Zero/negative/NaN powers are nodata 0. Empty ship DBF has class C(10).
`split_declarations.json` supplies matching and conflicting declarations for a
test manifest. Supplied collection/feature splits must equal the manifest,
including on empty returns; absent declarations inherit the manifest split.
The land strip covers the western part; selected 5 km areas must avoid it.
Geodesic side lengths independently check crop bounds (within 0.01%).
`crop_patches.json` adds spatially distinct powers to that synthetic raster.
The crop starts at source row 40, column 20 and is 40×40 pixels. Patches at
source rows/columns 54:56/34:36 and 56:58/36:38 land at crop 14:16/14:16
and 16:18/16:18, on opposite sides of the 16-pixel block boundary. A third
patch spans crop rows/columns 30:34, crossing the next boundary at 32.
Both bands' full expected arrays use hand-calculated stretched values; no
expected pixels are read or derived through the crop code under test.

`scoring.json` is hand-counted: one test ship paired, one test ship missed,
two unlabelled positions (including the southern boundary) are FP. The position
at 43.2 is outside, platform/unsure each absorb one pair, and the train pair is
excluded: 4 total exclusions. Thus TP=1, FP=2, FN=1, P=1/3, R=1/2, F1=2/5.

Collection declares only areas with returned ship files, including deliberately
empty files. Any invalid/duplicate feature prevents publication of the entire
collection; the CLI prints all rejection reasons and accepted counts. Supply
`--manifest PATH` when the manifest is not in the return directory, its parent,
or `dist/labelkit/<scene>/manifest.json`. Keep only one representation of each
returned label (shapefile, GeoJSON or zip), otherwise duplicate polygons fail.
`duplicate_rectangles.json` describes rectangles in local metres: shifting a
120×20 m rectangle by 2 m gives centres 2 m apart and IoU 118/122 (>0.5), so it
is rejected even with a conflicting class. A 6 m shift passes the centre gate;
a concentric 48×20 m rectangle has IoU 48/120 (=0.4) and remains distinct.
Projected shapefile/zip copies of WGS84 polygons must also be rejected after
reprojection. Both gates must hold: centres within 5 m, metric IoU > 0.5.

`centers.json` supplies explicit point placements on the same raster. An interior
5 km square must retain its requested centre and both geodesic side lengths;
edge requests translate the whole square inside [29, 43, 29.16, 43.1]. The
coastal centre 29.04,43.05 with land ending at longitude 29.04 has 50% sea
and is accepted despite being below the automatic 70% threshold. Extending
land east to 29.065 leaves less than 30% sea and must reject the entire kit.

Append tests reuse the generated kit and snapshot every existing file. Area IDs
continue past both manifest entries and reserved folder/zip names (a07/a09
means the next is a10). Old areas and zip bytes survive mixed-size appends;
scene/time/split conflicts and injected crop, zip-publication or manifest-write
failures leave the original kit intact. A maker lock prevents concurrent merges.

CLI tests repeat `--center LON,LAT`, append another point, then collect only a01
and a03. Hand counts are TP=2, FP=1, FN=0; a detection in unreturned a02 is
excluded. The Sulina fixture relocates the synthetic raster to 29.72–29.88°E,
45.07–45.17°N and checks an area centred at the requested 29.80°E,45.12°N
without any AIS log. A 10×10 bounded sample with three valid columns has
exactly 30% sea and passes; two valid columns have 20% sea and fail. Far-out
valid coordinates also clamp to the raster, retaining the 5 km side lengths.

Point placement uses `--center` instead of `--areas` (repeat once per crop).
Its 30% sea floor is configurable as `labelkit.center_min_sea_fraction`;
automatic placement keeps its separate 70% floor and new-output requirement.
Point placement appends to an existing kit only when scene/time/split agree.
Areas report requested points, actual bounds, sea fractions and individual
sizes; the top-level size is null when sizes differ. The merged summary gives
the total area count and the IDs added by the current invocation.
