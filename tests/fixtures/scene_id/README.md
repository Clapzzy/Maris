# Scene identity fixture

Synthetic product identity for the reported fractional annotation-time failure.
The name encodes the closed UTC interval 04:04:37..04:05:02 on 24 Nov 2026.
The annotation time and midpoint both lie inside it.
The 64 x 64 raster has 4096 sea pixels and a horizontal ship of three pixels
at row 32, columns 30..32: centroid column 31, nominal length 3 x 10 = 30 m.
All expectations are hand calculations, independent of the pipeline code.

The coverage rectangle spans one degree of longitude. Each bbox has the same
latitude extent, so its intersection's longitude width is the exact area fraction
in cylindrical equal-area EPSG:6933. One bbox extends beyond the footprint to
prove coverage uses the intersection. The fallback waits are 30 doubled per retry,
capped at 240 seconds for six retries; fake HTTP openers and clocks avoid network
connections and real waits.
