# Detector comparison — 28 November 2026

**Partial comparison; task 039 adds CPU evidence below.** The corrected 0FF7 raster
and its 109 CFAR detections are available. A5000 hybrid-r34 evidence is available
for A1F4: 5 detections, all 5 CFAR proposals retained, no additions. 0FF7 hybrid-r34 returned 1,503 detections: 75 CFAR proposals kept, 34 removed,
and 1,428 additions. Fresh local r34/hybrid inference is unavailable because
this sandbox exposes no NVIDIA devices. The command-center A5000 validation finished successfully (exit 0).
No held-out accuracy or detector-selection claim follows from these results.

## Inputs and provenance

Paths below use these roots:

- `D = /home/jorobg/Coding/Maris/data`
- `W = /home/jorobg/Coding/Maris-wt/033-operate-detectors`
- `E = /home/jorobg/Coding/Maris/.hk/scratch/032-xview3-detector/evidence-dmicvw_7`
- `P = D/experiments/033-operate-detectors-20261128-resume`
- `R = W/.hk/scratch/033/review-4`

Official scene IDs and acquisition intervals (UTC):

| Short name | Product name | Acquisition |
| --- | --- | --- |
| A1F4 | `S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4` | 2026-11-28 04:21:15–04:21:40 |
| 0FF7 | `S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7` | 2026-11-24 04:04:37–04:05:02 |

Every compared GeoJSON and summary was checked for scene/acquisition provenance,
and its feature count was checked against the summary. Machine-readable
counts, input paths, SHA256 digests, pairwise overlaps, eligible AIS rows and
crop centres are in `R/comparison.json`. Baseline CFAR GeoJSONs and GRD,
preprocess and detection summaries were copied without replacement into
`P/baseline-cfar/runs/<scene>/`; hashes are in `P/manifest.json`.
Source rasters and pipeline outputs were not modified.

The command center completed 0FF7 recalibration and the full downstream rerun.
Its current `D/runs/<0FF7>/grd.summary.json` records **partial** thermal-noise
removal; VV at 29.8E,45.12N is **0.0537769981**. The current CFAR summary has
**109** detections, with the −15 dB VV floor and VH agreement enabled. The
previous count of 10 and the older 169-proposal trial belong to earlier input
or detector revisions and must not be compared as if only the model changed.
A1F4's available baseline remains its historical 5-detection output; its
summary lacks the newer guard keys. The A5000 hybrid run independently proposed
5 using the current guards. A fresh standalone A1F4 CFAR rerun is pending.

## Available comparison

| Scene | Method / evidence | Count | Overlap with available CFAR, ≤150 m | Offshore AIS matched / eligible |
| --- | --- | ---: | ---: | --- |
| A1F4 | CFAR baseline, historical summary | 5 | — | 3/4 (75%) |
| A1F4 | xView3 r34, fresh local | Not checked | Not checked | Not checked |
| A1F4 | Hybrid r34, A5000 | 5 | 5 | 3/4 (75%) |
| 0FF7 | CFAR, corrected raster/current guards | 109 | — | 0/0 — undefined |
| 0FF7 | xView3 r34, fresh local | Not checked | Not checked | Not checked |
| 0FF7 | Hybrid r34, A5000 | 1,503 | 75 | 0/0 — undefined |

The additional **six-model A5000 A1F4 smoke** returned 5 detections, overlap 5
with CFAR, and AIS 4/4 (100%; also 4/4 for ≥50 m). Its source is
`E/full/runs/<A1F4>/detect.{geojson,summary.json}`. This is **full ensemble**,
not a substitute for the missing standalone r34/local rows.

For these rows, the comparisons were recomputed in this session using the
existing `maris.yolo_trial` matching, coastline and crop helpers. Matching is
maximum-cardinality, one-to-one WGS84 geodesic distance **≤150 m**. AIS must be
inside the lookup footprint, preprocess sea mask and positive finite VV, and
outside a local metric **1 km** land buffer. All four eligible A1F4 ships are
≥50 m; the corresponding large-ship recalls are also 3/4. There are no eligible
0FF7 AIS positions (the lookup has **zero rows**), so that scene cannot establish
AIS recall. These are AIS proxy metrics, not held-out human-label accuracy.

The A1F4 AIS position at 27.5677228E,42.4965287N is **191.04 m** from its nearest
hybrid centre. Hybrid retaining a CFAR centre can therefore preserve the
radar target yet miss the AIS gate. The historical standalone r34 output put
its nearest centre at 111.13 m and scored 4/4. That old result is useful context,
but it is not a fresh local run and does not establish a hybrid regression in
ship detection. No thresholds or detections were edited to improve this metric.

For 0FF7, the one-to-one overlap is **75**, leaving **34 CFAR-only** and
**1,428 hybrid-only** detections. The hybrid summary independently records
109 CFAR proposals, 75 kept, 34 removed, 3,139 learned candidates and 1,428
additions. Removing 34 proposals is not evidence of removing 34 false positives;
the additions are unvalidated. Several inspected hybrid-only centres sit on
weak or linear texture rather than obvious isolated bright targets. The count
increase needs held-out labels before any claim that hybrid improves coverage.

Sources per row:

- CFAR: `P/baseline-cfar/runs/<scene>/detect.{geojson,summary.json}`.
- Both hybrid rows: `E/runs/<scene>/detect.{geojson,summary.json}`.
- Full summary paths, detector runtime, GPU memory and overlap details:
  `R/comparison.json`.

## Fresh crop observations

Twelve qualitative observations below use **current rasters**, not the old
black/nodata 0FF7 grid. Each panel is 1,000 m, nearest-neighbour displayed at
−25..0 dB. Row/column coordinates are 1-based. Red is the candidate named by
the file, cyan the preserved CFAR baseline, yellow eligible AIS. In the
CFAR-baseline grid red/cyan coincide by construction; this is not independent
method agreement. Observations are not manual labels or precision estimates.

| # | Evidence file under R | Panel / centre (E,N) | Observation |
| --- | --- | --- | --- |
| 1 | `A1F4-hybrid-r34-a5000.png` | (1,1), 27.5690,42.4979 | Long bright diagonal response. Hybrid and CFAR nearly coincide at its northeast end; yellow AIS lies farther southwest. |
| 2 | `A1F4-hybrid-r34-a5000.png` | (1,2), 27.5677,42.4965 | AIS-centred view of the same response shows the offset behind the 191 m gated miss; this is not an additional ship observation. |
| 3 | `A1F4-hybrid-r34-a5000.png` | (1,3), 27.5777,42.4920 | Elongated bright response with red/cyan close together and yellow AIS displaced along the target. |
| 4 | `A1F4-hybrid-r34-a5000.png` | (1,4), 27.5372,42.4888 | Strong elongated response; hybrid/CFAR centres differ visibly along its length, both near the response; AIS is southwest. |
| 5 | `A1F4-hybrid-r34-a5000.png` | (1,5), 27.4979,42.4628 | Compact bright target with closely aligned detector centres and yellow AIS to the west. |
| 6 | `A1F4-hybrid-r34-a5000.png` | (1,6), 27.5038,42.4588 | Compact bright response with coincident detector markers and no yellow marker visible in this crop; additional marked responses clip the left edge. |
| 7 | `0FF7-hybrid-r34-a5000.png` | (1,1), 29.8000,45.1200 | Corrected Danube sample has continuous textured VV background rather than the old black stripe. No detection is asserted at this diagnostic centre. |
| 8 | `0FF7-hybrid-r34-a5000.png` | (1,2), 29.7370,45.4980 | Hybrid-only red centre lies on dark texture near a brighter vertical feature. An isolated elongated ship is not obvious at this scale. |
| 9 | `0FF7-hybrid-r34-a5000.png` | (1,3), 31.8851,45.3364 | CFAR-only small faint response against textured ocean; no hybrid marker. The crop alone cannot establish whether removal is correct. |
| 10 | `0FF7-hybrid-r34-a5000.png` | (1,4), 30.9039,45.3558 | Both methods mark a compact bright response with narrow vertical streak; their centres nearly coincide. |
| 11 | `0FF7-hybrid-r34-a5000.png` | (3,2), 31.3629,45.1201 | Several hybrid-only red centres follow a roughly vertical textured feature. Cannot determine multiple vessels versus repeated texture responses without labels. |
| 12 | `0FF7-hybrid-r34-a5000.png` | (2,3), 29.8172,45.1645 | Compact bright CFAR-only response with cyan marker and no red marker. Brightness alone does not determine vessel truth or justify removal. |

The blank A1F4 grid slots say “No additional examples”; the renderer does not
repeat observations to fill the 24 slots. The 0FF7 sample is explicitly labelled
a calibration diagnostic rather than a CFAR detection.

## A5000 validation

The current `xview3-032-validate` run started **2026-11-28 14:25:50 UTC**, using
the fixed launcher supplied by the command center (a607dca). It writes `E`.
A1F4 has returned successfully: 5 current CFAR proposals, 5 kept, 0 removed,
0 xView3 additions, **202 MiB** peak GPU reserved and about **1,799 MiB** peak RSS
on **NVIDIA RTX A5000**. This proves an actual A5000 round trip for that scene.
This A1F4 run took 236.08 s including CFAR, with 14.46 s in model inference.
0FF7 also returned: **109 proposed, 75 kept, 34 removed, 1,428 added**, count
1,503; **202 MiB** GPU reserved, **1,798 MiB** peak RSS. It took 824.84 s,
including 315.99 s model inference. Both hybrid outputs are complete.
The job finished **exit 0 at 2026-11-28 14:48:34 UTC**. The six-model A1F4
smoke also completed: 5 detections, 50.64 s detector runtime, **1,974 MiB** GPU
reserved and **2,375 MiB** peak RSS. Its freshly recomputed AIS result is 4/4
and detector overlap is 5. This is one scene's smoke, not full-ensemble
validation over both scenes or a held-out accuracy result.
The job's state and log are
`/home/jorobg/Coding/Maris/.hk/jobs/xview3-032-validate/{state.json,log}`;
`E/hybrid-validation.summary.json` records scene receipts as they land.

The earlier `evidence-9h8yx2uq` run returned the same A1F4 count but then failed
while 0FF7's baseline was temporarily absent during recalibration. An even
earlier attempt failed dependency resolution. Those historical failures do not
supersede the current run or imply the launcher fix is still needed.
The configured A5000 path uses 256 px tiles / 64 px overlap, while local r34
uses 512 / 128 with a 4,800 MiB allocator budget. Changed tile context can
change model output; A5000 results are not evidence of identical local output.
Hybrid keeps CFAR proposals only above vessel probability 0.5 within 100 m;
additions require vessel classification and centre score above 0.75 outside
all CFAR proposal disks. Thresholds are strict and unchanged from config.
No SSH, remote process operation or additional A5000 job was started here.

## Local execution and remaining commands

`maris.detect` has no `--tag`, so method tags are separate data roots under `P`:
`local-cfar`, `local-xview3-r34`, `local-hybrid-r34`, and `a5000-xview3-r34`.
Each retains the official product ID under `runs/` and links cached inputs;
outputs are exclusively created. `W/.hk/scratch/033/operate.py` stages and runs
these commands, and refuses changed GRD/preprocess summary revisions.

Initial attempts with the shared `.venv` failed because it intentionally does
not contain torch. Retrying both xView3 scenes with the existing 031 overlay
(torch 2.9.1+cu128, timm 1.0.22) failed with **CUDA unavailable**. That runtime
reports **0 devices**, `/dev/nvidia*` is absent, and `nvidia-smi` cannot contact
the driver. Hybrid stopped at GPU preflight before its expensive CFAR pass.
A capped `systemd-run /usr/bin/true` probe also failed because this sandbox has
no user scope bus. Installing packages cannot expose the host GPU. Logs:
`W/.hk/scratch/033/{local-attempts.json,local-overlay-gpu.log,resume-systemd.log}`.
No new dependencies, package/config changes or raw-data downloads were made.

Exact host job commands, including the r34 A5000 command and a final comparison
refresh, are in `W/tasks/033-operate-detectors.md` under Next. The A5000 launcher
has a global lock: run that command only after the existing validation exits.

## Returned labels and checks

There are **no files in `D/labels/incoming/`**. The only local label JSON is
`D/labels/cfar-a1f4-quality-20261128.json`, explicitly same-scene Codex tuning/
inspection rather than a returned held-out set. `maris.evaluate` was therefore
not run. `test_set_file: null`; precision, human-label recall and F1 remain
**Not checked**. If returns arrive, use the merged `python -m maris.evaluate`
command in Next with a fresh output directory; it collects the incoming files.

Increment 1 previously passed 1,131 tests. Increment 2 passed **1,167 tests**
(exit 0; `W/.hk/scratch/033/increment-2-make-check.log`). Existing tiny fixtures
under `tests/fixtures/xview3_trial/` supply hand expectations: detector overlap
1, overall AIS recall 2/3 versus 1/3, and large-ship recall 1/2. The operational
comparison smoke confirms these values (`W/.hk/scratch/033/comparison-fixture.log`).
Increment 3 also passed **1,167 tests** (exit 0; 101.29 s;
`W/.hk/scratch/033/increment-3-make-check.log`). All three budgeted increments
are checked green; the remaining local inference is a host operations handoff. No test was changed, weakened or skipped.

## Task 039: recalibrated 0FF7 investigation (CPU)

**Use CFAR on known partial-noise rasters.** No validated xView3 fix was
established. `xview3_trial.reject_uncorrected_noise: true` now rejects known
partial/uncorrected input before model loading, for standalone and hybrid
inference. This is an explicit failure, not an empty successful detection set.
The default pipeline remains CFAR. Historical rasters without quality tags
remain usable but are reported as **unknown**, not certified noise-corrected.
`db_clip_range: null` retains upstream normalization; tile/class/score defaults
are unchanged. Summaries record the input quality and any rejection override.

Evidence root `I = /home/jorobg/Coding/Maris/.hk/scratch/039-xview3-investigate`.
`I/investigate.py`, `windows.json`, `<setting>-<index>.json` and
`evidence.summary.json` hold inputs, thresholds, histograms and results.
Cached torch 2.9.1+cu128/timm 1.0.22 ran pinned r34 with strict checkpoint
loading on **CPU FP32, two threads**. Eight windows are **1024×1024 at 10 m**;
all seven setting runs exited 0. The 0FF7 raster matches review-3's revision.
No downloads, installations, GPU jobs or pipeline-output edits were needed.

Coordinates come from `W/.hk/scratch/033/review-3/comparison.json` and its
qualitative crop review, not a held-out label set:

| Window | Review category | Centre E,N | Noise region at centre |
| --- | --- | --- | --- |
| 0 | 0FF7 hybrid-only speckle | 29.736960,45.497957 | VV IW3 skipped |
| 1 | 0FF7 hybrid-only speckle | 31.430477,45.324031 | IW1 applied; window crosses IW2 |
| 2 | 0FF7 hybrid-only speckle | 29.755450,45.202012 | VV IW3 skipped |
| 3 | 0FF7 hybrid-only speckle | 30.272185,45.131940 | VV IW2 skipped; window crosses IW3 |
| 4 | 0FF7 ship, both | 30.903942,45.355773 | VV IW2 skipped |
| 5 | 0FF7 ship, CFAR-only | 29.817212,45.164473 | VV IW3 skipped |
| 6 | 0FF7 ship, CFAR-only | 31.885055,45.336373 | IW1 applied |
| 7 | A1F4 ship, both | 27.497919,42.462804 | Root tag: applied; no swath assessment |

**(a) Tile context matters but does not cure the false alarms.** Cached
[upstream inference at 558c15a](https://github.com/selimsef/xview3_solution/blob/558c15a979f889851b86a797518268944866e820/inference/run_inference.py)
uses **3584 px / 704 overlap = 2880 stride**, versus A5000 **256/64/192**
and local **512/128/384**. The bounded adapter supports at most 1024 px;
3584 px inference was not run on CPU. The table counts candidates over all
four speckle windows; “adds” applies `is_vessel` and centre score >0.75.
Ship columns concern the four selected centres only: centre within 150 m,
classification, or maximum vessel probability within 100 m >0.5 for CFAR keep.

| Setting | Speckle candidates / adds | Ship centre found / is_vessel | Ship CFAR keep |
| --- | ---: | ---: | ---: |
| 256/64, upstream normalization | 26 / 16 | 3/4 / 2/4 | 3/4 |
| 512/128 | 22 / 14 | 3/4 / 2/4 | 3/4 |
| 1024/256 | 21 / 14 | 3/4 / 2/4 | 2/4 |
| 1024, clip dB to −40…0 | 21 / 14 | 3/4 / 2/4 | 2/4 |
| 1024, skipped-noise pixels excluded | 0 / 0 | 1/4 / 1/4 | 1/4 |
| 1024, normalize with (dB+35)/15 | 2 / 2 | 4/4 / 3/4 | 4/4 |

These cropped-window counts **do not reproduce the 3,139 scene candidates**:
tile origins and FP32 differ. A scene-phase-aligned 256px run used only whole
tiles inside each crop: 12 candidates / 8 adds over a smaller area, 3/4 ship
centres and 3/4 CFAR keeps. Window 0's false centre reappeared at score 0.867
and vessel probe 1.0. Tile phase changes responses without curing the failure.

**(b) The simple “uncorrected swath is brighter” hypothesis is not supported
by these spatially different samples.** `grd.summary.json` rejects VV IW2
and IW3, with maximum annotated noise/A² **−11.71 and +11.25 dB**; VV IW1
and all VH regions are applied. Native swath bounds were rasterized from the
cached raw measurement's 210 GCPs and warped with explicit **GCP TPS** to each
model window. They were never treated as output-grid row/column bounds.

| 0FF7 sampled sea pixels | VV n | VV p10 / median / p90 dB | VH median dB | Normalized VV median |
| --- | ---: | --- | ---: | ---: |
| Applied IW1 | 1,206,230 | −12.09 / −9.58 / −7.16 | −27.17 | 2.028 |
| Skipped VV IW2/IW3 | 3,846,273 | −16.96 / −12.75 / −9.54 | −28.57 | 1.817 |

The normalized median difference is **−0.211**, an affine mapping. VH-invalid
sea fractions in windows 0–3 are **94.1%, 35.4%, 41.1%, 32.5%** versus A1F4's
0%. Missing channels become normalized zero; centres require both valid.
This discontinuous context is another domain mismatch. Spatially different
samples and the absence of a matched before/after-correction raster prevent
attributing the failure solely to thermal noise.

**(c) Masking is not a ship-preserving fix.** Explicit quality exclusions zero
both channels and gate centres as nodata. Both ships in skipped-correction
windows 4 and 5 disappear. Production therefore rejects the affected raster.

**(d) Class/score thresholds cannot separate these upstream-normalized examples.**
At 1024px, add gates **0.75 / 0.90 / 0.95 / 0.99** leave **14 / 7 / 1 / 0**
speckle additions and **2 / 1 / 0 / 0** selected ship centres passing the add
rule. Speckle vessel-region means reach **0.99899**, so `is_vessel` is not an
independent confirmation. Window 4 has centre score **0.773** but fails vessel
classification; its CFAR probe falls from **0.608** (256px) to **0.055** (1024px).

One **tuned experimental combination**, 1024/256, `(dB+35)/15`, add gate 0.9,
retains all four selected CFAR positions with no sampled speckle additions.
It still misses one ship's vessel classification; window 6's keep score is
only **0.534** against 0.5. Selected on these same windows, the normalization
change lacks radiometric justification and is **not a validated default**.
Avoid xView3 on these partial-noise rasters pending independent validation.
`test_set_file: null`; no precision, held-out recall or full-scene improvement
is claimed. The six-model ensemble was not tested.

For command-center validation of that experimental combination on **both
scenes**, the exact command from this worktree is:

```bash
scripts/hk job start xview3-039-diagnostic --mem 9G -- \
  /home/jorobg/Coding/Maris/.venv/bin/python \
  /home/jorobg/Coding/Maris/.hk/scratch/039-xview3-investigate/rerun-a5000-diagnostic.py \
  --output /home/jorobg/Coding/Maris/data/experiments/039-a5000-diagnostic-20261128
```

`I/diagnostic-config.yaml` contains those settings and the explicit
`reject_uncorrected_noise: false` override. The script stages fresh scene roots,
links cached inputs/models and invokes `scripts/a5000.sh <official-scene>
--method hybrid --ensemble r34 --data <isolated-root> --config <staged-config>`
sequentially. It refuses an existing output root. Its staging/dry-run/refusal
behaviour was tested on tiny fixture rasters; **no SSH or A5000 job was started**.
This command deliberately tests an override; unchanged default settings will
reject 0FF7. Compare all original CFAR ships and fresh crops before considering
any deployment of the candidate. The existing CFAR scene outputs remain intact.
