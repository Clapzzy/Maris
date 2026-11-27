- **Major — [maris/risk.py:170](/home/jorobg/Coding/Maris-wt/010-risk/maris/risk.py:170): Matched AIS measurements are silently missed.** Matching stores them under `properties.ais`; risk reads top-level `sog` and `length`. A matched slow vessel loses +2, AIS length fallback fails, and the missing-speed count is inflated. Smallest fix: read the nested AIS record for matched ships, retain top-level fields for AIS-only ships, and use that same lookup in the summary. Add a fixture matching the actual upstream schema.

- **Major — [maris/risk.py:131](/home/jorobg/Coding/Maris-wt/010-risk/maris/risk.py:131): Valid matching output aborts the scene.** Two radar detections competing for one AIS position can produce `unmatched_radar`; this category is rejected. Smallest fix: accept it without dark/spoofing points and cover the upstream competition case.

- **Major — [maris/risk.py:108](/home/jorobg/Coding/Maris-wt/010-risk/maris/risk.py:108): Open GFW gaps abort scoring.** `maris.gfw` legitimately emits `end: null`, but risk passes it to `utc_time`. One such cached event prevents all outputs, even without a usable MMSI. Smallest fix: treat null end as ongoing when checking interval overlap; test open events and future starts.

- **Major — [maris/risk.py:178](/home/jorobg/Coding/Maris-wt/010-risk/maris/risk.py:178): Ignored infrastructure becomes ship evidence.** An ignored platform/buoy participates in neighbour searches, receives risk points, and enters ship counts. A vessel within 500 m of an offshore platform can therefore gain a false +2. Smallest fix: exclude `ignored` detections from ship scoring, neighbour candidates, and ship-level counts; retain them separately if needed for display.

- **Minor — [tests/fixtures/risk/match.geojson:9](/home/jorobg/Coding/Maris-wt/010-risk/tests/fixtures/risk/match.geojson:9): Integration fixture violates the spoofing gate.** Its nearest unmatched radar is 20,863.898 m away, beyond task 008’s 20 km limit, yet it is labelled suspected spoofing. This supports an impossible high-risk count under default matching settings. Smallest fix: move it inside the gate and update the distance, or classify it `ais_only` and adjust hand-calculated totals.

- **Minor — [maris/risk.py:92](/home/jorobg/Coding/Maris-wt/010-risk/maris/risk.py:92): Repeated geometry setup adds avoidable work.** Every ship–infrastructure comparison rebuilds the same ship-centred transformer and re-densifies static geometry. Smallest simplification: densify each context geometry once and construct one transformer per ship; no caching framework is needed.

Checked the specified diff, all named files, task acceptance, and relevant upstream schemas. No suites were run and no files changed.

What looks right:

- Infrastructure/shore distances use metre-based WGS84 AEQD with densification; ship separation uses geodesic metres. Longitude/latitude ordering is explicit.
- Time parsing rejects naive timestamps and normalizes offsets to UTC. Closed-gap overlap boundaries, future-start rejection, and duplicate-event scoring are sensible.
- Default points, levels, zone overrides, knots/metres thresholds, and explanation totals match the task.
- Expected rule totals are independently hand-added; equatorial boundary distances derive from WGS84 constants. Geometry coverage remains limited to equatorial fixtures.
- Missing optional evidence and placeholder context are disclosed; staged publication protects existing outputs.
- No training, evaluation leakage, or precision/recall claims appear in this change. Upstream accepted matches appear once; risk does not perform additional matching.