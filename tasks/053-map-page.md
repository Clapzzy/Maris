# 053-map-page

**Title.** Bare map page: ships coloured by risk, ranked vessel cards, distance lines, detail card (reads ships.json)
**Size.** M
**Status.** merged 49f95c68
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

1. Add a read-only HTTP adapter, vendor the existing local Leaflet distribution, and create the static shell.
   Prove scene enumeration, chips, cached tiles/credit, fallback and path boundaries with a tiny fixture.
2. Implement five-step navigation, deep links, map layers, ranked cards, real-only stats and factual detail.
   Translate the length reason using config; prove rendering and selection against hand-written fixture data.
3. Exercise A1F4 and 0FF7 through all five steps using Playwright; save screenshots in task scratch.
   Cover missing fields, examples, navigation and offline assets; finish with the full check suite green.
Each increment runs `make check`. Browser tests intercept local requests without starting a server.

## Receipts

- Increment 1: `make check` exit 0 — 1513 passed (171.32 s); scene/assets/cache/path-boundary fixture tests included.
- Increment 2: `make check` exit 0 — 1515 passed (149.57 s); Playwright fixture passed.
  Log: `/home/jorobg/Coding/Maris/.hk/scratch/053-map-page/increment-2-check.log`.
- Increment 3: `make check` exit 0 — 1518 passed (151.27 s), 5383 existing dependency warnings.
  Log: `/home/jorobg/Coding/Maris/.hk/scratch/053-map-page/increment-3-check.log`.
- Final targeted fixtures: `python -B -m pytest -q tests/test_web*.py` exit 0 — 8 passed.
  Covers plain/cached basemap, examples with real-only counts, missing values/chips, empty scenes,
  text escaping, selection/panning, step dots, Back, reload and deep links.
- Real-data smoke exit 0:
  `node tests/fixtures/web/smoke.mjs /home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.hk/scratch/053-map-page real`.
  A1F4: 5 cards; 0FF7: 101 cards, each equal to its ships.json length through all five steps.
  No console errors, failed requests or external requests; chip, counts, distance lines and reload assertions passed.
  Log: `/home/jorobg/Coding/Maris/.hk/scratch/053-map-page/real-smoke.log`.
  Ten screenshots: `/home/jorobg/Coding/Maris/.hk/scratch/053-map-page/{A1F4,0FF7}-step-{1,2,3,4,5}.png`.
  Reviewed A1F4 step 4 and 0FF7 step 5; actual cached EOX imagery and its credit render offline.
- `git diff --check` exit 0; fixtures total 808 KB (under 1 MB).

## Deviations

- Authorized labels-only edit to `maris/viewmodel.py`: threshold wording comes from config, including custom viewmodel config paths. No scoring changes.
- `Makefile` already collects `tests/test_web*.py`; no Makefile change was needed.
- Browser requests use the production adapter over pipes so the smoke does not start a server.
- Optional precomputed `demo-land.geojson` plus matching `demo.summary.json` supplies the OSM-style fallback; no data is generated or overwritten.

## Questions

None.

## Next

Command center: from this worktree, launch the map (not started in this session):

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data python scripts/serve_web.py --port 8700
```

Open `http://127.0.0.1:8700`. Styling variables and repeatable smoke instructions are in `web/README.md`.
