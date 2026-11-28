# 042-xview3-benchmark

**Title.** Measure our detectors on expert-labelled xView3 validation scenes
**Size.** M
**Status.** merged a687cd63
**Area.** maris/benchmark.py, tests/test_benchmark.py, tests/fixtures/benchmark/
**Secrets.** none

## Goal
The founder is registering for the xView3-SAR dataset and will place validation scenes and the validation label CSV under `data/train/xview3/` (layout as distributed: one folder per scene id with VV/VH GeoTIFFs in dB plus ancillary rasters; a validation.csv with detect_scene_row/column or lat/lon, vessel_length_m, is_vessel, is_fishing, confidence, distance_from_shore_km). That gives an accuracy number on expert labels, independent of our team's labels.

## Acceptance
- `python -m maris.benchmark ingest --xview3 data/train/xview3 --scene <id>`: converts one xView3 scene into our run-dir contract (runs/xv3_<id>/: sigma0.tif as linear power from the dB rasters, windowed only; a sea mask from the scene's shoreline/bathymetry rasters or our land.gpkg when the scene is inside our AOI; labels/xv3_<id>.geojson in our accuracy format with length_m, split=test, classes from is_vessel/confidence: HIGH/MEDIUM vessel → ship, non-vessel → platform/ignored, LOW → unsure).
- `python -m maris.benchmark run --scene xv3_<id> --methods cfar,xview3,hybrid`: runs each detector (local GPU or CPU for cfar; xview3/hybrid via the existing CLIs; give A5000 commands where a GPU is needed), then maris.accuracy per method; writes `dist/benchmark/xview3.md` with precision, recall, F1 by length class and by distance from shore (<2 km, 2–20 km, >20 km), plus counts and scenes used. Note in the table that xView3 models were trained on xView3 data (their validation split is the fairest available, but not independent of the model family).
- Works before the data exists: test on a tiny synthetic scene in xView3's layout. make check green. Document the exact layout you expect in the task file so the founder can check the download.

## Approach
1. Reproduce bounded windows from one real scene into scratch; inspect the raster
   exception chain and output layout without modifying shared inputs or running a long job.
2. Increment 1: regress the real write failure with a tiny fixture; use tiled,
   BigTIFF-safe outputs and verify coarse bathymetry alignment; run `make check`.
3. Increment 2: regress hidden chained exceptions; include underlying errors in CLI
   diagnostics while retaining clean validation errors; run `make check`.
4. Increment 3: regress a mixed-success `ingest --all`; continue each scene, report
   statuses and return nonzero for failures; run `make check`.
5. Record each finding and receipts; leave exact ingest/run job commands for the user.

## Receipts
- Fixer increment 3: `make check` exit 0 (1344 passed, 149.88 s).
  Logs: scratch `increment3-red.log`, `increment3-targeted.log`, `increment3-check.log`.
  `git diff --check` exit 0; all fixture source files total 169,083 bytes (<1 MB).
  No further implementation increment or full-scene job was run.
- Post-fix real ingest diagnostic: exit 0; actual ingest path read/wrote a bounded
  512×512 window from scene 0157baf3866b2cf9v on the full WGS84 grid, verified
  finite positive power, uint8 mask, WGS84 and BigTIFF output, then discarded
  the staged partial scene. No run or label was published. Scratch log:
  `real-fixed-ingest.log`.
- Fixer increment 3 red: all four mixed/all-failed/staged-failure regressions exit 1
  (batch stopped early or emitted no status JSON). Full benchmark targeted green:
  exit 0, 32 passed (7.51 s), including the real tiny CPU detector/report flow.
- Fixer increment 2: `make check` exit 0 (1340 passed, 156.80 s).
  Logs: scratch `increment2-red.log`, `increment2-targeted.log`, `increment2-check.log`.
- Fixer increment 2 red: explicit-cause and implicit-context CLI regressions exit 1
  (2 failed: hidden underlying write error); targeted green exit 0 (2 passed).
- Real-scene reproduction: bounded original ingest reads/writes stayed in scratch.
  A sparse 4 GiB boundary probe using real 128×128 VV/VH windows reproduced
  `TIFFAppendToStrip:Maximum TIFF file size exceeded. Use BIGTIFF=YES creation option.`
  beneath `RasterioIOError: Write failed`. Tiled `IF_SAFER` output crossed the same
  boundary and read back exactly. Scratch log: `real-boundary-repro.log`.
- Fixer increment 1 red: targeted tests exit 1 (untiled sigma0 output); coarse
  bathymetry test already passed, so no ancillary warp change was needed.
- Fixer increment 1 green: targeted tests exit 0 (2 passed); `make check` exit 0
  (1338 passed, 151.94 s). Logs: scratch `increment1-targeted.log`, `increment1-check.log`.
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
- Fixed — live raster write failure: reproduced the hidden classic-TIFF limit
  using real-scene pixels and a sparse 4 GiB boundary; all four outputs now use
  tiled deflate with `BIGTIFF=IF_SAFER`. Native float16 VV/VH and coarse bathymetry
  are read through bounded float32 WarpedVRT windows; no dtype/nodata change needed.
- Fixed — CLI hid rasterio/GDAL causes: diagnostics include every explicit cause
  or unsuppressed implicit context, with exception types and no Python stack frames.
- Fixed — `ingest --all` aborted on the first bad scene: each scene now emits
  immediate starting/ok/failed progress to stderr; stdout is a JSON list with
  `benchmark_scene_id`, `status` and either the ingest summary or chained `error`.
  Every selected scene is attempted; any failures make the batch exit 1 after
  emitting the complete list. Successful outputs remain published, failed staging
  is cleaned, and existing output paths are still refused rather than overwritten.
- Fixed — requested test coverage: failing-before regressions cover output tiling,
  real-size BigTIFF selection, hidden causes/contexts, mixed/all-failed batches,
  and staged failure cleanup; coarse bathymetry mask alignment is hand-checked.
- Not fixed (not the failure) — NumPy 2.5/rasterio deprecation warnings: the same
  warnings occur on successful reads; changing shared dependency pins is outside
  this narrowly scoped fix.
- No review/inspect finding files existed; the user's four live-use requests are
  the fixer findings. All real inputs were read-only; all diagnostic outputs
  stayed under the assigned scratch directory. Full ingest and GPU runs are left
  for the command center; no network requests, jobs, or shared-data writes occurred.

Original implementation deviations (historical):

- Mechanical edit outside the named area: added benchmark window/cache/shore settings to config.yaml.
- Existing detector and accuracy CLIs reject xv3 aliases; accuracy CLI also only accepts cfar/yolo.
  Kept both unchanged: method-isolated workspaces use the real official product name, and
  benchmark calls maris.accuracy.select_labels/score_features/metrics for every method.
  Detailed per-method accuracy outputs and summaries preserve the actual model/method provenance.
- At original implementation time the download directory was empty. No real-data score, live GPU call, network request or job
  was attempted; only generated fixtures and a real tiny CPU CFAR invocation were used.

## Questions
None.

## Next
No additional implementation increment is planned. The user starts the full jobs;
only bounded scratch diagnostics were executed in this fixer session.
Run from this worktree so the fixed module is used. Exact next ingest command:

```bash
cd /home/jorobg/Coding/Maris-wt/042-xview3-benchmark
scripts/hk job start xv3-ingest-fixed --mem 9G -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.benchmark ingest --xview3 /home/jorobg/Coding/Maris/data/train/xview3 --all
```

After that job finishes, check its per-scene statuses; failed scenes have no
published ingest. Retry a failed scene with `--scene <id>` after addressing its
reported cause. Existing successful scenes are refused on a repeated ingest.
Then run the completed ingests (the report names the scenes actually included):

```bash
scripts/hk job start xv3-benchmark --mem 9G -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.benchmark run --all --methods cfar,xview3,hybrid --a5000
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
`$MARIS_DATA/runs/xv3_<id>/`. All GeoTIFFs are tiled with `BIGTIFF=IF_SAFER`.
Invalid/underflowed power becomes NaN and never sea.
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
`ingest --all` selects scene directories containing VV_dB.tif, continues after
per-scene failures, prints per-scene status JSON, and exits 1 if any failed. `run --all` selects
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
scripts/hk job start xv3-ingest-fixed --mem 9G -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.benchmark ingest --xview3 /home/jorobg/Coding/Maris/data/train/xview3 --all
scripts/hk job start xv3-benchmark --mem 9G -- env MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.benchmark run --all --methods cfar,xview3,hybrid --a5000
```

For a single scene, substitute `--scene <id>` on ingest and
`--scene xv3_<id>` on run. On an already configured local GPU omit `--a5000`.
A5000 uses the existing SSH alias and cached checkpoints; no credentials,
services, downloads, or package installs are introduced by this task.
