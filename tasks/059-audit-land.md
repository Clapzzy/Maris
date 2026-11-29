# 059-audit-land

**Title.** Audit: are any detections on land, in ports or on fixed objects? (report only)
**Size.** S
**Status.** open
**Area.** dist/qa/059/ only (read-only; no code changes)
**Secrets.** none

## Goal
Founder: on the map some ships look like they are on land. For all three scenes in data/runs (MARIS_DATA=/home/jorobg/Coding/Maris/data; demo S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77), test every detection in ships.json against data/context/land.gpkg (OSM land polygons), the run's mask.tif, ports.geojson (distance to port) and the ignore layer.

## Acceptance
- Per ship: on_land (true/false), distance to the coastline (m), inside a port basin or harbour (yes/no), distance to the nearest port point, and the radar chip path. Render a 3×N contact sheet of chips for every ship within 500 m of land or on land, and a zoomed map of the Varna and Burgas areas with the dots over OSM land.
- Verdict per suspicious ship: real ship in port or anchorage / likely false alarm (pier, breakwater, crane) / georeferencing offset. Estimate any systematic offset between the radar positions and the OSM coastline.
- dist/qa/059/report.md with a plain-English summary at the top. No code changes. Finish within 40 minutes.
