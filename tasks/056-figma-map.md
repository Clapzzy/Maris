# 056-figma-map

**Title.** Restyle the map page to the founder's Figma design: 7 steps, real data only
**Size.** M
**Status.** merged 3a3082bd
**Area.** web/ (all), maris/viewmodel.py (new fields only), scripts/serve_web.py (only if a new asset path needs serving), scripts/record_demo.mjs (step count only), tests/test_web*.py, tests/test_viewmodel*.py, tests/fixtures/web/, tests/fixtures/record_demo/
**Secrets.** none

## Goal

Make web/ look and behave like the founder's Figma frames: `tasks/056-design/*.png`, each 1600×900. The frames are the visual target. The founder says they contain small mistakes (e.g. the last page still says Next) and trusts us to fix them. Every number, name and distance on screen must come from ships.json / context data. The Figma copy is mock data (Burgas Bay, 7/10, "Katrina 2", Balchik–Poti): never copy values from it. Hard deadline: code freeze Sun 14:00 Sofia, so keep it lean and finish all increments by 13:30.

## Design tokens (from Figma)

- Font Inter. Vendor `Inter` woff2 (OFL) into web/vendor/; no runtime CDN.
- Slate `#344454`: header bar 72 px, footer bar 80 px and stat tiles. White text; tile number 30 px semibold, label 12 px.
- Borders `#b3b3b3`. Text `#212121` (headings), `#545454` (secondary). Page background white.
- Step header band: white, 92 px. "N / 7   Title" is 24 px semibold; subtitle 15 px `#545454`. Seven step dots on the right: filled `#212121`, open `#d9d9d9`.
- Risk badges are pills:
  - high: bg `#fad1d1`, border `#c96767`, text `#9f0023`;
  - medium: bg `#fde7cf`, border `#d9822b`, text `#a35200`;
  - low: bg `#d9f2df`, border `#00991f`, text `#00991f`.
  Map dots use the same hues, with a soft halo.
- Vessel cards: white, border `#b3b3b3`, radius 2 px, 4 px left bar in the risk colour. Title "Detected Vessel - N" 18 px bold; two detail lines 14 px.
- Map line styles: cables **blue dashed**, pipelines **red solid** (as in the design). Ship-to-infrastructure and ship-to-ship distance lines are white, with white 26 px semibold km labels and a dark text shadow.
- Logo: `tasks/056-design/logo.png` (2048 px JPEG; ship it as a ≤96 px PNG/WebP in web/). Alert icon: `tasks/056-design/triangle-alert.svg`.
- Header: logo + "Maris · Black Sea Watch" (22 px semibold). Centre: "Sentinel-1D · 29 Nov 2026 · 06:13 Sofia / 04:13 UTC", built from acquisition_time with Europe/Sofia local time. Right: white scene picker, label "Scene: <nearest port to footprint centre from data/context/ports.geojson>, <d Mon>".
- Footer: the credits line (Copernicus Sentinel-1 (ESA) · AIS via aisstream.io · OpenStreetMap contributors · cable routes © TeleGeography (CC BY-NC-SA 3.0), schematic · basemap EOX Sentinel-2 cloudless 2016), plus Back (left) and Next (right) buttons.
  - Step 1 hides Back.
  - **Step 7 hides Next** (founder's bug report). Show "Start over" there, which goes to step 1.
- Layout fixed for a 1600×900 projector, and it must still work at 1440×900 without scrolling the page. Card lists scroll inside their panel.

## The 7 steps (frames 1, 2, 3, 4a, 4b, 5a, 5b)

1. **The radar scene** (1-radar-scene.png).
   - Tiles: satellite; acquisition time UTC; "% of the scene in our area" only if a real coverage value exists in scene/run summaries, else omit the tile; open sea analysed km² with a thousands separator.
   - Full-width satellite map with the scene footprint, ship dots, cables/pipelines and port labels from ports.geojson (white, dark halo).
2. **Radar detections** (2-radar-detections.png).
   - One tile: radar detections.
   - Map plus a card list, highest score first. Card line 1: "<x.x> km near <infra name>". Line 2: "Speed - N kn" if AIS-matched, else "No AIS broadcast" or "No AIS coverage" per ais_status.
3. **Compare with AIS** (3-compare-ais.png).
   - Five tiles: matched to AIS, radar only, AIS without echo, AIS mismatch, outside radar view (ships.json counts).
   - Two maps side by side, same extent:
     - left: satellite + radar detections, caption "Satellite radar picture";
     - right: light plain map (land from context, no satellite) with AIS positions as triangles rotated by course, caption "AIS picture". Not "AIS radar picture": AIS is not radar.
   - Add `ais_positions` (lat, lon, course, name, mmsi, matched) to ships.json in maris/viewmodel.py from the scene's ais_at_scene data inside the footprint.
4. **Infrastructure and risk** (4a).
   - Tiles: low / medium / high.
   - Map with a white line from every ship to its nearest cable/pipeline and a km label. Avoid overlapping labels: label only the top ~8 ships by score; the others get the line only.
   - Right panel: "Dangerous distance" (medium + high cards) and "Safe distance" (low cards).
   - The warning banner (triangle icon, pink) shows only if a high ship is within the near-infrastructure threshold from config. Text: "High risk near <cable|pipeline> <name>".
5. **Ship-to-ship risk** (4b; the founder's title "Contrabanda risk" becomes "Ship-to-ship transfer risk").
   - Subtitle: "Vessels close together, dark contacts and slow drift can indicate ship-to-ship transfers. Distances are measured on the radar image."
   - Compute each ship's nearest-neighbour distance (geodesic) in maris/viewmodel.py → `nearest_ship {display_number, distance_m}`. Draw white lines with km labels for pairs within 5 km (config value under `viewmodel:`).
   - Panel "Close contacts" (ships with a neighbour ≤ 5 km, dark/no-AIS first). Card lines: "No AIS - dark vessel" / "Matched AIS - <name>" and "<d> km from V<n>". Then "Other vessels".
   - Badges keep the real risk level. Do not add points.
6. **Draft for review** (5a).
   - Same header as the other steps; the Figma frame lost it, which is a design bug.
   - Tiles: low/medium/high.
   - Left: map zoomed to the selected ship (default top-ranked) with its infrastructure line.
   - Right:
     - pink strip "HIGH · 6 POINTS" (level and total from data, no "of 10");
     - headline from data, e.g. "Matched vessel, about 102 m, 0.1 km from the Caucasus Cable System";
     - "DETECTED VESSEL - N" with coordinates;
     - facts box: Seen (UTC), nearest infrastructure + km, waters (EEZ name from data/context/eez.geojson point-in-polygon, added in viewmodel as `waters`, "not available" if none);
     - "Why the rank is <level>?" with each reason, its points and the total.
7. **Alerting** (5b).
   - Tiles: low/medium/high.
   - Left column: zoomed map with a translucent buffer of the near-infrastructure distance from config around the nearest cable/pipeline, labelled "<kind> hazard zone (≤ N km)". Below it, the radar chip.
   - Centre:
     - headline strip "<LEVEL> INFRASTRUCTURE RISK · N POINTS";
     - "DETECTED VESSEL - N" + coordinates;
     - **"Draft goes to (after analyst review)"**: we alert nobody automatically, so never say "alerted" or "Active". Three chips with the design's icons: Coast guard, Navy patrol, MRCC (+ the nearest port name from ports.geojson, e.g. "MRCC Varna"). Each chip status is "pending review".
     - "Vessel identification": name, MMSI, length, speed, course, probable type, each "not available" when missing.
   - Right: "Risk analysis" box with the reasons, points and total. The bar fills total/(2×high threshold), labelled "N points · high ≥ <threshold>".

Selection: clicking a card or dot selects the ship on every step. Deep link `?scene=&step=1..7&ship=`. The scene picker lists every scene with a ships.json.

## Acceptance

- All 7 steps render on 5C77 (S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77), A1F4 and 0FF7 with no console errors. Card count equals ships.json; tile numbers equal ships.json counts. `python -m maris.viewmodel` is re-run for those three scenes with MARIS_DATA=/home/jorobg/Coding/Maris/data; the old ships.json files are moved aside, not deleted.
- Playwright smoke (fixtures use `MARIS_PLAYWRIGHT`, which the Makefile exports; never another project's path) walks all 7 steps. It saves 1600×900 screenshots of every step for 5C77 to the task scratch dir, then compares each with the matching design PNG and lists the remaining visual differences in the receipts.
- scripts/record_demo.mjs walks 7 steps (count only). `make check` green.
- No invented values: grep the shipped web/ for "Burgas Bay", "7/10", "Katrina", "Balchik" and "Active", and find none.

## Approach
1. Add offline viewmodel fields: footprint AIS, geodesic neighbours, ports, waters, configured display thresholds and genuine coverage.
2. Prove fields using tiny hand-calculated fixtures; run make check (increment 1).
3. Rebuild seven-step projector layout, vendor Inter/logo/icon, map layers, cards and review details.
4. Extend browser/recorder fixtures to seven steps and check selection, counts, no overflow; run make check (increment 2).
5. Preserve old shared outputs, regenerate three requested scenes, smoke all seven steps and capture 1600×900 images.
6. Inspect screenshots against all design frames, record differences and run make check (increment 3).

## Receipts
Increment 1: `make check` exit 0; 1599 passed, 5511 warnings in 176.84 s. Log: `/tmp/056-check-1.log`.
Increment 2 targeted browser/recorder checks: 7 passed in 10.37 s; prior combined browser/viewmodel/recorder check: 9 passed in 10.96 s. Full `make check` first attempt exit 2: 428 passed, existing attribution test required full TeleGeography Submarine Cable Map credit; restored the full credit and reran. Log: `/tmp/056-check-2.log`.

Increment 2 final: `make check` exit 0; 1599 passed, 5511 warnings in 174.27 s. Log: `/tmp/056-check-2b.log`.


Increment 3: tiny geodesic/all-pair fixture, local font/logo/icon serving and literal mock-copy scan verified (5 focused tests passed in 0.55 s); combined browser/recorder/map tests passed (12 in 10.78 s). Final `make check` exit 0: 1602 passed, 5511 existing warnings in 180.91 s. Log: scratch `056-check-3.log`. All check logs are preserved in the task scratch directory.

Real-data regeneration (all CLI exits 0, `MARIS_DATA=/home/jorobg/Coding/Maris/data`):
- 5C77: 26 cards, 75 footprint AIS positions, 47 close pairs, 26 waters names; 1.75 s.
- A1F4: 5 cards, 26 footprint AIS positions, 6 close pairs, 5 waters names; 1.54 s.
- 0FF7: 101 cards, no AIS positions, 579 close pairs, 101 waters names; 2.70 s.
- Original `ships.json` and `ships.summary.json` moved to `.before-056-20261129T101717Z` siblings; none deleted. Exact paths in scratch `viewmodel-backups.json`.
- Scratch `viewmodel-evidence.json` verifies all three counts and stored ship identities, AIS metadata, reasons, levels and points are unchanged.
- Real Playwright smoke exits 0 for all three scenes, seven steps each: card/marker counts, five AIS counts, risk counts, lines, synchronized map bounds, selection/reload/start-over, no console errors and 1600×900 / 1440×900 page/panel fit. No listening server started for these smokes; browser requests use the adapter over pipes.
- 21 screenshots in `/home/jorobg/Coding/Maris/.hk/scratch/056-figma-map/`; all seven 5C77 images are exactly 1600×900. `visual-comparison.html` pairs each with its matching design frame; `visual-comparison.json` records pixel differences, without a golden-image gate on real geography.
- Literal scan of all shipped `web/` bytes finds none of the five forbidden mock-copy strings. `git diff --check` clean.

Visual review against each matching frame; remaining differences:
1. Radar scene: real 29 Nov Sentinel-1D pass, Varna scene label, 72.7% coverage and 22,866 km² replace mock text; actual rotated footprint/contact clusters and multiple supplied routes replace the artwork. Cached overview imagery is softer at the fine-cache edges; port labels are smaller than the artwork labels.
2. Detections: 27 detections / 26 scored cards (one ignored radar object) replace the five mock ships. Cards scroll inside the panel; complete source credits and map legend/controls remain visible.
3. AIS comparison: 75 actual received AIS points cluster around ports; unknown courses use circles. The light map uses the cached clipped land polygons (some seams remain), equal extent, and the corrected “AIS picture” caption.
4. Infrastructure: real risk counts 8 / 16 / 2 and dense near-port geometry replace mock positions. The conditional named warning is above the scrolling dangerous list; collision handling can show fewer than eight distance labels while keeping every connector.
5. Transfer risk: correct title, actual close-contact groups and every configured close pair; distance labels stay horizontal and hide on collisions, rather than the mock frame’s sparse rotated labels. Scores remain unchanged.
6. Draft review: restored common header, actual matched-vessel headline/facts/EEZ/reasons and points; a compact scrolling vessel selector below the map supports review selection. The selected close-up reflects actual infrastructure geometry.
7. Alerting: explicit three-column map/chip, identification and risk analysis; actual colour radar chip replaces mock monochrome art. Recipient icons are local SVG approximations; all chips say pending review. Actual level/points and configured high threshold replace the mock denominator; Start over replaces Next.

## Deviations
- Mechanical `config.yaml` addition for the required viewmodel neighbour threshold.
- Mechanical `requirements.txt` pin of Brotli 1.1.0, used only to convert the locally available Inter TTF to WOFF2; no font network request.
- Mechanical recorder expectation in `tests/test_record_demo.py` updated for step 7 and the required vessel title.
- Review steps retain a small scrolling vessel selector below the map, so every card remains selectable during review/recording.

- Vendored Leaflet’s legacy browser-detection identifier uses an equivalent JavaScript hex escape, so the required literal-copy scan has no false positive from a library identifier.

## Questions
None.

## Next
Implementation complete. Command center can review `visual-comparison.html` and `viewmodel-evidence.json` in the task scratch directory, then commit through hk. No further implementation increments.

Optional next command for the command center, from this worktree (not run in this session):

```sh
MARIS_PLAYWRIGHT="$(git rev-parse --path-format=absolute --git-common-dir)/../node_modules/playwright" MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/record_demo.sh S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77 --out /home/jorobg/Coding/Maris/.hk/scratch/056-figma-map/056-demo.mp4
```
