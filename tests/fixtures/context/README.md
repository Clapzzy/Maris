Tiny invented fixtures; cable vertices are exactly (28 E, 43 N) and (29 E, 44 N) in all five formats. The zone is a 2-degree square with a half-degree square hole. Galata coordinates and approximate status come from task 009; port positions are approximate fixture values. KMZ contains only the same cable.kml as doc.kml.

`telegeography.geojson` is synthetic. With bbox [0,0,2,2], Crossing cable clips
to (0,1)–(2,1); Disconnected cable keeps two separate half-degree segments and
loses its remote segment; Outside cable is excluded. Tangent cable touches only
(0,2) and is excluded. Mixed cable retains only (0.5,0.25)–(1.5,0.25), without
its isolated tangent point. These are hand-calculated coordinates, not real routes.

`eez-wfs.geojson` is an invented response using the field names from the official
Marine Regions `DescribeFeatureType` for `MarineRegions:eez`. It is not geographic
evidence: with fixture bbox [0,0,2,2], BGR clips to a 1 x 2 rectangle minus a
0.5 x 0.5 hole (area 1.75 square degrees). ROU clips to [1,0,2,2] (area 2), loses
its remote island, and simplifies away the redundant collinear vertex. Its first
feature deliberately carries an overlapping claim to test metadata preservation.

`ignore-emodnet.geojson` and `ignore-osm.json` are invented tiny responses with
the upstream field names. No coordinates are geographic evidence. At latitude
43 N, 0.001 degree longitude is about 82 m and 0.003 degree about 245 m: the
first OSM platform merges with EMODnet within 200 m, the second stays separate.
The AOI boundary is included, longitude 26 is outside. Ordinary, exactly 10 m,
height-only and feet-valued buoys are excluded; an 11 m diameter buoy is included.
Only the explicitly offshore lighthouse is included. MODU FIXTURE is mobile and
excluded; a way's bbox center is retained and marked approximate.

Increment 3 adds OSM mobile units: node/13 explicitly says MODU in name:en;
node/14 is 0.0001 degree (~8 m) from EMODnet MODU FIXTURE at (29,43);
node/15 explicitly says jack-up. All three must be excluded, leaving the
same seven fixed fixture features.

`routes-emodnet.geojson` and `routes-osm.json` are invented route fixtures.
With bbox [0,0,2,2], the EMODnet horizontal line clips to [0,1]–[1,1]; OSM
extends it to x=2 after removing its 100 m overlap. No geographic evidence is implied by these synthetic points.
Turkish Stream is an alias of TurkStream; Blue Stream requires a labelled fallback.
Inland/water pipelines, a planned cable and an out-of-AOI cable are excluded.
The fixture explicitly supplies rfs_year=2008; installation or start dates alone do not establish an RFS year.

`routes-memberless-osm.json` is synthetic: Blue Stream way/101 has exactly three
vertices (0,0.5), (1,1), (2,0.5), and relation/8214463 has no members key, matching
the structure of the command-center failure. The way must survive unchanged;
the relation must be recorded as skipped. Empty members is equivalent to absent.
