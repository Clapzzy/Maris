# 060-web-qa

**Title.** Rigorous browser QA of the map page and fixes (web/ only)
**Size.** M
**Status.** open
**Area.** web/, tests/test_web*.py, tests/fixtures/web/, dist/qa/060/
**Secrets.** none

## Goal
Before the founder films the demo, test the page like a hostile QA engineer and fix what breaks. Serve it with `MARIS_DATA=/home/jorobg/Coding/Maris/data python scripts/serve_web.py --port <free port>`. Playwright comes via MARIS_PLAYWRIGHT (Makefile) or /home/jorobg/Coding/Maris/node_modules/playwright. Design target: tasks/056-design/*.png.

## Acceptance
- Cover 3 scenes × viewports 1920×1080, 1600×900, 1536×864, 1440×900, 1366×768, 1280×720 × 7 steps. Fail on: console errors, failed requests, page scroll, hidden/clipped text, overlapping km labels (bounding boxes), labels outside the map, cards ≠ ships.json, tiles ≠ counts, mock text, "undefined"/"NaN"/raw ISO dates.
- Interactions: every card and every map dot click (selection syncs across steps); Back, Next, Start over, step dots; keyboard (Tab/Enter, arrow keys if supported); scene switch mid-walkthrough; browser back/forward with deep links; window resize mid-step; zoom in/out to 13.
- Visual comparison with the 7 Figma frames: list the differences, and fix those that are clearly bugs.
- Fix bugs in web/ only; add a regression test for each. Leave a dist/qa/060/report.md with before/after screenshots. `make check` green. Finish within 45 minutes.
