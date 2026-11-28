# 051-ship-viewmodel

**Title.** One ships.json per scene with everything the new map page and its vessel cards need
**Size.** M
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
