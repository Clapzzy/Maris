# 042-xview3-benchmark

**Title.** Measure our detectors on expert-labelled xView3 validation scenes
**Size.** M
**Status.** merged 02dfa4de
**Area.** maris/benchmark.py, tests/test_benchmark.py, tests/fixtures/benchmark/
**Secrets.** none

## Goal
The founder is registering for the xView3-SAR dataset and will place validation scenes and the validation label CSV under `data/train/xview3/` (layout as distributed: one folder per scene id with VV/VH GeoTIFFs in dB plus ancillary rasters; a validation.csv with detect_scene_row/column or lat/lon, vessel_length_m, is_vessel, is_fishing, confidence, distance_from_shore_km). That gives an accuracy number on expert labels, independent of our team's labels.

## Acceptance
- `python -m maris.benchmark ingest --xview3 data/train/xview3 --scene <id>`: converts one xView3 scene into our run-dir contract (runs/xv3_<id>/: sigma0.tif as linear power from the dB rasters, windowed only; a sea mask from the scene's shoreline/bathymetry rasters or our land.gpkg when the scene is inside our AOI; labels/xv3_<id>.geojson in our accuracy format with length_m, split=test, classes from is_vessel/confidence: HIGH/MEDIUM vessel → ship, non-vessel → platform/ignored, LOW → unsure).
- `python -m maris.benchmark run --scene xv3_<id> --methods cfar,xview3,hybrid`: runs each detector (local GPU or CPU for cfar; xview3/hybrid via the existing CLIs; give A5000 commands where a GPU is needed), then maris.accuracy per method; writes `dist/benchmark/xview3.md` with precision, recall, F1 by length class and by distance from shore (<2 km, 2–20 km, >20 km), plus counts and scenes used. Note in the table that xView3 models were trained on xView3 data (their validation split is the fairest available, but not independent of the model family).
- Works before the data exists: test on a tiny synthetic scene in xView3's layout. make check green. Document the exact layout you expect in the task file so the founder can check the download.

## Approach
1. Ingest: windowed dB-to-power conversion on a WGS84 grid, ancillary sea mask,
   prepared RGB, test labels and explicit original-product provenance; tiny hand fixture.
2. Run: isolate detector outputs per method, invoke existing detector CLI locally or
   emit A5000 commands, and score with maris.accuracy's shared matching function.
   Hand-count length/shore strata with global matching before grouping.
3. Report/CLI: publish honest method/scene/count tables and provenance, exercise
   synthetic CLI flow, malformed inputs and overwrite refusal; document download layout.
4. Add only mechanical benchmark settings to config.yaml; no network or long jobs.
5. Run make check after each increment; record exit codes and stop after increment 3.

## Receipts
- Increment 1: `make check` exit 2 (269 passed; missing land fallback raised a library exception).
  Added explicit missing-mask validation.
- Increment 1 rerun: `make check` exit 0; 1198 passed (142.91 s).
- Increment 2: `make check` exit 0; 1202 passed (151.22 s).
- Increment 3 targeted fixture checks: exit 0; 24 benchmark tests passed (4.58 s),
  including the real CLI → CPU CFAR → accuracy → Markdown flow, bounded reads,
  projected input, AOI land fallback, publication race and all-method command/report fixtures.
- Increment 3: `make check` exit 0; 1217 passed (148.15 s). Stopped after this green check.
- `git diff --check` exit 0. Fixtures remain below the repository's 1 MB limit.

## Deviations
- Mechanical edit outside the named area: added benchmark window/cache/shore settings to config.yaml.
- Existing detector and accuracy CLIs reject xv3 aliases; accuracy CLI also only accepts cfar/yolo.
  Kept both unchanged: method-isolated workspaces use the real official product name, and
  benchmark calls maris.accuracy.select_labels/score_features/metrics for every method.
  Detailed per-method accuracy outputs and summaries preserve the actual model/method provenance.
- The download directory was empty. No real-data score, live GPU call, network request or job
  was attempted; only generated fixtures and a real tiny CPU CFAR invocation were used.

## Questions
None.

## Next
Implementation is complete; no further increment is planned.
Command center: after download and source-product metadata are present, run the two handoff
commands below in order. The exact next command is:

```bash
scripts/hk job start xv3-ingest --mem 9G -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.benchmark ingest --xview3 /home/jorobg/Coding/Maris/data/train/xview3 --all
```

## Expected download layout and provenance
Pass the parent containing `validation.csv` and scene directories:

```text
$MARIS_DATA/train/xview3/
  validation.csv
  <xview3_scene_id>/
    VV_dB.tif                 # one georeferenced dB band
    VH_dB.tif                 # same native grid as VV
    bathymetry.tif            # georeferenced metres; negative = sea, nonnegative = land
    distance_from_shore.tif   # optional; see units below
    metadata.json            # needed only if raster product_name tags are absent
```

Other ancillary rasters are left untouched. VV/VH may use a projected CRS; ingest
lazily warps to WGS84 with nearest-neighbour sampling, converts `10 ** (dB/10)`
in bounded windows, and writes `sigma0.tif`, `prep.tif`, `mask.tif`,
`shore_distance_km.tif`, and `benchmark_ingest.summary.json` under
`$MARIS_DATA/runs/xv3_<id>/`. Invalid/underflowed power becomes NaN and never sea.
Without bathymetry, a scene wholly inside config's AOI may use an existing
`$MARIS_DATA/context/land.gpkg` and the configured coastal buffer. No downloads occur.

CSV columns: `scene_id`, `detect_scene_row`, `detect_scene_column`,
`vessel_length_m`, `is_vessel`, `is_fishing`, `confidence`,
`distance_from_shore_km`. Row/column indices start at zero and refer to native VV
pixels; centres use column+0.5,row+0.5. Instead of pixel positions, `detect_lon` /
`detect_lat`, `lon` / `lat`, or `longitude` / `latitude` in WGS84 are accepted.
Missing lengths/distances may be blank or NaN; zero length becomes unknown.
HIGH/MEDIUM true vessels become `ship`; HIGH/MEDIUM non-vessels become neutral
`platform`; LOW becomes neutral `unsure` even if vessel status is missing.
Converted label files live under `$MARIS_DATA/labels/xv3_<id>.geojson` with
`split=test`, while explicitly retaining `source_split=xView3 validation`.

A hash-like xView3 scene ID does not establish an acquisition time. Supply the
**actual original Sentinel-1 product name** via VV/VH GeoTIFF `product_name` tags,
a scene-local `metadata.json` containing `{"product_name": "S1A_..."}`, or
`ingest --product-name <OFFICIAL_PRODUCT_NAME>` for one scene. Conflicting source
names or acquisition-time tags fail. Do not invent a product name or date.
Every output retains that product's official name and acquisition interval,
plus the `benchmark_scene_id` alias. No global scene-ID rules are changed.

For shore-distance raster values, set a GeoTIFF band unit of exactly `m` or `km`,
or set `benchmark.shore_distance_unit` in config.yaml after checking the source.
The default is null: undeclared raster units are never guessed. In that case,
TP/FN can still use CSV kilometres, but FP distances remain `unknown`, and the
report warns that known-distance precision is incomplete. Distance 2 km and
20 km are both in the middle bin. Size thresholds come from `accuracy` config.

## Execution and result layout
`ingest --all` selects scene directories containing VV_dB.tif. `run --all` selects
completed ingests; repeat `run --scene` to explicitly select multiple scenes.
Each detector gets an isolated data root at
`runs/xv3_<id>/methods/<method>/`, input symlinks, and the shared models cache.
The unchanged detector CLI sees `runs/<OFFICIAL_PRODUCT_NAME>/` inside that root;
its outputs cannot collide with another method or an operational scene.
`run --commands-only --a5000` prints shell-quoted per-method commands and creates
only input links. CFAR stays local; xview3/hybrid use existing scripts/a5000.sh.
`--ensemble r34` is the default; `--ensemble full` selects the existing full ensemble.

Complete detector outputs can be reused after an interrupted benchmark. Partial
outputs, inconsistent method/ensemble/provenance, and any existing accuracy or
report destination fail without replacement. For a fresh scoring pass, inspect
and archive the previous outputs first; no overwrite flag is provided.

Per-method `accuracy_<method>.json` retains assignments and thresholds;
`accuracy.summary.json` omits assignments. Each ingested scene gets
`benchmark.summary.json`. The combined report is `dist/benchmark/xview3.md` and
`xview3.summary.json` (override the Markdown path with `--out`). It lists every
scene, acquisition, CSV and converted label file. Counts are summed across the
selected scenes before precision/recall/F1 are computed. Matching happens once
per scene before size/shore grouping. Neutral labels and their matches are
excluded by maris.accuracy. No real-data accuracy is claimed until a job runs.

A5000 handoff after download and source-product metadata are present (run these
from this worktree; neither command was started in the implementer session):

```bash
scripts/hk job start xv3-ingest --mem 9G -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.benchmark ingest --xview3 /home/jorobg/Coding/Maris/data/train/xview3 --all
scripts/hk job start xv3-benchmark --mem 9G -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.benchmark run --all --methods cfar,xview3,hybrid --a5000
```

For a single scene, substitute `--scene <id>` on ingest and
`--scene xv3_<id>` on run. On an already configured local GPU omit `--a5000`.
A5000 uses the existing SSH alias and cached checkpoints; no credentials,
services, downloads, or package installs are introduced by this task.
