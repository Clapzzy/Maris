# 027-alerts

**Title.** Drafted alerts for HIGH and MEDIUM risk ships, ready for a coast-guard analyst
**Size.** S
**Status.** ready
**Area.** maris/alerts.py, tests/test_alerts.py, tests/fixtures/alerts/
**Secrets.** none

## Goal

Build-plan task 011. The pitch opens on one decision: "a Black Sea maritime analyst chooses which vessel near a cable needs review first". The alert is the thing that analyst receives. The app (012) already shows `alerts/` when it exists.

## Acceptance

- `python -m maris.alerts --scene SCENE_ID [--min-level MEDIUM]` reads `runs/<scene>/risk.geojson` (contract in tasks/010-risk.md and its tests) and writes `runs/<scene>/alerts/`:
  - `alerts.json`: one record per ship at or above the level, ranked by points then by distance to the nearest infrastructure: id, level, points, reasons text (verbatim from risk), lon/lat, nearest infrastructure name and distance, category (dark / spoofing / matched …), MMSI or null, length, scene id, acquisition time UTC, and `chip` path.
  - `alert_<rank>.md`: a short human alert (English, plain, at most 8 lines): headline ("Dark vessel ~120 m, 1.4 km from Balchik–Poti cable"), time UTC and Sofia, position in degrees-minutes, the reasons line, what to check next ("No AIS within 2 km at scene time; check patrol/VTS"), and a provenance line (Sentinel-1 product, CFAR/YOLO, AIS source). Never claims illegality; it is a "candidate for review".
  - `chip_<rank>.png`: a 1×1 km crop of sigma0 (dB, windowed read only; the source is 4.8 GB) centred on the ship with a small box and a 200 m scale bar.
  - `alerts.summary.json`: counts per level, files written.
- Refuses to overwrite an existing `alerts/` (moves nothing itself); zero qualifying ships writes an empty alerts.json and says so.
- Tests on a fixture risk.geojson and a tiny raster: ranking, text (golden strings), DMS formatting, Sofia time, chip bounds, empty case. `make check` green.

## Decided by the command center

- No sending (email/SMS/webhook): drafts only. Do not modify risk.py or the app.
