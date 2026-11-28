These SQL tracks and catalogue files are synthetic, not received AIS or a real
satellite observation. Tests build a temporary SQLite archive using the exact
task-001 schema; no live database is opened.

The target is 2026-11-27 20:00 UTC and the box is [29.9, -0.1, 30.1, 0.1].
At the equator an eastbound ship at 10 knots covers 10 * 1852 / 3 =
6173.333333 metres in 20 minutes. Dividing by 6378137 (WGS84 equatorial radius)
and multiplying by 180/pi gives 0.055456 degrees (rounded fixture endpoint).
Halfway between the first track's reports is longitude 30.027728, latitude 0.
Single reports 20 minutes before/after exercise forward/backward projection.
The output SOG/COG uses the nearest report, with the earlier report winning ties.
An exact-time observation is labelled interpolated and needs no motion values.
The report count includes all position messages in the inclusive time window.

For buffer tests, 0.04 degrees beyond the equatorial east edge is 4452.8 m
(inside 5 km); 0.05 degrees is 5566.0 m (outside). Polygon/corner tests use
deliberately generous margins so projection distortion cannot change the answer.

`unlisted_scene.json` uses the product name from the reported failure, with a
synthetic bbox. Its 04:04:37..04:05:02 interval is 25 seconds, so the midpoint
is 04:04:49.5 UTC. Tests generate 2x2 GeoTIFFs in temporary directories.
The Web Mercator bounds are the hand-calculated projection of [0, 0, 1, 1]:
x = 6378137 * pi/180; y = 6378137 * ln(tan(pi/4 + pi/360)).
