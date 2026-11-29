# 056-figma-map

**Title.** Restyle the map page to the founder's Figma design: 7 steps, real data only
**Size.** M
**Status.** open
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
