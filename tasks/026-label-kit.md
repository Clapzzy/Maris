# 026-label-kit

**Title.** Labelling kit for ArcGIS Pro: sea crops out, labelled ships back in, accuracy scored only inside labelled areas
**Size.** M
**Status.** merged e7a3be11
**Area.** maris/labelkit.py, maris/accuracy.py (labelled-area scoring only), tests/test_labelkit.py, tests/test_accuracy.py, tests/fixtures/labelkit/
**Secrets.** none

## Goal

Teammates hand-label ships on Sentinel-1 crops in **ArcGIS Pro** (their tool; founder's decision 28 Nov 11:30, replaces Label Studio in build-plan task 015). The labels become the held-out test set for the detector decision (CFAR vs YOLO) and the only accuracy number on a slide. The kit must take minutes for a teammate to open and must round-trip without manual fixing.

## Approach

1. Add fixture regressions for point-centred metric squares, edge clamping and the 30% sea floor; implement bounded-read placement and run `make check`.
2. Add failing append regressions for continuing area IDs, preserving existing files and merging manifests; validate scene/split and publish new areas safely, then run `make check`.
3. Add failing CLI round-trip tests for repeatable `--center LON,LAT`, invalid input and merged collection; expose the command, run `make check`, and record receipts/findings/Next.
4. Existing review fixes stay covered by split, duplicate and spatial crop regressions. Use synthetic fixtures only; do not run real-scene kits.

## Receipts

- Point-placement increment 3 red: `python -B -m pytest -q tests/test_labelkit.py -k 'center_cli or center_sea_floor or centered_make_clamps' --disable-warnings --tb=short` exit 1 — 12 failed before CLI/clamping fixes, 7 controls passed (log: `/home/jorobg/Coding/Maris/.hk/scratch/026-label-kit/point-increment-3-red.log`).
- Point-placement increment 3 targeted green: same command exit 0 — 19 passed; `python -B -m pytest -q tests/test_labelkit.py tests/test_accuracy.py --disable-warnings --tb=short` exit 0 — 160 passed in 15.49 s, including all supplied review regressions and the merged-area score (TP=2, FP=1, FN=0, one unreturned-area exclusion).
- Point-placement increment 3 full green: `make check` exit 0 — 919 passed in 57.43 s (log: `/home/jorobg/Coding/Maris/.hk/scratch/026-label-kit/point-increment-3-check.log`). `git diff --check` exit 0; all fixtures total 480 KB. `python -B -m maris.labelkit make --help` exit 0 and shows the repeatable point option. No real-scene commands were run.

- Point-placement increment 2 red: `python -B -m pytest -q tests/test_labelkit.py -k 'centered_append' --disable-warnings --tb=short` exit 1 — all 10 append regressions failed before implementation.
- Point-placement increment 2 green: same targeted command exit 0 — 10 passed; `make check` exit 0 — 904 passed in 54.26 s (log: `/home/jorobg/Coding/Maris/.hk/scratch/026-label-kit/point-increment-2-check.log`).

- Point-placement increment 1 red: `python -B -m pytest -q tests/test_labelkit.py -k 'centered_make' --disable-warnings --tb=short` exit 1 — 14 failed before implementation (log: `/home/jorobg/Coding/Maris/.hk/scratch/026-label-kit/point-increment-1-red.log`).
- Point-placement increment 1 green: same targeted command exit 0 — 14 passed; `make check` exit 0 — 894 passed in 51.64 s (log: `/home/jorobg/Coding/Maris/.hk/scratch/026-label-kit/point-increment-1-check.log`).

- Fixer increment 3 green: `make check` exit 0 — 824 passed in 43.52 s (log: `/home/jorobg/Coding/Maris/.hk/scratch/026-label-kit/fixer-increment-3-check.log`); `git diff --check` exit 0. All fixtures total 452 KB, below 1 MB.
- Fixer increment 3 mutation regression: `python -B /home/jorobg/Coding/Maris/.hk/scratch/026-label-kit/wrong_window_probe.py` exit 1 — the original constant-raster crop test passed despite the injected wrong-window read; both new VV/VH spatial tests failed at the known patch pixels. Mutation is in memory only; production crop code is untouched.
- Fixer increment 3 targeted: `python -B -m pytest -q tests/test_labelkit.py -k 'crop_known_source_patches' --disable-warnings --tb=short` exit 0 — 2 passed with the normal reader.
- Fixer increment 2 red: `python -B -m pytest -q tests/test_labelkit.py -k 'duplicate_returns or geodesic_distance_and_overlap' --disable-warnings --tb=short` exit 1 — 4 duplicate regressions failed before the fix; 2 distinct-neighbour controls passed.
- Fixer increment 2 green: same targeted command exit 0 — 6 passed; `make check` exit 0 — 822 passed in 44.13 s (log: `/home/jorobg/Coding/Maris/.hk/scratch/026-label-kit/fixer-increment-2-check.log`).
- Fixer increment 1 red: `python -B -m pytest -q tests/test_labelkit.py -k 'split_disagreement' --disable-warnings` exit 1 — all 16 regressions failed before the fix (conflicting collection/feature/empty/shapefile splits were accepted).
- Fixer increment 1 green: `make check` exit 0 — 816 passed in 51.52 s.
- Increment 1: `make check` exit 2 (fixture width allowed only one 5 km column; corrected synthetic extent without changing expectations).
- Increment 1: `make check` exit 0 — 659 passed in 29.41 s.
- Increment 2: `make check` exit 0 — 673 passed in 34.22 s.
- Increment 3 preflight: `python -B -m pytest -q -x tests/test_labelkit.py tests/test_accuracy.py --disable-warnings` exit 0 — 96 passed in 14.26 s; `git diff --check` exit 0.
- Increment 3: `make check` exit 0 — 691 passed in 36.73 s. Hand-counted area/split/neutral exclusions, original assignment IDs, unchanged legacy scoring, and synthetic make → edited shapefile → collect → accuracy round trip all pass.

## Deviations

- Requested point placement: fixed — repeatable `--center LON,LAT` selects one metric square per point without AIS ranking, clamps the square inside the raster footprint, reports sea fraction and refuses fractions below 30% (exactly 30% passes). Explicit point requests may overlap. Automatic placement retains its existing rules.
- Requested append/merge: fixed — continue IDs past existing manifest areas, folders and zip names; keep old area records/files/zips, merge the manifest and report total/new areas. Scene/time/split conflicts reject the append. Exclusive publication, rollback and a maker lock protect earlier kits; crop, zip and manifest failures are tested.
- Mechanical edit outside this fixer's area: `config.yaml` adds `labelkit.center_min_sea_fraction: 0.30`; no new dependencies, services or data files. `maris/accuracy.py` is unchanged. Real-scene kits were not run or regenerated.

- Astra minor (constant crop fixture): fixed in the supplied worktree and reverified by this fixer — a spatial fixture supplies known source patches and independent expected VV/VH output arrays across crop block boundaries at 16 and 32 pixels. The wrong-window mutation demonstrates the added coverage. Crop export is unchanged; already-sent real kits were not regenerated.
- Astra major (coordinate-identical duplicates): fixed in the supplied worktree and reverified by this fixer — after reprojection, reject pairs with WGS84 geodesic centre distance ≤5 m AND metric IoU >0.5, regardless of class, including across shapefile/GeoJSON/zip returns. Reasons report distance and IoU; distinct labels from multiple files in the same area remain accepted.
- Mechanical edit outside area for fixer increment 2: `config.yaml` adds the two duplicate thresholds, also recorded in collection summaries. Crop export and accuracy scoring code are unchanged.
- Astra major (split declarations): fixed in the supplied worktree and reverified by this fixer — collection and feature declarations, including shapefile attributes and empty GeoJSON returns, must agree with the manifest before publication. Missing declarations still inherit it.
- Mechanical edit outside area: `config.yaml` adds kit-specific stretch, sea/AIS thresholds and bounded-read settings.
- Collection refuses publication on any rejected feature (with all reasons/counts printed), preventing a partially validated test set from being scored. Only returned areas are declared labelled.
- Selection ranks a deterministic non-overlapping geodesic row grid; metric sea fraction is capped by sampled radar coverage to avoid blank crops. No real scenes were processed and no external services or dependencies were added.

## Questions

- None.

## Next

- Command center: review point placement and append safety, then run the Sulina kit as a job from this worktree. This command adds a 25 km area around 29.80 E, 45.12 N to the S1D kit (or creates it if absent); it preserves already-sent zips and old manifest areas. Real-scene execution was intentionally left to the command center.
- Exact next command (not run in this session):

```bash
scripts/hk job start labelkit-sulina-026 -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.labelkit make --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 --center 29.80,45.12 --size-km 25 --split test --out /home/jorobg/Coding/Maris-wt/026-label-kit/dist/labelkit/S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7
```

- When labels return, collect one representation per label with the merged manifest. Empty named ship files explicitly declare fully surveyed empty areas; only returned areas are scored. Conflicting splits and duplicate labels reject the whole collection with reasons.

## Acceptance

- Added point-placement request: `python -m maris.labelkit make --scene SCENE_ID --center LON,LAT [--center LON,LAT ...] --size-km 25 --split test --out DIR` makes one area per requested point, clamps inside the scene raster, reports sea fraction and rejects only fractions below 30%. Existing areas/zips are preserved, numbering continues, and `manifest.json` merges old and new areas. `--center` and automatic `--areas` are mutually exclusive.

- `python -m maris.labelkit make --scene SCENE_ID --areas N --size-km 25 --split test --out dist/labelkit/<scene>/` picks N non-overlapping 25×25 km areas with the most sea (land mask `$MARIS_DATA/context/land.gpkg`, skip areas under 70% sea, prefer areas containing AIS positions at scene time ±15 min when the AIS log covers it), and for each area `aNN` writes:
  - `<scene-short>_aNN_vv.tif` and `_vh.tif`: 8-bit GeoTIFF in EPSG:4326, 10*log10(sigma0) stretched VV [-25, 0] dB and VH [-32, -8] dB to 1–255 (0 = nodata), with overviews so ArcGIS opens them instantly; read the source in windows only (sigma0.tif is 4.8 GB; the machine OOM-crashed on whole-band reads).
  - `<scene-short>_aNN_area.shp` (polygon, the area outline) and `<scene-short>_aNN_ships.shp`: an empty polygon shapefile in EPSG:4326 with one text field `class` (length 10). ArcGIS Pro edits shapefiles directly.
  - `README_ARCGIS.md`: the step list in "Instructions for annotators" below, with the real file names filled in.
  - a zip per area for sending over chat.
  - `manifest.json`: scene id, acquisition time, split, area id → bounds.
- `python -m maris.labelkit collect --scene SCENE_ID --in DIR` reads every returned file (GeoJSON from ArcGIS "Features To JSON", or the edited shapefile, or a zipped shapefile), matches it to its area by filename or by overlap with the manifest areas, validates (polygons only, inside their area, `class` in ship/platform/unsure case-insensitive, CRS WGS84 or reprojects), computes `length_m` as the long side of each rectangle's minimum rotated rectangle in metres, and writes `$MARIS_DATA/labels/<scene>.geojson` in the accuracy contract (tests/fixtures/accuracy/README.md: scene_id, acquisition_time, split) plus `labelled_areas` (the area polygons) on the collection. It refuses to overwrite; prints counts per area and class; lists rejected features with reasons.
- Accuracy scoring respects labelled areas: when the labels collection has `labelled_areas`, only detections inside them are scored (outside ones are neither TP nor FP, and the report says how many were excluded). `platform` labels: a detection matched to one counts neither TP nor FP (excluded). `unsure` labels: same, excluded. Without `labelled_areas` the current behaviour is unchanged. Tests with hand-counted expectations.
- Tests on a small synthetic raster: crop bounds and stretch, shapefile schema, collect from GeoJSON and from shapefile, length from a rotated rectangle, rejection reasons, area-restricted scoring. `make check` green.

## Instructions for annotators (goes into README_ARCGIS.md)

1. Unzip. In ArcGIS Pro: Map tab → Add Data → add `…_vv.tif`, `…_vh.tif`, `…_area.shp`, `…_ships.shp`. If an image looks black or flat: Symbology → Stretch type "None" (the image is already stretched).
2. Label EVERY ship inside the area outline. Set the scale to 1:25,000 and sweep in rows.
3. Edit tab → Create → `…_ships` → Rectangle. Draw a tight rectangle around the bright body of the ship only (not the cross-shaped glare or streaks). In Attributes set `class`: `ship`, `platform` (fixed structures, gas platforms) or `unsure`.
4. Check doubtful targets on the VH image (sea is almost black there, ships stay bright).
5. Do NOT label: faint "ghost" copies of a bright ship or port shifted along the flight direction, wave/wind patterns, rain cells, piers, breakwaters, the coast, tiny buoys.
6. Edit tab → Save. Send back the whole `…_ships.*` set (zip the .shp, .shx, .dbf, .prj) — or Geoprocessing → "Features To JSON" with "Output to GeoJSON" and "Project to WGS_1984" ticked, and send the .geojson.

## Decided by the command center

- Test-set scenes: S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 (sea on the western shelf; no AIS needed for labels) and S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 (Burgas Bay corner). Both sigma0.tif exist.
- Changing accuracy.py touches the accuracy numbers: Astra reviews this task.
- Do not run the kit on the real scenes yourself; the command center runs `make` as a job.
