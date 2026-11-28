Hand-authored ships: four radar returns (one ignored), one AIS-only small ship,
one AIS mismatch and one outside radar. Three medium and two low scored cards.
The matched ship's stored long-ship award is deliberately 3, proving the viewmodel
does not replace stored points with today's configuration (which awards 1).
Positions on the equator support the next geometry fixture: a line through the
origin has zero distance from b; 0.01 longitude is 1113.194908 m on WGS84.

geometry.json: WGS84 equatorial distance = 6378137*pi/180*0.01.
Three 0.01-degree pixels near the equator cover about 3.6927215 km2, from
equatorial meridional radius 6335439.327 m times parallel radius 6378137 m,
times (pi/180*0.01)^2, times three. Tolerance 1 m2 covers latitude variation.
Both the cable and pipeline are synthetic; the latter is explicitly a placeholder.
The pipeline runs east along the equator: its closest point to the origin is
exactly its western endpoint [1,0]. The cable separately checks an interior point.

examples.json is a complete hand-written high-risk card (3+3=6). Its false flag
and obsolete display number intentionally test that merging forces example=true
and reranks. Real counts remain the expected_counts in ships.json.
--examples accepts this array or {"ships": [...]} (optional matching scene_id).
Every example needs example_note; IDs must be unique across real and demo ships.
Chip paths are relative to the scene run. Reasons have positive points; zero-point
evidence belongs in context. Missing optional evidence is null, as in real cards.
