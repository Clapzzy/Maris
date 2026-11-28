# 053-map-page

**Title.** Bare map page: ships coloured by risk, ranked vessel cards, distance lines, detail card (reads ships.json)
**Size.** M
**Status.** ready
**Area.** web/ (new), scripts/serve_web.py (new), tests/test_web*.py, Makefile (only to add web tests)
**Secrets.** none

## Goal

The founder chose a new map page, "Google Maps for ships", to replace the Streamlit walkthrough for the demo (Streamlit stays as the fallback). The final look comes from Figma on Sunday, so build the structure and data wiring now with plain, neutral styling that is easy to restyle. Work-in-progress screens: tasks/051-design/*.png (header bar with scene picker, 5-step walkthrough with dots, stat tiles, map with coloured ship dots and red cable / dashed pipeline lines, vessel cards beside the map sorted by risk, distance lines with km labels, step 5 detail card: headline, facts table, "Why it ranks first" with points and total).

## Acceptance

- Static page under web/ (no build step; vendored Leaflet or MapLibre, no CDN at runtime so it works offline) served by `python scripts/serve_web.py --port 8700` that also serves data/runs/<scene>/ships.json, chips and the cached basemap tiles under data/basemap/ if present (else a plain OSM-style fallback with credit).
- Scene picker lists every scene with a ships.json. Five steps as in the screenshots, Back/Next and step dots; deep link `?scene=…&step=N&ship=K`.
- Map: footprint, ships coloured by risk_level (low/medium/high, colours from CSS variables), cables and pipelines from ships.json context (placeholder routes visibly dashed/labelled as approximate), on step 4 a line from each card's ship to its nearest infrastructure with the distance in km.
- Cards: display number, risk badge, nearest infrastructure + km, AIS name and speed when matched, "No AIS coverage" / "No matching AIS broadcast" otherwise, length rounded to m, type label as given. Clicking a card or dot selects the ship and pans to it.
- Detail (step 5): selected ship or the top-ranked one; headline built from data only; facts table; reasons with points and total; radar chip. Never invent values: missing → "not available".
- Plain-English reason labels: fix the ones in maris/viewmodel.py that read like config ("Ship length exceeds the configured threshold" → "Long ship (over 100 m)" using the threshold value from config). You may edit maris/viewmodel.py labels only.
- Example ships (`example: true`) render like real ones (founder decision: explained in the pitch, no on-screen tag) but stat tiles show real counts only.
- Footer credits: Copernicus Sentinel-1 (ESA), AIS via aisstream.io, OpenStreetMap contributors (ODbL) for pipelines, basemap credit from data/basemap if used.
- Playwright smoke test (node playwright exists at /home/jorobg/Coding/nophyx/web/node_modules/playwright) loads A1F4 and 0FF7, walks 5 steps, asserts no console errors and that card count equals ships.json length; saves screenshots to the task scratch dir. `make check` green.

## From the build plan

Demo laptop runs on cached results, offline. Founder taste: clean editorial, no generic AI styling, no blue/cyan accents (the mock's blue pipeline is a placeholder).

## Decided by the command center

- Do not modify app.py or the Streamlit app.
- Keep CSS in one file with variables so Figma styling is a quick swap.
- Do not run the pipeline; read existing ships.json (A1F4, 0FF7 exist).

## Approach

## Receipts

## Deviations

## Questions

## Next
