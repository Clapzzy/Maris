# 051-ship-viewmodel

**Title.** One ships.json per scene with everything the new map page and its vessel cards need
**Size.** M
**Status.** merged a93f4020
**Area.** maris/viewmodel.py (new), maris/app_data.py (call only), tests/test_viewmodel*.py
**Secrets.** none

## Goal

The founder's redesign (screenshots in tasks/051-design/, work in progress; final Figma arrives Sunday) is a map with ships coloured by risk, a ranked list of vessel cards, lines from ships to the nearest cable/pipeline with the distance, and a detail card ("Why it ranks first" with points). Whatever the final look, it needs one clean data file per scene. Build that file from existing outputs; no UI work.

## Acceptance

- `python -m maris.viewmodel --scene S` writes `runs/S/ships.json` (and `ships.summary.json`) from existing outputs (risk.geojson, match, shiptype, context, chips). Top level: scene (id, satellite, acquisition time in UTC and Sofia, footprint polygon, sea area km2), counts (detections, matched, radar_only, ais_only, ais_mismatch, no_ais_coverage, outside_radar, low/medium/high), context lines (cables, pipelines with name, source, placeholder flag, attribution), sources list.
- Per ship, sorted by risk points desc then id: display number (1..n), id, lat/lon, risk level and total points, reasons as a list of {label in plain English, points} (e.g. "No AIS broadcast matches this echo", +3), AIS status (matched/dark/no_coverage/...), AIS name/MMSI/speed/course when matched (null otherwise, never invented), length m, type label (as shiptype gives it, e.g. "probable type: cargo (experimental)"), nearest infrastructure {name, kind cable|pipeline, distance_m, placeholder flag, line from ship to the closest point as [[lon,lat],[lon,lat]]}, chip image path, `example: false`.
- `example` flag: `--examples FILE` merges hand-written example ships (same schema) with `example: true` and a required `example_note`; they are never mixed into counts of real detections (counts carry separate `examples` totals). Fixture test proves an example ship cannot lose its flag.
- Plain-English labels for every risk reason code in config.yaml `risk.points` (no "+0" lines for zero-point reasons; list them separately as "context" if useful).
- Works on A1F4 and 0FF7 real data (session may run it); results summarised in the task file with counts. `make check` green.

## From the build plan

Risk reasons and points are already in risk.geojson; do not recompute risk. Distances: WGS84 ship-centred AEQD like risk.py.

## Decided by the command center

- Do not touch app.py or the Streamlit UI; the new page is a later task.
- Example ships exist only because the founder wants 1–2 demo cases; the flag must survive into any UI.

## Approach

1. Build deterministic real-ship records from risk terms; preserve supplied scores, types and AIS identity.
   Tiny hand-authored ships prove ranking, every reason label, zero-point context and real counts.
2. Add offline CLI, scene metadata, credited context lines, AEQD nearest-point connectors and safe chips.
   Tiny equatorial geometry and mask prove distances, footprint/time/area, provenance and output guards.
3. Merge validated examples with an enforced flag and separate counts; verify the CLI on A1F4 and 0FF7.
   Fixture examples prove flags cannot be lost, invalid inputs cannot publish, and real counts stay unchanged.
Run make check after each increment; record exits and real-scene counts here. No UI changes or network calls.

## Receipts

- Increment 1: `make check` exit 0 — 1491 passed (169.34 s); stored-score ranking, AIS isolation, all reason labels and real counts.
- Increment 2: `make check` exit 0 — 1498 passed (171.10 s); offline CLI, WGS84 connectors/sea area, UTC/Sofia time, provenance and output guards.
- Increment 3: `make check` exit 0 — 1510 passed (175.51 s); example flags/notes survive serialization, examples stay out of real counts, invalid examples cannot publish. Log: `/tmp/051-viewmodel-check-3.log`. `git diff --check` exit 0.
- Increment 3 targeted fixtures: `python -m pytest -q -x tests/test_viewmodel.py` exit 0 — 32 passed. An initial endpoint assertion failed because a projected meridian is curved; the pipeline fixture now runs along the equator, where its expected endpoint follows directly from geometry. The cable still tests an interior closest point.
- Real CLI exit 0: `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.viewmodel --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4`.
- Real CLI exit 0: `MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.viewmodel --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7`.
- Both runs now contain `ships.json` and `ships.summary.json`; existing inputs were preserved. Artifact audit passed ranking, sequential display numbers, stored point sums, null unmatched AIS fields, chip existence and example=false for every real card.

| Scene | detections | matched | radar_only | ais_only | ais_mismatch | no_ais_coverage | outside_radar | ignored | low / medium / high | examples | scored cards |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| A1F4 | 5 | 4 | 1 | 0 | 0 | 0 | 59 | 0 | 5 / 0 / 0 | 0 | 5 |
| 0FF7 | 109 | 0 | 101 | 0 | 0 | 101 | 0 | 8 | 101 / 0 / 0 | 0 | 101 |

Counts come from match features; detections includes ignored radar objects, radar_only excludes matched/ignored, AIS-only includes small ships and excludes mismatches/outside. Risk counts refer to real scored cards. Categories overlap with radar_only; they are not additive. Examples have their own total and low/medium/high counts. Saved sea areas: A1F4 141.005289 km²; 0FF7 30905.027672 km² (valid sea inside the processed AOI, WGS84 geodesic mask-pixel areas). All chips are present (5 and 101); both summaries have no warnings. Connector distances agreed with stored risk distances within 6e-11 m on real-data preflight.

`--examples FILE` accepts an array or an object with `ships`; every example requires the same ship fields and a nonempty example_note. The flag is assigned after reading all supplied fields, including a supplied false flag. IDs cannot collide with real ships or other examples. See `tests/fixtures/viewmodel/examples.json` for a complete schema example. No scoring is performed: reasons, totals and levels come from risk output; only connectors/area are calculated offline. Missing optional footprint, area, chip or type evidence remains null.

## Deviations

None. Added the required tiny fixtures under tests/fixtures/viewmodel/ (all repository fixtures remain under 1 MB). app_data.py is called only; app.py, config and dependencies are unchanged. Shared-data writes are limited to the two newly generated artifact pairs.

## Questions

None.

## Next

Command center: review the cached artifacts and integrate the implementation; the later map-page task can read ships.json directly. CLI generation refuses existing outputs.

Exact next command (read-only):
```bash
python -c 'import json; from pathlib import Path; [print(p.parent.name, json.loads(p.read_text())["counts"]) for p in Path("/home/jorobg/Coding/Maris/data/runs").glob("*/ships.summary.json")]'
```
