# 027-alerts

**Title.** Drafted alerts for HIGH and MEDIUM risk ships, ready for a coast-guard analyst
**Size.** S
**Status.** merged 19d93533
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

## Approach

1. Increment 1: validate/copy risk records, filter and rank by points/distance, and draft plain alerts with verbatim reasons and honest provenance.
2. Prove ranking, minimum levels, golden text, degrees-minutes rollover/hemispheres and Sofia winter/summer time on synthetic risk fixtures; run `make check`.
3. Increment 2: add configurable 1 km, window-only linear-VV to dB chips with centre box, 200 m bar, source bounds and scene/time PNG metadata.
4. Prove native raster windows, geodesic crop bounds, edge padding, known dB pixels, box/bar and bounded reads on a tiny generated raster fixture; run `make check`.
5. Increment 3: add CLI, input provenance checks, protected alerts-directory publication, empty-scene output and small summary with inputs/settings/runtime/files.
6. Prove CLI artifacts, JSON/Markdown/PNG provenance, empty output, overwrite refusal and failure cleanup with temporary fixture runs; run `make check`, update this record and stop.

## Receipts

- Increment 1: `make check` — exit 0, 689 passed in 40.79 s (existing dependency warnings). Fixture ranking, verbatim reasons, golden Markdown, coordinates, Sofia winter/summer, provenance, and invalid inputs passed.
- Increment 2: `make check` — exit 0, 700 passed in 36.01 s (dependency warnings). Tiny-raster checks cover geodesic bounds, one bounded VV window, hand-calculated -20 dB/51-gray pixels, marker/bar pixels, edge/outside padding and PNG provenance.
- Increment 3: `make check` — exit 0, 724 passed in 40.74 s (dependency warnings). End-to-end CLI verifies all 11 default output files and both identical summaries, HIGH filtering, unchanged input hashes, empty scenes without a raster, existing app draft/summary loading, source identity/time/units validation, missing MARIS_DATA, custom match radius and GDAL cache, overwrite refusal (directory/file/live or broken symlink/root summary), chip failure cleanup and concurrent publication rollback.
- `git diff --check` — exit 0. Total checked-in fixtures are approximately 97 KB (under 1 MB); the 160 × 160 two-band raster is generated only in temporary test directories. No network calls, dependencies, shared-data writes, real-scene runs, commits or servers.

## Deviations

- Mechanical addition: an `alerts` settings section in `config.yaml` for chip dimensions/rendering; no risk/app changes or new dependencies.
- Publish the summary inside `alerts/` as requested and mirror it at the run root to satisfy the pipeline inspector/app summary contract.
- No other changes outside the assigned area plus this task record. JSON includes the Markdown text for the existing app reader, with run-relative chip/alert paths. Unknown detector/AIS provenance and placeholder infrastructure are disclosed rather than inferred; AIS-only chips are centred on the reported AIS position and labelled as unconfirmed by radar.

## Questions

- None. Real-scene validation remains for the command center once risk/sigma0 outputs are ready; fixture results are not vessel-detection accuracy or whole-scene performance claims.

## Next

- No further implementation increments remain. Command center: set `SCENE_ID` to an official product with ready `risk.geojson` and `sigma0.tif`, and no existing `alerts/` or `alerts.summary.json`, then run:

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.alerts --scene "$SCENE_ID" --min-level MEDIUM
```

- Inspect `runs/$SCENE_ID/alerts/alerts.json`, `alert_1.md`, `chip_1.png` and `runs/$SCENE_ID/alerts.summary.json`; empty qualifying sets intentionally have no Markdown/chips. Existing outputs are preserved; the command never sends alerts or relocates old drafts.
