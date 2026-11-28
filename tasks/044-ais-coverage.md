# 044-ais-coverage

**Title.** No "dark" without AIS coverage, and AIS behaviour from our own log feeds the risk score
**Size.** M
**Status.** merged bc45ea24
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
1. Coverage: count raw received AIS in the scene window/footprint and detection radius; gate dark labels, add risk/app/alert wording. Prove threshold and radius with tiny fixtures; `make check`.
2. History: add read-only WAL-safe `aisgaps` extraction, offshore gap and infrastructure loiter rules, and risk integration. Prove sea/port, timing, speed and WAL on synthetic SQLite; `make check`.
3. Replay: wire scene-bounded history before risk in `maris.run`, test resume/order/no future evidence, and compare both real scenes in scratch without changing published outputs; `make check`.

## Receipts
- Increment 3, `make check` (`/tmp/044-check-3.log`): exit 0, 1,355 passed; completed all three increments.
- Increment 3 focused runner/detector/replay/history/risk checks: exit 0, 170 passed (`/tmp/044-target-3.log`).
- Increment 2, `make check` (`/tmp/044-check-2.log`): exit 0, 1,350 passed; focused history/risk: 100 passed (exit 0) after correcting the WAL test wrapper argument name.
- Increment 1 rerun, `make check` (`/tmp/044-check-1b.log`): exit 0, 1,342 passed.
- Increment 1, `make check` (log `/tmp/044-check-1.log`): exit 2; 1,237 passed, one detector integration fixture still expected dark without an AIS archive. Updated its expected category to unverified and retained an explicit zero-dark assertion.
- Focused match/coverage: 103 passed before one risk fixture provenance-field mismatch; updated that fixture. Focused risk rerun: 93 passed, exit 0.

### Real-data receipts

All new outputs are under `/home/jorobg/Coding/Maris/.hk/scratch/044-ais-coverage/review044/`; `before.json` and `comparison.json` retain the computed comparison. Each run uses the official product ID below, retains detection IDs and acquisition provenance, and has match/history/risk/alerts summaries. Original published outputs were read, never replaced.

| Scene | Categories before → after | Reception in footprint | Scene-time history | Risk before → after |
| --- | --- | --- | --- | --- |
| `S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7` | dark 101 → 0; no_ais_coverage 0 → 101; ignored 8 unchanged; all other categories 0 | 0 reports, 0 MMSIs | 0 gaps, 0 loiters | 101 MEDIUM → 101 LOW; all 101 points changed; 0 MEDIUM+ alerts |
| `S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4` | unchanged: matched 4, unmatched_radar 1, not_observable 59; all others 0, including dark and no_ais_coverage | 124 reports, 27 MMSIs | 0 gaps, 5 loiters | 5 LOW unchanged; no point or level changes; 0 MEDIUM+ alerts |

The standalone log export `review044/gfw/gaps_ownlog.geojson` uses 11,638 reports from 232 MMSIs, since 2026-11-27 through the fixed cutoff **2026-11-28 16:58:54.736415 UTC**. It contains **4 offshore gaps and 13 loiter events**. Completed own-log events ending after acquisition are excluded from replay; scene extractions take precedence over a full-log own-source export. Loiter evidence reuses slow_near_cable for cable history, otherwise awards configurable loiter_near_infrastructure points; the snapshot and history bonuses never stack.

| Kind | MMSI | Hours | Evidence |
| --- | --- | --- | --- |
| Gap | 304667000 | 15.777542 | 27 Nov 22:43:27 → 28 Nov 14:30:06 UTC; endpoint offshore distances 10.44 / 6.57 km |
| Gap | 636020280 | 10.804320 | 28 Nov 01:50:31 → 12:38:46 UTC; 9.41 / 6.56 km offshore |
| Gap | 271002067 | 12.010495 | 28 Nov 03:53:04 → 15:53:42 UTC; 7.61 / 5.45 km offshore |
| Loiter | 620800673 | 3.599829 | Balchik–Poti; 27 Nov 21:52:54 → 28 Nov 01:28:54 UTC |
| Loiter | 207833330 | 3.050226 | Balchik–Poti; 27 Nov 21:57:27 → 28 Nov 01:00:27 UTC |
| Loiter | 314778000 | 2.000057 | Balchik–Poti; 28 Nov 00:26:26 → 02:26:26 UTC |

Gaps mean observed absences in our reception, not proof of deliberate shutdown. Loiter requires slow consecutive reports near the same nearest infrastructure asset, with a configurable maximum interval (default 30 minutes); unknown speed breaks the streak. Distances use densified context in an AOI-centred WGS84 metre projection. The live logger continued running; all archive connections used mode=ro, including WAL tests. Fixtures remain below 1 MB.

## Deviations
- Mechanical edits to `app.py` and `maris/alerts.py` add the required category wording (the UI entry point is at repository root). `maris/run.py` wiring is explicitly required by acceptance despite not being in Area.
- Real-scene outputs were produced in scratch; published run directories and the live AIS archive stayed unchanged by this task (the logger continues writing).

## Questions
None.

## Next
Command center: after landing this change, refresh both published scenes with the runner's normal preservation of prior outputs. No commit, push or job was started by this implementer.

```sh
scripts/hk job start ais-coverage-refresh --mem 9G -- bash -c 'for scene in S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4; do MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.run --scene "$scene" --force match || exit; done'
```
