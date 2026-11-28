Tiny invented fixtures; cable vertices are exactly (28 E, 43 N) and (29 E, 44 N) in all five formats. The zone is a 2-degree square with a half-degree square hole. Galata coordinates and approximate status come from task 009; port positions are approximate fixture values. KMZ contains only the same cable.kml as doc.kml.

`eez-wfs.geojson` is an invented response using the field names from the official
Marine Regions `DescribeFeatureType` for `MarineRegions:eez`. It is not geographic
evidence: with fixture bbox [0,0,2,2], BGR clips to a 1 x 2 rectangle minus a
0.5 x 0.5 hole (area 1.75 square degrees). ROU clips to [1,0,2,2] (area 2), loses
its remote island, and simplifies away the redundant collinear vertex. Its first
feature deliberately carries an overlapping claim to test metadata preservation.
