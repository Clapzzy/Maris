# 010-risk

**Title.** Risk score per ship with points, level and plain reasons
**Size.** S
**Status.** merged e4f35594
**Area.** maris/risk.py, config.yaml (risk table), tests/test_risk.py, tests/fixtures/risk/
**Secrets.** none

## Goal

Every ship gets a score a judge can check by hand: points with reasons, never a black box.

## Acceptance

- `python -m maris.risk --scene <scene>` reads `match.geojson`, context layers (cables, pipelines, zones) and, if present, GFW gap events `$MARIS_DATA/gfw/gaps_*.geojson`.
- Points table in `config.yaml` (non-coders edit it), from the build plan: dark +3; suspected spoofing +3; within 2 km of a cable or pipeline +3; 2–10 km +1; speed under 2 knots near (≤10 km) a cable, from AIS +2; AIS gap event for that MMSI in the last 7 days +2; another ship within 500 m and more than 10 km offshore +2; length over 100 m +1. Levels: 0–2 low, 3–5 medium, ≥6 high.
- Zone rule: inside a `thin_ais` or `war_affected` zone, dark scores +1 instead of +3 unless within 10 km of a cable or pipeline.
- Each ship: points, level, reasons as text exactly like "Dark +3, 1.4 km from cable Balchik–Poti +3 = 6, HIGH"; nearest infrastructure name and distance.
- Writes `risk.geojson`, `risk.summary.json` (count per level), `risk.png`.
- Tests: one ship per rule plus the zone rule and a combined case, expected totals added by hand.

## Approach

1. Repair increment 1: read nested matched AIS measurements consistently in scoring/summary, accept upstream `unmatched_radar`, and move the spoof fixture inside the 20 km gate.
2. Build small radar/AIS input fixtures through `maris.match.match_features`; prove nested speed/length, radar-length precedence, competition categories and spoof gate before fixing; run `make check`.
3. Repair increment 2: accept ongoing GFW gaps and remove ignored infrastructure from scoring, neighbour searches and ship counts.
4. Build event fixtures through `maris.gfw.gap_features`; test ongoing/old/future/no-MMSI events and ignored platform scenes before fixing; run `make check`.
5. Repair increment 3: densify static context once per scene and build one transformer per scored ship; assert setup call counts and unchanged hand-calculated distances/points; run `make check`.
6. Stay within the assigned area plus this task record; use only offline fixtures and temporary outputs. Record all six findings and the exact next command.

## Receipts

- Repair increment 1: pre-fix targeted regression run — exit 1, all 6 new cases failed (nested measurements/summary, radar competition, spoof gate). After fixes, `make check` — exit 0, 464 passed in 18.43 s (existing dependency warnings).
- Repair increment 2: pre-fix targeted regression run — exit 1, all 9 new cases failed (ongoing GFW events, cached scene, ignored-platform scoring/counts). First `make check` — exit 2, 349 passed/1 failed: the new platform fixture accidentally put its vessel inside the existing thin-AIS zone. Moved both fixture positions to 0.3/0.301 outside that zone, retaining the expected dark-only score and all assertions. Corrected `make check` — exit 0, 473 passed in 18.79 s (existing dependency warnings).
- Repair increment 3: pre-fix geometry setup regressions — exit 1, both cases failed: each static geometry was densified twice and six transformers were built for two ships. After fixes, `make check` — exit 0, 475 passed in 18.17 s (existing dependency warnings). The same test retains hand-calculated scores 8/5 and equatorial cable distances, while asserting one densification per cable/pipeline/land geometry and one distinct transformer per ship.
- Repair diff whitespace check: `git diff --check` — exit 0. Total fixture directory size remains below 1 MB (approximately 74 KB). No dependencies, downloads, shared-data writes or real-scene runs were needed.
- Increment 1, first `make check` — exit 2: 242 passed, 1 failed; the exact 500 m neighbour boundary exposed floating-point roundoff. Added a 1 micrometre numeric comparison tolerance, retaining the boundary test and strict offshore rule.
- Increment 1, corrected `make check` — exit 0: 292 passed in 11.94 s (existing dependency deprecation warnings only).
- Increment 2, `make check` — exit 0: 328 passed in 11.75 s (existing dependency deprecation warnings only). Includes the subprocess CLI with cached GFW events and a temporary land GeoPackage, hand-calculated totals, retained match properties, GeoJSON/summary/PNG provenance, level counts, empty scenes, absent-evidence warnings, placeholder/approximate labels, invalid inputs/config, overwrite refusal, concurrent publication rollback and quicklook failure cleanup.
- All fixtures are synthetic and offline; no network calls or shared-data writes. Outputs were created only in temporary test directories.

## Deviations

- Fixed major: matched nested `properties.ais.sog`/`length` now supply scoring and speed availability; radar length retains precedence. Real matching output fixtures cover fallback and competition.
- Fixed major: `unmatched_radar` is accepted without dark/spoofing points.
- Fixed minor: spoof fixture is regenerated from `maris.match` at longitude 0.18, inside the 20 km gate; hand-calculated totals unchanged.
- Fixed major: GFW `end: null` means an ongoing interval; old/open and acquisition-boundary intervals count once, future starts and absent MMSIs do not. Fixtures use the real `maris.gfw.gap_features` normalization.
- Fixed major: ignored infrastructure is omitted from risk features, neighbour candidates and ship-level counts; `ignored_count` separately discloses exclusions, including all-ignored scenes.
- Fixed minor: cable/pipeline/land geometries are densified once per scene; each scored ship constructs one transformer reused for all infrastructure and shore distances. Zone membership retains original geometry.
- No unresolved findings or changes outside the assigned area plus this task record; no config or dependency changes were needed.

## Questions

- None. Integration fixtures now run the actual available `maris.match.match_features` and `maris.gfw.gap_features` functions offline. Real-scene validation remains a command-center follow-up when upstream outputs are ready.

## Next

- All 3 repair increments complete; all six Astra review findings are fixed. Command center: review the repair diff, then once task 008 has produced `match.geojson` and context exists, set `SCENE_ID` to that official product name and run:
  `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.risk --scene "$SCENE_ID"`
- Existing risk outputs are protected; use a scene without prior risk outputs. Missing optional land/gap evidence is disclosed in the summary and PNG.
- Ignored detections remain available in upstream `match.geojson`; risk outputs contain scored ships only, with exclusions separately reported as `ignored_count`.
