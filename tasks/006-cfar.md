# 006-cfar

**Title.** CFAR ship detector with length estimate and quicklook
**Size.** S
**Status.** merged d36fa5b6
**Area.** maris/detect.py, maris/cfar.py, config.yaml (detect keys), tests/test_detect.py, tests/fixtures/detect/
**Secrets.** none

## Goal

The detector the demo is built on (decision D1): classic CFAR, no training, explainable to judges. YOLO later writes the same output.

## Acceptance

- `python -m maris.detect --scene <scene> --method cfar` reads `prep.tif` and `mask.tif` (task 005 contract; read the merged code for exact names) and detects on VV in linear power (undo the dB scaling, or read `sigma0.tif`) with a two-parameter CFAR: background ring mean + k × std, with a guard gap (defaults: guard 5 px, background ring to 15 px, k = 5, all in config), computed efficiently with box filters, not per-pixel loops.
- Connected bright pixels form one candidate; drop candidates under 3 px or outside the sea mask; length = longest axis of the blob × 10 m (state the pixel size used); confidence = peak SNR in dB.
- Writes `detect.geojson` (one point per ship: lon, lat, length_m, confidence, method `cfar`, pixel row/col, chip path), 64 × 64 px image chips as PNG under `chips/`, `detect.summary.json` (count, length histogram, parameters) and `detect.png` (quicklook with red circles).
- Tests: a synthetic sea-clutter image (seeded gamma noise) with 5 planted ships of known size and position, one on land: expect 4 detections at the planted pixels (±1 px), no detection on land, lengths within 1 pixel.

## Approach

1. Add a hand-specified split-target fixture; regress whole-array and tiled clustering, transitive groups, peak position and union length. Implement centre-distance/length and dilated-blob merging; run `make check`.
2. Regress configuration validation and published CLI count/chips/positions/summary for split ships. Expose merge distance, length factor and dilation in detect config and describe output rules; run `make check`.
3. Regress the observed eight-response geometry on a bounded real-data-derived test case with independent grouping expectations. Verify isolated real-scene outputs give five ships and preserve all four eligible AIS contacts; run `make check` and record receipts.

The newest finding is the user's 11:50 split-response instruction, supplemented by the re-inspection in `006-cfar.inspect.md`. Earlier speckle, quicklook and memory fixes remain covered. Preserve all existing real outputs; use a new isolated root for validation. Long full-scene processing belongs to command center; bounded scene windows can validate the changed clustering here.

## Receipts

- Split fix increment 3: the actual before-fix module returns two responses for the A1F4 north-pair reconstruction instead of the required one ship. Added independent metre/sampling, inclusive distance/dilation, length-factor, permutation and concavity regressions. Final `make check` exit 0: **901 passed in 54.57 s**. Log: `/home/jorobg/Coding/Maris/.hk/scratch/006-cfar/split-increment3.check.log`. `git diff --check` exit 0.
- Bounded native-scene validation: the 770×540 crop reproduces all eight original component centroids/counts/lengths before merging, then the real detector CLI writes **5 points / 5 chips** in **0.329 s**, process peak **244.152 MiB**. Quicklook visually checked. **4/4 AIS within configured pipeline gate 2,000 m; 3/4 within historical YOLO comparison gate 150 m**. Nearest distances are 115.946, 187.875, 73.344, 147.735 m; IDs and source filenames are in `/home/jorobg/Coding/Maris/.hk/scratch/006-cfar/split-window-comparison.json`. Initial `validate_split_window.py` exit 1 honestly records the failed 150 m preservation assertion; `report_split_window.py` exit 0 records both gates without changing either config. This is a crop verification, not a full-scene rerun or held-out recall estimate.
- Command-center launcher fixture exit 0: four hand-planted responses produce two ships; rerun refuses the existing isolated directory. No full-scene job started.

- Split fix increment 2: config regression first failed (negative merge distance accepted), and publication regression first failed (4 instead of 2). After config/summary integration, `make check` exit 0: **892 passed in 56.67 s**. Log: `/home/jorobg/Coding/Maris/.hk/scratch/006-cfar/split-increment2.check.log`.

- Split fix increment 1: new split-target fixture first failed (4 candidates instead of 2); whole-array and 16/32/64 px tiled paths now pass. `make check` exit 0: **884 passed in 45.74 s**. Log: `/home/jorobg/Coding/Maris/.hk/scratch/006-cfar/split-increment1.check.log`.

- 28 Nov quality fix increment 3: black-prep quicklook regression first failed at median=0; corrected dB preview and hand-calculated averaging tests pass. Final `make check` exit 0: **718 passed in 36.01 s**; full log `/home/jorobg/Coding/Maris/.hk/scratch/006-cfar/quality-increment3.check.log`. The actual before-fix CFAR module also fails the new alternating 2/6 intensity regression (two blobs instead of one), while the corrected whole-array and tiled paths pass. Isolated real-scene CLI exit 0: **144 → 8**, **4/4 eligible AIS preserved**, **0/8 pure-speckle chips** by complete visual inspection, 156.467 s runtime and 322.129 MiB peak RSS. Comparison script exit 0. Final `git diff --check` exit 0; all fixtures total 98,013 bytes. No remaining supplied blocker/major findings.

- 28 Nov quality fix increment 2: weak-cluster regression first failed (two blobs returned instead of the sole three-pixel strong ship). Added a 12 dB minimum peak/ring-mean contrast after complete tile-component merging. `make check` exit 0: 710 passed in 40.34 s. Bounded real checks cover all 144 old detection neighborhoods and all four AIS positions inside mask=1; the strong contacts survive. An 11.1 dB shoreline response motivated 12 dB rather than the initial 10 dB trial.

- 28 Nov quality fix increment 1: Gamma-tail regression first failed (missing `gamma_threshold`). After replacing mean+k*std, `make check` exit 0: 706 passed in 38.14 s. Hand-derived exponential and two-look Gamma tails, probability/scale behavior, constant rings, existing synthetic ships, seam equivalence and the bounded-memory subprocess pass. Default PFA is 1e-6 per eligible pixel; ring remains 50 m guard / 150 m outer radius at 10 m sampling.

- Fix increment 3: summary regression first failed on missing `peak_memory_mib`; after instrumentation and the memory probe, `make check` exit 0, 554 passed in 23.14 s. A fresh single-threaded subprocess processes 3,073 × 2,049 procedural pixels across 35 windows under a 2 GiB address-space limit, preserves the three independently specified ships (523/523/5 px), and records 152.371 MiB peak RSS in the standalone receipt. Largest read is 542 px per axis. Final `git diff --check` exit 0; all fixtures total 79,034 bytes.

- Fix increment 2: large-raster regression first failed at `mask.read(1)` without a window; preprocessing cache regression first failed at the uncapped GDAL default. After integration `make check` exit 0, 553 passed in 20.33 s. Full CLI runs with 64 px cores; the 40,000 × 30,000 recording fake accepts only 94 px halo reads, validates the 128 MB cache, and stops after several windows; a bad mask in a later tile publishes nothing. Preprocessing reads are all windowed or bounded by quicklook size.

- Fix increment 1: tiled regression first failed (missing tiled API); after implementation `make check` exit 0, 546 passed in 21.12 s. Three seeded-scene tile sizes and hand-planted edge/corner/long-blob cases match whole-array measurements to 1e-8; sea/valid counts exclude halo duplication.

- Increment 1: `make check` exit 0; 158 passed in 5.27 s. Seeded 192 × 192 gamma scene yields exactly four sea ships with expected centroids and lengths; hand-computed ring mean/std, 20 dB confidence, guard exclusion, land exclusion, invalid pixels, tiny blobs and 8-connectivity pass.
- Increment 2: `make check` exit 0; 185 passed in 6.06 s. Actual CLI subprocess verifies four detections, exact native pixel centres and nominal lengths, independently enumerated linear-power ring SNR, histogram, all output provenance, 64 × 64 native RGB chips including edge padding, red circles, unchanged inputs and rerun refusal. Empty scenes, downsampling, configuration validation, misaligned grids, wrong scene/time, nonbinary mask, existing/broken-symlink outputs and interrupted-publication cleanup pass.
- Final `git diff --check` exit 0. Only upstream rasterio/affine/NumPy deprecation warnings remain. No dependencies added, network calls, real-data runs, jobs, commits or pushes. Fixtures remain well below 1 MB; containers are generated only in pytest temporary directories.

## Deviations

### 28 Nov 11:50 split-response finding and latest inspection

- **Fixed — split-response duplicates.** Cluster accepted blobs transitively when original centres are within `max(merge_distance_m, merge_length_factor × larger original length_m)` or when actual footprints dilated by `merge_blob_dilation_m` touch. Defaults are 150 m, 0.75, 75 m per footprint. Distances use the detector's nominal 10 m sampling. An envelope spatial index limits pair checks; raster reads remain windowed. Real north-pair centres are ~202 m apart (the supplied approximate coordinate differs), but actual edges are ~139 m apart, so dilation merges them. The other two supplied pairs merge by centre distance. Eight responses become five.
- **Fixed — merged measurements and outputs.** Merged position is the brightest linear-VV pixel, with deterministic ties by row/column; length uses the minimum rotated rectangle of the union of original footprints, excluding dilation. Confidence remains the maximum original peak/ring-mean SNR; pixel counts sum the original blobs. Single-blob centroids remain unchanged. All points, chips, histogram and quicklook use the merged set. Tests isolate the original seam-connectivity contract by explicitly disabling post-clustering in that fixture; its original expected values are unchanged.
- **Not fixed at the 150 m comparison gate — four-AIS preservation.** All four ships retain distinct detections and are within the unchanged pipeline match gate of 2,000 m, but the required brightest-pixel position is 187.875 m from MMSI 630001052. Thus the old 150 m YOLO comparison reports 3/4. Keeping 4/4 at 150 m would require changing the requested position rule or comparison semantics. Neither was changed; see Questions. Do not present the result as 4/4 at 150 m.
- **Fixed previously / still covered — speckle, black quicklook and memory findings.** Threshold/ring/contrast logic is unchanged; original eight components are reproduced in the bounded real crop before merging. Existing quicklook, window/cache and memory-probe regressions remain green.
- **Not fixed here — false spoofing / unobservable port AIS.** Latest inspection explicitly assigns this to fix 008; match/risk changes are outside this task. Small-ship recall beyond the four AIS contacts remains unverified because no independent team labels were supplied.
- **Preserved / deferred — full-scene publication.** New artifacts are explicitly isolated under `/home/jorobg/Coding/Maris/data/cfar-split-006-20261128-window/runs/<scene>/`; the inputs are cropped VRT views with source/crop tags. Full-scene replay is left as a tested command-center job under Next. Existing main and earlier quality artifacts are untouched. Only allowed detector/config/test files and this task changed; scratch scripts are in the assigned scratch area. No dependencies, network, commits, pushes, servers or jobs.

### 28 Nov 11:35 inspection findings

- **Fixed — excessive speckle / incorrect probability model.** Replaced `mean + 5*std` with a Gamma intensity survival quantile at configurable `pfa=1e-6`, with local moment fit `L=mean²/variance`, scale `mean/L`, and explicit shape bounds. Uses `gammainccinv(L,pfa)` directly, avoiding `1-pfa` cancellation. Hand-derived one-, two- and four-look fixtures verify the mathematics. For four looks, the old five-sigma rule has PFA 0.0004742485461287348 (474× the new setting). A separate hand-set alternating 2/6 clutter regression returns two blobs with the actual before-fix module and only the power-100 ship after this fix. Summary explicitly distinguishes plug-in model PFA from empirical scene false alarms.
- **Fixed — ring scale and weak tiny clusters.** Retained a 5 px / 50 m guard radius and 15 px / 150 m outer background radius (840 pixels before masking), appropriate to the configured nominal 10 m sampling. Retained the 3 px area cutoff to preserve the original required small strong ship, and added a configurable 12 dB peak/ring-mean floor after complete component merging. Tests cover a five-pixel weak blob, three-pixel strong ship across seams, and two-pixel strong rejection. No per-pixel Python loops or whole-band detection allocations added.
- **Fixed — real-scene quality target, inspected rather than inferred from counts.** On `S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4`, **144 before → 8 after**, over the same 1,392,787 valid sea pixels (~139 km² nominal). All eight resulting chips were visually inspected: **0/8 pure-speckle chips (0%, below 10%)**, each contains a visible ship response. All **4/4 AIS positions inside mask=1** retain a contact; nearest distances are 115.946, 39.839, 73.344 and 77.361 m for MMSIs 538011104, 630001052, 636023370 and 636023373, respectively. Several responses split the same vessel, so eight candidates must not be presented as eight distinct ships. This is same-scene tuning/inspection, not a held-out precision/recall estimate. Labels remain separate at `/home/jorobg/Coding/Maris/data/labels/cfar-a1f4-quality-20261128.json`; code-computed counts and AIS distances are in `/home/jorobg/Coding/Maris/.hk/scratch/006-cfar/quality-comparison.json`.
- **Fixed — all-black `detect.png`.** Quicklook reads bounded native linear VV with area-average resampling, converts to dB, maps configured `[-25,0]` dB to grayscale and overlays red circles. It no longer depends on masked/clipped prepared RGB. Tests fail on the old black RGB path, check hand-calculated linear averages → dB → grayscale, enforce bounded reads and invalid-black behavior. The real preview is 1000×729, 69.103% nonblack, median channel 157; visually checked. PNG metadata and summary state source, scaling and resampling. Native prepared RGB chips retain their contract.
- **Addressed — consider VH or VV/VH.** Read bounded samples of both native bands: VH sea is markedly darker (~0.0005–0.0006 median versus ~0.02–0.04 VV in the inspected windows). Retained VV for the smallest change because Gamma plus peak contrast meets the scene target and preserves all four eligible AIS contacts. A second polarization threshold/fusion would add another fitted model without evidence that it is needed here.
- **No source-data overwrites or out-of-area code edits.** Original real-scene detector/match/risk artifacts remain intact. Isolated results live under `/home/jorobg/Coding/Maris/data/cfar-quality-006-20261128/runs/<scene>/`, using symlinks to the three original immutable inputs. Read-only comparison code and complete chip contact sheet are under the assigned scratch directory. No dependencies, network calls, jobs, commits, pushes or servers. No review/inspect files existed. The brief Burgas Bay scene validation finished in 156.467 s at 322.129 MiB RSS; no whole-Black-Sea work was launched.

### Earlier memory fixes (historical; preceding this quality pass)

- **Fixed — live blocker: full-band VV/mask allocations caused 11 GB RSS and OOM.** Detector now reads 512 × 512 cores with 15 px background halos (at most 542 × 542 samples per band), validates each mask window, and accumulates core-only counts. GDAL cache is capped at configurable 128 MB. Live boundary components retain only area, centroid sums, peak ratio and convex hull; completed fragments are merged before applying the area cutoff. No whole-scene pixel arrays or label rasters are allocated.
- **Fixed — boundary correctness required by the memory fix.** Seeded and hand-specified fixtures compare tiled/untiled centroids, lengths, pixel counts and confidence to 1e-8, including both diagonal corner directions, partial edge tiles, fragments individually below minimum area and blobs spanning several tiles. Floating-point ring sums can differ at roundoff level because integral images restart per tile.
- **Fixed — preprocessing memory audit.** Native reads were already windowed; quicklook RGB and `mask.read(..., out_shape=...)` are bounded to the configured 1000 px maximum, not native full-band arrays. Added an explicit 128 MB GDAL cache cap by reusing `grd.gdal_cache_mb`. This one context-manager change in `maris/preprocess.py` is outside the original area but explicitly authorized by the live-failure request; no preprocessing algorithm/config changes were needed.
- **Fixed — memory observability.** `detect.summary.json` now names the windowed mode/halo and reports process-lifetime peak RSS in MiB (including imports), using the same convention as GRD summaries. The synthetic 35-window probe measured 152.371 MiB RSS under a 2 GiB address-space limit; fixture source is procedural and creates no large data files.
- **Not fixed/verified here — full-GRD measured RSS below 3 GB.** The code fix and bounded-window regressions are complete; the full-scene measurement is deferred to the command-center job below under the long-work rule. Read-only header inspection confirms the affected scene is 28,618 × 21,167, block tiled, with all three inputs and no detector artifacts. The job has a 3,000,000,000-byte address-space cap to protect the session and records RSS in the detector summary.
- No 006-cfar review/inspection file was present; there are no additional supplied findings. Existing CFAR conventions and output/provenance/overwrite contracts remain in force. Synthetic counts are implementation tests, not pitch precision/recall. No dependencies, network calls, real-data processing jobs, commits, pushes or servers; fixture directory remains under 1 MB.

## Questions

- Which gate defines “4/4 AIS ships kept”: the pipeline's configured 2,000 m, or the historical YOLO comparison's 150 m? **Recommended:** retain the requested brightest-pixel position and use the unchanged pipeline gate for pipeline retention; explicitly report 3/4 at 150 m. If 150 m is mandatory, clarify whether extent-aware comparison is allowed; do not silently move the point or loosen that threshold. Evidence: `split-window-comparison.json`, MMSI 630001052 at 187.875 m.

## Next

Stop after the third green increment. Command center reviews the AIS gate question and isolated cropped artifacts before publication. Main-scene outputs have eight candidates, and all downstream products must be recomputed together when the corrected full-scene set is adopted.

Exact next command:

```bash
scripts/hk spawn review 006-cfar
```

Review inputs:
- Cropped five-ship quicklook and chips: `/home/jorobg/Coding/Maris/data/cfar-split-006-20261128-window/runs/S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4/`.
- Reproducible distance/count receipt: `/home/jorobg/Coding/Maris/.hk/scratch/006-cfar/split-window-comparison.json`.

Read-only receipt command (already run, exit 0):

```bash
env PYTHONPATH=/home/jorobg/Coding/Maris-wt/006-cfar /home/jorobg/Coding/Maris/.venv/bin/python -B /home/jorobg/Coding/Maris/.hk/scratch/006-cfar/report_split_window.py
```

Exact full-scene replay command for command center, **not run in this session**; launcher is fixture-tested and refuses an existing output directory:

```bash
scripts/hk job start cfar-a1f4-split --mem 3G -- /home/jorobg/Coding/Maris/.venv/bin/python -B /home/jorobg/Coding/Maris/.hk/scratch/006-cfar/run_split_scene.py --source-root /home/jorobg/Coding/Maris/data --output-root /home/jorobg/Coding/Maris/data/cfar-split-006-20261128-full --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --config /home/jorobg/Coding/Maris-wt/006-cfar/config.yaml
```
