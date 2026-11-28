# Hand-placed matching fixtures

All positions in cases.json are distances east from (0 E, 0 N), in km.
On the mean-radius sphere R=6,371,008.8 m, one equatorial degree is
111.195080233533 km (2*pi*R / 360 / 1000). Tests convert these positions to
longitude; expected pairings and labels are specified here, not inferred by
running the matcher. No live data or learned labels are used.

Categories: the 0-km radar pairs with the 0.5-km AIS (500 m). The 100-km
radar is silent; an 80-m AIS at 110 km is 10 km away and is suspected spoofing.
The 200-km radar is 500 m from a port; the 300-km radar is 400 m inside an
ignore feature's 500-m radius. Other AIS lengths are 24 m, unknown, 30 m,
80 m far from any radar, and the strict 25/50-m boundaries.

Competition: two radars at 0 and 1 km compete for AIS at 0.9 km; the 1-km
radar wins (100 m vs 900 m). The loser remains unmatched_radar because an
AIS report is nearby, so the task's no-AIS-within-2-km dark predicate is false.

Global: radar [0, 1] km and AIS [0.9, 2] km have costs [[900, 2000],
[100, 1000]] m. Hungarian must choose 900+1000=1900 m, rather than the
greedy closest-first 100+2000=2100 m.

Outside gate: 2.1 km is greater than the inclusive 2-km pairing threshold;
the radar is dark, and the 100-m AIS is suspected spoofing (within 20 km).

gated_assignment.json places radar at (0, 0), (1.5, 0) km and 80-m AIS at
(0, 0), (0, 1.5) km, using equatorial degrees for east/north offsets. The
uncapped minimum is 0 + approximately sqrt(1.5^2 + 1.5^2) = 2.121 km;
its second edge fails the 2-km gate. The crossed pairing has two feasible
1.5-km edges, so both radar detections must match with no suspected spoofer.

Pairing maximizes the number of pairs within 2 km, then minimizes their
total distance. Out-of-gate costs exceed the sum of all feasible costs.
Context is applied to unpaired radar only, with
ignore before port. Spoofing searches all unpaired radar, including context
exclusions, as specified by the task; it is a heuristic, not proof of spoofing.

mask.json specifies a 4 x 4 radar-valid sea mask near Burgas. Each cell is
0.01 degrees; its upper-left corner is (27.44 E, 42.50 N). Only value 1 is
observable; 0 represents exclusions (land/coast/port/AOI/footprint/nodata),
and 255 is declared raster nodata. Positions and expected membership are
hand-read from the grid, including outside each of the four raster edges.
Tests build tiny temporary GeoTIFFs from this specification. At latitude
42.485, the excluded AIS at (27.455, 42.485) is closer to radar at
(27.4499, 42.485) than the observable AIS at (27.445, 42.495); only the
observable AIS may participate in pairing or the nearest-AIS/dark predicate.

mask_provenance.json specifies required scene/time tags for the test product
and invalid overrides: another day's scene/product/time, or missing required
scene/time tags. A mask with any invalid override must fail before output
publication, even with no AIS positions to sample. Test masks otherwise carry
the requested scene metadata, as preprocess writes it.
