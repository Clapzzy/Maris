# 044-ais-coverage

**Title.** No "dark" without AIS coverage, and AIS behaviour from our own log feeds the risk score
**Size.** M
**Status.** ready
**Area.** maris/match.py, maris/risk.py, maris/aisgaps.py (new), maris/app*.py (wording only), config.yaml, tests
**Secrets.** none

## Goal

On scene 0FF7 (24 Nov) the AIS log has 0 reports in the ±30 min window (the logger started 27 Nov), yet all 101 radar ships are labelled "dark" and scored MEDIUM. A judge who asks "how do you know they are dark?" catches us. A ship can only be dark where we were receiving AIS. Second, the risk score never uses the AIS history we have been logging since 27 Nov (data/ais/ais.sqlite): AIS gaps and loitering near infrastructure come only from GFW files that do not exist (data/gfw/ is empty), so those rules never fire.

## Acceptance

- match: compute AIS reception coverage for the scene window inside the footprint (distinct MMSIs and reports in the window, and per-detection: AIS reports within a configurable radius, default 20 km, in the window). If the scene has fewer than `match.min_coverage_reports` (config, default 20) reports, or the detection's neighbourhood has none, the detection gets category `no_ais_coverage` (not `dark`). Record coverage counts in match.summary.json. 0FF7 → 0 dark, 101 no_ais_coverage. A1F4 categories unchanged (check on the real run dirs and state the counts).
- risk: `no_ais_coverage` gets no dark points (configurable, default 0) and the reason text says "No AIS reception here at this time" ; the app and alerts show it as "Unverified (no AIS coverage)", never "dark". Alerts only for MEDIUM+ as now.
- `python -m maris.aisgaps --since 2026-11-27 --out $MARIS_DATA/gfw/gaps_ownlog.geojson`: from data/ais/ais.sqlite (read-only; the logger is writing to it, open with `mode=ro` URI and tolerate WAL), emit gap events in the exact format risk.gap_mmsis already reads (properties mmsi, start, end, plus source="own AIS log", gap_hours, last/next position). A gap = a MMSI silent for ≥ `aisgaps.min_gap_hours` (default 2) while its last and next reports are both at sea (offshore_distance > 5 km using context land) — so port stays do not count. Also emit loitering events (`kind: loiter`): ≥ 2 h with SOG < 2 kn within 10 km of a cable/pipeline from context, so slow_near_cable can use history, not only the snapshot speed. risk picks up gaps_ownlog.geojson automatically (it globs gaps_*.geojson); add loiter points only if a rule already fits, else a new `loiter_near_infrastructure` rule (+2, configurable).
- maris.run: add `aisgaps` as a step before risk (skippable like the others; it reads the log up to the scene time only, never after, so a replay is not using the future).
- Tests on tiny synthetic sqlite and match fixtures: coverage threshold, per-detection neighbourhood, gap at sea vs in port, loiter near cable, no future reports used, WAL/read-only open. `make check` green.
- Report on both real scenes: categories before/after, gap and loiter events found in our log (counts, 3 examples with MMSI and hours), any risk level changes.

## Decided by the command center

- Do not delete or rename existing categories; `no_ais_coverage` is new. Keep `not_observable` as is (AIS ship outside footprint).
- Never write to data/ais/ais.sqlite; the `ais` job owns it.
- Wording must be honest: "dark" is a heuristic label for "radar ship with no matching AIS where AIS was being received".

## Approach

## Receipts

## Deviations

## Questions

## Next
