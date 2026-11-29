# 060-web-qa

**Title.** Rigorous browser QA of the map page and fixes (web/ only)
**Size.** M
**Status.** merged 546eaeb7
**Area.** web/, tests/test_web*.py, tests/fixtures/web/, dist/qa/060/
**Secrets.** none

## Goal
Before the founder films the demo, test the page like a hostile QA engineer and fix what breaks. Serve it with `MARIS_DATA=/home/jorobg/Coding/Maris/data python scripts/serve_web.py --port <free port>`. Playwright comes via MARIS_PLAYWRIGHT (Makefile) or /home/jorobg/Coding/Maris/node_modules/playwright. Design target: tasks/056-design/*.png.

## Acceptance
- Cover 3 scenes × viewports 1920×1080, 1600×900, 1536×864, 1440×900, 1366×768, 1280×720 × 7 steps. Fail on: console errors, failed requests, page scroll, hidden/clipped text, overlapping km labels (bounding boxes), labels outside the map, cards ≠ ships.json, tiles ≠ counts, mock text, "undefined"/"NaN"/raw ISO dates.
- Interactions: every card and every map dot click (selection syncs across steps); Back, Next, Start over, step dots; keyboard (Tab/Enter, arrow keys if supported); scene switch mid-walkthrough; browser back/forward with deep links; window resize mid-step; zoom in/out to 13.
- Visual comparison with the 7 Figma frames: list the differences, and fix those that are clearly bugs.
- Fix bugs in web/ only; add a regression test for each. Leave a dist/qa/060/report.md with before/after screenshots. `make check` green. Finish within 45 minutes.

## Approach
1. Add a repeatable browser audit over all 126 real scene/viewport/step combinations; capture baseline screenshots, fix label bounds/focus/history regressions, and run `make check`.
2. Exercise all vessel selections, navigation, history, keyboard, scene switching, resizing and zoom; add tiny fixture regressions for bugs, fix in `web/`, and run `make check`.
3. Compare all seven design frames, capture final evidence, finish `dist/qa/060/report.md`, run `make check`, and record handoff.
Expected fixture values come from ships/counts documents and independently specified navigation/layout assertions.

## Receipts
- Increment 1, initial `make check`: exit 2; 1 failed, 1471 passed. New matrix caught clipped fixture port labels; full log `dist/qa/060/check-1-initial-failed.log`.
- Card focus, marker focus and scene-history regressions reproduced before fixes: 3 failed (exit 1).
- After fixes, targeted browser regressions: 7 passed (exit 0).
- Increment 1 `make check`: exit 0; 1606 passed in 232.42 s (`dist/qa/060/check-1.log`).
- Full real interaction rerun: exit 0; 670 cards, 938 dots, zero failures/errors. Shared 5C77 gained two separately counted examples during QA; input hashes recorded.

- Increment 2: rapid Back/Forward race reproduced (exit 1), then fixed; expanded targeted browser regressions: 9 passed (exit 0).
- Increment 2 `make check`: exit 0; 1608 passed in 229.69 s (`dist/qa/060/check-2.log`). Real matrix 126/126 passed. Expanded real interaction run rejected because shared inputs were regenerated during QA; replay latest inputs in increment 3.

- Increment 3: risk-color regression reproduced (exit 1), fixed in `web/`; all web tests passed (18, exit 0). Final real layout matrix: 126/126 passed, zero errors; final radar/AIS audits passed on stable matching hashes; final suite receipt below.

- Increment 3 prior full check: exit 0, 1609 passed in 206.66 s; source/coverage changed before completion for AIS keyboard handling, requiring a rerun.
- AIS Enter defect reproduced (exit 1), fixed; all 7 targeted regressions passed (exit 0). Final AIS sweep: 101 pointer / 101 keyboard / 101 cross-step selections, zero errors, stable inputs.
- Increment 3 rerun: exit 2, 1473 passed; caught accidental README overwrite. READMEs restored; static guard 3 passed (exit 0). README restoration verified by the final full-suite receipt below.

- Increment 3 final `make check`: exit 0; **1610 passed in 191.18 s** (`dist/qa/060/check-3.log`). All three increments green; finished 2026-11-29 12:24 UTC (about 33 minutes). Final 126-case matrix, 670 card / 938 radar-dot clicks, and 101 AIS pointer / keyboard activations passed with zero errors and unchanged input hashes.

## Deviations
No code-scope deviations. Shared `ships.json` inputs changed during QA (including two 5C77 examples); audits now record hashes and reject changes during a run. `dist/` is already ignored; artifacts require explicit collection by the command center.

## Questions
None.

## Next
Ready for command-center review and collection; no implementation remains. QA artifacts are under the already ignored `dist/qa/060/`. Exact next command:

```sh
cat dist/qa/060/report.md
```
