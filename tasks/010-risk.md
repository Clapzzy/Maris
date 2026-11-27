# 010-risk

**Title.** Risk score per ship with points, level and plain reasons
**Size.** S
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
