# 026-label-kit

**Title.** Labelling kit for ArcGIS Pro: sea crops out, labelled ships back in, accuracy scored only inside labelled areas
**Size.** M
**Status.** ready
**Area.** maris/labelkit.py, maris/accuracy.py (labelled-area scoring only), tests/test_labelkit.py, tests/test_accuracy.py, tests/fixtures/labelkit/
**Secrets.** none

## Goal

Teammates hand-label ships on Sentinel-1 crops in **ArcGIS Pro** (their tool; founder's decision 28 Nov 11:30, replaces Label Studio in build-plan task 015). The labels become the held-out test set for the detector decision (CFAR vs YOLO) and the only accuracy number on a slide. The kit must take minutes for a teammate to open and must round-trip without manual fixing.

## Acceptance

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
