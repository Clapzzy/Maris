# 055-real-cables

**Title.** Replace the hand-drawn Balchik–Poti placeholder with real Black Sea cable routes (TeleGeography)
**Size.** S
**Status.** merged 4f68b438
**Area.** maris/context.py, data_sources/cables.geojson, config.yaml `context:` only, web/ credit line only, app.py credit line only, docs/data-sources.md, tests
**Secrets.** none

## Goal

Founder (Sun 10:25): use real cables so the demo is credible. Today cables.geojson holds one hand-drawn placeholder, and EMODnet's cable layers have nothing in the Black Sea (checked: 4 French SHOM features plus SEA ME WE2-S5). TeleGeography's public Submarine Cable Map GeoJSON (https://www.submarinecablemap.com/api/v3/cable/cable-geo.json, 756 kB, checked 10:28) contains 4 Black Sea systems: KAFOS, Caucasus Cable System, Georgia-Russia and Kardesa.

## Acceptance

- `maris.context` (or its routes fetch) can take TeleGeography as the cable source: keep only features with segments inside the Black Sea bbox (27.4 40.9 41.8 46.7), clipped to it. Properties: name, source "TeleGeography Submarine Cable Map", licence "CC BY-NC-SA 3.0", `approximate: true` (the routes are schematic), `placeholder: false`. Write data_sources/cables.geojson plus the provenance (URL, fetch time, sha256) the same way the pipelines bundle records it. The placeholder is no longer used. Move the old file aside; do not silently delete it.
- Rebuild data/context. context.summary.json names the 4 cables and has no placeholder cables and no missing expected names (add Kardesa to `routes_expected_names` if needed).
- Re-run only the downstream steps that read context (risk, alerts, then `python -m maris.viewmodel`) for A1F4 (S1D_…T042115…), 0FF7 (…T040437…) and 5C77 (S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77) with MARIS_DATA=/home/jorobg/Coding/Maris/data. Detection and matching must not change: prove that detect.geojson and match.geojson sha256 are unchanged. Report a before/after table per scene: low/medium/high counts and, for every medium/high ship, its nearest cable or pipeline and distance.
- Credits on the web page footer and in the Streamlit app: "Cable routes © TeleGeography Submarine Cable Map (CC BY-NC-SA 3.0), schematic". docs/data-sources.md gets the same line, and notes that a commercial product needs a licence.
- Do not change risk weights or thresholds. `make check` green.

## Approach

1. Add a bounded, cached TeleGeography cable fetch/prepare CLI in `maris/context.py`; clip source segments, retain provenance, archive the replaced bundle, and add Kardesa in `context:`. Synthetic crossing/outside/disconnected/tangent fixtures prove filtering, metadata, cache replay and preservation. Run `make check`.
2. Reuse the verified cache, publish all Black Sea/Kerch systems with reviewed exclusions recorded, rebuild shared context, add the exact web/Streamlit/docs credit and commercial-licence note. Fixture checks prove visible credit, the six approved real names and exclusion provenance with no placeholders. Run `make check`.
3. Snapshot existing context/downstream artifacts and input hashes; rerun risk, alerts and viewmodel only for the three named scene suffixes. Produce before/after counts, medium/high ship distances and unchanged detect/match hashes; fixture risk checks plus `make check` prove the final increment.

## Receipts

- Increment 1: first `make check` exit 2 (new test used unsupported nested `pytest.approx`; corrected without changing its coordinate expectations), 422 passed before failure.
- Increment 1: `python -B -m pytest -q -x tests/test_context.py` exit 0, 73 passed.
- Increment 1: `make check` exit 0, **1552 passed** in 167.67 s; log `/home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/check-1.log`.
- Increment 2 began: `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.context --refresh-cables` exit 0. Exactly one request, fetched **2026-11-29T08:29:49.203539+00:00**. Raw SHA-256 `f965c26f9e015dc27aed01df2116ada937663e979b71abdfea24fd735d22bd64`.
- The source actually has **7** positive-length bbox intersections: Caucasus Cable System, Energy Bridge Cable, Georgia-Russia, KAFOS, Kardesa, Kerch Strait Cable and MedNautilus Submarine System. This differs from the task's four-cable premise; no silent name filtering was applied.
- Paused before rebuilding shared context or rerunning any scene step. Restored the active bundled placeholder and incomplete credit/test edits; the seven-feature candidate remains cached and at `/home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/cables-seven-bbox-intersections.geojson`. The old bundle is also preserved byte-for-byte in `data_sources/cables-before-telegeography-9771395dfb6f68287fc36c740b64f07a689ea247ddac1543a8a5c1c4cc4e0973.geojson`.
- Before-state snapshot and per-scene detect/match/risk/viewmodel SHA-256 values: `/home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/before/manifest.json`; original context and downstream artifacts are alongside it. At the initial pause, verified every snapshotted shared context file and scene artifact unchanged; downstream reruns were deferred until the answer below.
- Resumed increment 2 under the command center answer: MedNautilus's clipped bbox is `(28.6535822, 40.9, 28.9882337, 41.0406176)`; both source segments run southwest from Istanbul into Marmara/on land, without Black Sea/Kerch water. Published the other six systems, preserving source names; recorded the exclusion's reason, ID and clipped geometry in bundle and summary.
- `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.context --refresh-cables --build` exit 0, verified-cache replay with **zero new requests**. Shared summary: 6 cables, 0 placeholders, 0 missing names. Other context layers byte-identical to the snapshot. All three scenes' snapshotted files still matched before downstream work.
- Increment 2 targeted tests caught floating-point projection roundoff in a new fixture assertion, then the old four-name expected list; corrected expected comparisons/names. First `make check` exit 2: 231 passed before an app assertion expecting placeholder cables; app/map assertions updated to require the six real approximate routes. Log: `/home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/check-2.log`.
- Increment 2: `make check` exit 0, **1558 passed** in 172.20 s; log `/home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/check-2-retry.log`.

- Increment 3: synthetic fixture proves hand-calculated proximity changes (0→3 and 3→6 points), exact alert evidence and retained viewmodel scores; targeted test exit 0 (1 passed). Its first run caught a test-only viewmodel field typo (`risk_points` instead of `total_points`), corrected without changing expected scores.
- Increment 3: `python /home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/rebuild-downstream.py` exit 0; all **9** risk → alerts → viewmodel CLI invocations exit 0. Prior outputs preserved in scratch `replaced/<official-scene>/`; original `before/` snapshot retained. Audit JSON: `/home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/after-manifest.json`; full report: `/home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/comparison.md`. All 6 detect/match hashes and every risk setting unchanged. Alert counts 0 / 0 / 18; alert evidence exactly matches the rebuilt risk records.
- Increment 3: final `make check` exit 0, **1559 passed** in 160.74 s; log `/home/jorobg/Coding/Maris/.hk/scratch/055-real-cables/check-3.log`. `git diff --check` exit 0. Final data audit exit 0: six real cable systems, unchanged detect/match hashes and risk settings, all other context layers byte-identical, fixtures 200383 bytes (<1 MB). No further increment or rerun performed.

## Deviations

- A1F4 is the cached official **S1C** product at 20261128T042115, although Acceptance abbreviates it as S1D; use the official product already on disk.
- Added the content-addressed old-bundle archive beside `data_sources/cables.geojson`, as required to preserve the replaced input. No other implementation edits outside the assigned area.
- Initial increment-2 pause under AGENTS.md rule 7 was resolved by the command center answer below: publish six Black Sea/Kerch systems and explicitly exclude MedNautilus's Marmara/land-only intersection. This supersedes Acceptance's four-system count; no risk settings are changed.

## Questions

- None open. Cable-selection question resolved by the command center answer below; six systems published, MedNautilus excluded with geometric evidence and a reason. No additional network request needed.

## Next

- Implementation complete; no further data rebuild needed. Command center can review the changes and receipts. Exact next command from this worktree: `git diff --stat`. No commit, push or server started.

## Answer (command center, Sun 10:50)

Publish every real system whose clipped geometry lies in Black Sea or Kerch Strait water: KAFOS, Caucasus Cable System, Georgia-Russia, Kardesa, Energy Bridge Cable and Kerch Strait Cable. Exclude MedNautilus if its clipped part is only in the Sea of Marmara/Bosphorus or on land; otherwise include it. Record every exclusion and the reason in the summary. Keep the source's own names; set `routes_expected_names` to the published set. Then continue with increments 2–3.

## Before/after scene receipts

Counts are recomputed from risk.geojson; all medium/high ships from either state appear below.
Distances are metres from stored risk evidence (WGS84 ship-centred AEQD, densified routes), rounded to 0.1 m.
Full precision, full input hashes and exact commands: `after-manifest.json` in task scratch.

| Scene | Before low | Before medium | Before high | After low | After medium | After high |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A1F4 | 5 | 0 | 0 | 5 | 0 | 0 |
| 0FF7 | 101 | 0 | 0 | 101 | 0 | 0 |
| 5C77 | 13 | 9 | 4 | 8 | 16 | 2 |

### A1F4

Official product: `S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4`.

No medium/high ships in either state.

### 0FF7

Official product: `S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7`.

No medium/high ships in either state.

### 5C77

Official product: `S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77`.

| Ship | Before level (points) | Before nearest infrastructure | Before m | After level (points) | After nearest infrastructure | After m |
| --- | --- | --- | ---: | --- | --- | ---: |
| ship-000001 | high (6) | cable Balchik–Poti (placeholder) | 57.0 | medium (4) | cable Caucasus Cable System | 3163.8 |
| ship-000002 | medium (5) | cable Balchik–Poti (placeholder) | 1648.8 | medium (3) | cable Caucasus Cable System | 2847.0 |
| ship-000003 | medium (5) | cable Balchik–Poti (placeholder) | 52.4 | medium (3) | cable Caucasus Cable System | 3783.5 |
| ship-000004 | medium (4) | cable Balchik–Poti (placeholder) | 613.5 | medium (4) | cable Caucasus Cable System | 1977.6 |
| ship-000005 | high (6) | cable Balchik–Poti (placeholder) | 1449.5 | high (6) | cable Caucasus Cable System | 637.4 |
| ship-000006 | medium (5) | cable Balchik–Poti (placeholder) | 1226.9 | medium (5) | cable Caucasus Cable System | 1787.6 |
| ship-000007 | medium (4) | cable Balchik–Poti (placeholder) | 2682.7 | medium (4) | cable Caucasus Cable System | 3641.0 |
| ship-000008 | high (6) | cable Balchik–Poti (placeholder) | 1104.7 | medium (4) | cable Caucasus Cable System | 3657.3 |
| ship-000009 | high (6) | cable Balchik–Poti (placeholder) | 1026.7 | medium (4) | cable Caucasus Cable System | 4545.3 |
| ship-000010 | medium (5) | cable Balchik–Poti (placeholder) | 1698.9 | medium (3) | cable Caucasus Cable System | 2227.7 |
| ship-000011 | medium (4) | cable Balchik–Poti (placeholder) | 3204.7 | high (6) | cable Caucasus Cable System | 101.8 |
| ship-000012 | medium (4) | cable Balchik–Poti (placeholder) | 3232.1 | medium (4) | cable Caucasus Cable System | 2231.3 |
| ship-000013 | low (0) | cable Balchik–Poti (placeholder) | 26437.0 | medium (5) | cable KAFOS | 151.2 |
| ship-000014 | low (0) | cable Balchik–Poti (placeholder) | 27498.0 | medium (5) | cable KAFOS | 795.9 |
| ship-000018 | low (1) | cable Balchik–Poti (placeholder) | 85332.0 | medium (4) | cable Kardesa | 4310.2 |
| ship-000025 | medium (4) | pipeline TurkStream | 101379.7 | medium (4) | cable Kardesa | 24172.3 |
| ship-000026 | low (2) | pipeline TurkStream | 67892.3 | medium (3) | cable KAFOS | 6773.1 |
| ship-000027 | low (2) | pipeline TurkStream | 67631.0 | medium (3) | cable KAFOS | 6844.7 |

### Detect/match integrity

Every full SHA-256 below is identical before and after all three downstream CLIs. Risk configuration is also identical.

| Scene | File | Unchanged SHA-256 |
| --- | --- | --- |
| A1F4 | detect.geojson | `4774113188c163e4b130a793b23aab260b1cc658fab69597811cea3bab8d16ca` |
| A1F4 | match.geojson | `b846b93e765d705ee06cef1c2a59ae455727d20b3fcc52a6a5e7822ff9f5a3d6` |
| 0FF7 | detect.geojson | `5b60f178b8c20bb70d1bdc74baaceb6acf4e54cfb81e2c04372a8de3dca19913` |
| 0FF7 | match.geojson | `93b77637cf2a29b31967f22fd02f827d625576adf32a50438241c28f61b239e0` |
| 5C77 | detect.geojson | `66f24bbceefff2b96760703fae21a3c6e533c9c0daad5a247f897cbcbce8fa87` |
| 5C77 | match.geojson | `eeaf2c655938233144ff0f18ecbe2ebdd4955e305292080005884d11777cc82d` |
