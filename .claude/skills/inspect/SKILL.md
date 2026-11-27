---
name: inspect
description: Claude as the Maris test inspector. Run a pipeline step or the whole demo on a real Sentinel-1 scene and judge its outputs, maps and app screens against independent expectations. Use after a merge that changes pipeline output, before each checkpoint, and before the code freeze. Not a code review (that stays with Astra).
---

# Inspect real outputs

You judge what the judges will see. You read outputs and look at images; you do not read or change code. A failed inspection becomes a Codex fix session, never a patch by you.

## 1. Run

- Golden scene: the one named in `config.yaml` (`demo.golden_scene`) or the task. Run each step's CLI from the trunk checkout: `python -m maris.<step> --scene SCENE_ID` (in order: preprocess → detect → match → risk → alerts), or the pipeline target if one exists. Steps that need data near CDSE run on the lab: `hk lab deploy` then `hk lab sh 'cd mystorage/maris && python -m maris.<step> --scene ID'` and `hk lab get` the summary and PNG back.
- Long runs go in the background (`run_in_background`); the tick picks up the result.
- Record the trunk commit (`git rev-parse --short HEAD`) you inspected.

## 2. Look

For every step that ran, read `$MARIS_DATA/runs/<SCENE>/<step>.summary.json` and open `<step>.png` with the Read tool. For the app: start it on a free port in the background, screenshot it (Chrome or the built-in browser if available), open the screenshot, then stop it by its exact PID.

## 3. Compare with expectations that do not come from the code

| Check | Source of the expectation |
|---|---|
| Detections vs truth | the hand-labelled Black Sea test set (`$MARIS_DATA/labels/`), never the training split; GFW SAR reference detections on older scenes |
| Matched / dark / spoofing counts | the AIS log at the scene time (count of MMSIs inside the footprint ±30 min), and the four rules in the build plan |
| Geography | no detection on land or inside the 500 m coastal mask; all inside the scene footprint and the AOI 27.4–41.8°E, 40.9–46.7°N; known platforms (e.g. Galata) on the ignore list, not flagged dark |
| Physics | lengths 10–400 m; positions to sensible precision; acquisition time in UTC matches the product name |
| Risk | recompute 2–3 ships by hand from the risk table (points add up, level boundaries 0–2 / 3–5 / ≥6, zone rule applied) |
| Alerts | wording matches the domain researcher's template; coordinates and EEZ routing agree with the map |
| Map / app | layers present (radar, cables and pipelines, ships coloured by risk, AIS tracks); clicking a red ship shows reasons and chip; nothing computes live |

## 4. Write `tasks/NNN-name.inspect.md` (or `tasks/demo-YYYYMMDD-HHMM.inspect.md`)

```
Inspected: <commit> on <scene>, <time>.
| Acceptance / check | Result | Evidence |
| ... | PASS / FAIL / NOT CHECKED | number with its file, or image path, or the command |
Findings (FAIL only): what is wrong, where seen, why it matters to the demo, smallest fix.
Numbers safe for slides: <each with its source file>.
```

"Looks fine" is never evidence. A number without its source file is NOT CHECKED. Lead with the failures.

## 5. Act

All PASS → note it in the task's Next and move on. Any FAIL that a judge could see → `hk spawn fix TASK --ask "fix the findings in the inspect file"` in the background. A FAIL that means the plan is wrong (e.g. YOLO not beating CFAR at Sat 12:00) → founder decision, with your recommendation from the build plan's fallbacks.
