# 024-yolo-trial

**Title.** YOLO trial: pretrained SAR-ship weights on the golden scene, on this PC's GPU, compared with CFAR and AIS
**Size.** M
**Status.** merged cdce965a
**Area.** maris/yolo_trial.py, requirements-yolo.txt, tests/test_yolo_trial.py, .venv-yolo (untracked)
**Secrets.** none

## Goal

Founder's call (28 Nov 11:00): before choosing the detector (Sat 12:00 gate, YOLO only if it clearly beats CFAR), try YOLO on this PC. Find the best publicly downloadable pretrained SAR ship-detection weights, run them on the golden Sentinel-1 scene, and produce numbers and pictures that let the command center compare them with CFAR. Speed matters more than polish: a first result within about 45 minutes.

## Acceptance

- Increment 1 (probe, write findings into this file under Approach): candidate pretrained weights for SAR ship detection, YOLO family preferred (ultralytics-loadable .pt), ranked by domain match to Sentinel-1 IW GRD (10 m pixels, VV/VH): xView3-SAR (Sentinel-1 GRD), SAR-Ship-Dataset (Gaofen-3 + Sentinel-1), SSDD, HRSID, LS-SSDD-v1.0 (Sentinel-1, large scenes). For each: URL, licence, training data, input format expected (dB? 8-bit? which polarisation, which pixel spacing), file size. Download only from GitHub releases, Hugging Face, Zenodo or the dataset authors' pages. Pick one (two at most).
- Separate environment: `.venv-yolo` (gitignored) with CUDA torch + ultralytics, pinned in `requirements-yolo.txt`. Do not add torch to the main .venv or to `make check`. GPU: RTX 3060 Ti 8 GB (CUDA available via nvidia-smi).
- `python -m maris.yolo_trial --scene SCENE_ID --weights PATH` (run with .venv-yolo): reads `$MARIS_DATA/runs/<scene>/sigma0.tif` **in windows only** (never a whole band; peak RSS under 4 GB; the machine OOM-crashed at 01:15 on a whole-band read), converts each tile to the input format the weights were trained on (document the conversion), skips tiles that are all land per `$MARIS_DATA/context/land.gpkg` or the existing sea mask, runs inference on GPU with tile overlap and cross-tile NMS, and writes `runs/<scene>/detections_yolo.geojson` (points in lon/lat, confidence, bbox length in metres, same property names as CFAR's detections.geojson where they exist, `method: "yolo:<weights name>"`) and `detections_yolo.summary.json` (count, confidence histogram, tiles processed, seconds, GPU name, peak RSS).
- `python -m maris.yolo_trial compare --scene SCENE_ID`: compares `detections_yolo.geojson` with CFAR `detections.geojson` (if present) and with the AIS positions at scene time (`ais_lookup` output if present): counts, CFAR∩YOLO within 150 m, YOLO-only, CFAR-only, and recall against AIS ships within the scene footprint and at least 1 km from the coast (overall and for AIS length ≥ 50 m). Writes `yolo_compare.summary.json` and `yolo_compare.png`: a grid of 24 crops (sigma0 in dB, 1 km boxes), labelled YOLO-only / CFAR-only / both / AIS-missed, for the inspector to look at.
- Tests on a tiny synthetic raster with a fake model (no torch needed in the main suite): windowed reading, tile→geo coordinates, cross-tile NMS, compare counts. `make check` green.

## From the build plan

Detector decision rule: YOLO only if it clearly beats CFAR on our test set. Hand labels do not exist yet; AIS-at-scene recall for large ships is the reference available today.

## Decided by the command center

- **11:05 correction:** the golden scene is S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 (Varna–Burgas strip, 23 AIS ships), not …2931 (inland Romania, no sea). Its sigma0.tif is being produced by job grd-a1f4 (~10 min). Develop on …0FF7 meanwhile.

- Golden scene: S1C_IW_GRDH_1SDV_20261128T042050_20261128T042115_010532_0150E8_2931 (28 Nov 06:20 Sofia, Varna–Balchik, inside the AIS log). Its sigma0.tif is being produced now by job grd-gold; if it is not there yet, develop on S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 (sigma0.tif present, no AIS).
- Do not run CFAR or the pipeline steps yourself; do not modify maris/detect.py (another session is making it tiled). Integration as `detect --method yolo` comes later if YOLO wins.
- Disk: 35 GB free; keep weights and the venv under 8 GB total.
- Stop after inference + compare work on one scene; no training in this task.

## Approach
1. Require preprocess mask.tif for inference; fixture proves empty-tile skipping, centre rejection, bounded reads and missing/misaligned mask failure.
2. Restrict YOLO/CFAR comparison and AIS denominator to that mask; fixture proves out-of-AOI exclusions and honest counts/crops.
3. Add --band 2 with configured VH [-32,-8] rendering and --tag for inference/comparison artifacts; fake-model CLI tests prove band selection and no overwrite.
Each fix gets a failing regression before implementation and `make check` after; no GPU or whole-scene work in-session.
No task-specific review/inspect file exists; newest applicable finding is tasks/006-cfar.inspect.md (28 Nov 11:40), supplied in the fixer prompt.
Ranked by domain match (availability is a separate constraint; unspecified input details remain unknown):
| Rank / domain | Candidate, URL, licence | Training input / spacing | Weight bytes / decision |
|---|---|---|---|
| 1 xView3 | [Selim second-place ResNet34](https://github.com/selimsef/xview3_solution/releases/download/weights/val_only_TimmUnet_resnet34_77_xview), Apache-2.0 repository | Sentinel-1 GRD VV+VH dB, 10 m; [author normalization](https://github.com/selimsef/xview3_solution/blob/main/training/val_dataset.py): (dB+40)/15; custom TimmUnet, not Ultralytics | 96,924,161 (GitHub release API); reject custom architecture for this short YOLO trial |
| 2 LS-SSDD | [SARfish](https://github.com/MJCruickshank/SARfish), MIT repository; [dataset](https://github.com/TianwenZhang0825/LS-SSDD-v1.0-OPEN), Apache-2.0 | Sentinel-1 large-scene grayscale chips; VH 8-bit EPSG:4326, 800px shards; 10 m source; radiometric stretch not verified | No allowed-host checkpoint verified (Drive link); not downloaded |
| 3 SAR-Ship | [MeWan YOLOv8n](https://huggingface.co/MeWan2808/yolov8n-sar-vessel-detection), MIT model card | SAR-Ship (Roboflow), 640px grayscale; source polarization/spacing/stretch unspecified; [original dataset](https://github.com/CAESAR-Radi/SAR-Ship-Dataset) mixes GF-3 + S1, but linkage is unverified | **6,255,658; selected for exploratory trial**, not proven S1-domain best |
| 4 SSDD | [Official SSDD](https://github.com/TianwenZhang0825/Official-SSDD), Apache-2.0 repository; no downloadable pretrained YOLO verified | Mixed SAR sensors, grayscale 8-bit image chips; 1–15 m and mixed polarization; exact training stretch unknown | No verified checkpoint size; reject training-only/optical pretrained repositories |
| 5 HRSID | [PUSHPENDAR Faster R-CNN](https://huggingface.co/PUSHPENDAR/hrsid-ship-detection), Apache-2.0 model card; [dataset](https://github.com/chaozhong2010/HRSID), GPL-3.0 repository | HRSID SAR chips, image input resized to 1400px, sub-10m domain; polarization/stretch unspecified | 330,025,697 (HF API); reject Detectron2 dependency and domain mismatch |
Selected immutable HF revision `733fda1bfc66649db96c82e1e056573ffedfec11`, file `unquantized/best.pt`, SHA256 `8c3b45950ec1c1d954c4a7a901744d8024b59be75684b92064da0a5a9c979297`; cached as `/home/jorobg/Coding/Maris/data/models/yolo_trial/mewan-yolov8n-sar-best.pt`. Fixed VV `10*log10(sigma0)` clipped [-25,0] → rounded uint8 repeated grayscale; explicitly not verified as training stretch.

## Receipts

- Fixer increment 3: VV/VH tagged CLI, tag validation and VH rendering regressions **failed before fix** (8 failures, `fix-3-red.log`); `make check` **exit 0**, 784 passed (40.74 s), scratch `fix-3-check.log`.
- Fixer handoff: `bash -n /home/jorobg/Coding/Maris/.hk/scratch/024-yolo-trial/run-sea-trials.sh`, inference/compare `--help`, and `git diff --check` — **exit 0**. No GPU, whole-scene inference, installation or data overwrite performed by fixer. All fixer logs are under `/home/jorobg/Coding/Maris/.hk/scratch/024-yolo-trial/`.

- Fixer increment 2: comparison and missing-mask regressions **failed before fix** (`fix-2-red.log`); `make check` **exit 0**, 776 passed (42.18 s), scratch `fix-2-check.log`.

- Fixer increment 1: missing-preprocess-mask regression **failed before fix** (`fix-1-red.log`); `make check` **exit 0**, 775 passed (47.48 s), scratch `fix-1-check.log`.

- Increment 1: `make check` — **exit 0**, 543 passed (21.22 s). Conversion expectations are hand-calculated in `tests/fixtures/yolo_trial/`.
- Checkpoint download: 6,255,658 bytes; SHA256 matched HF LFS metadata. PyPI confirms CPython 3.14 Linux wheels for torch 2.9.1 / torchvision 0.24.1 and CUDA 12.8 dependencies.
- Increment 2: `make check` — **exit 0**, 546 passed (18.89 s); log `/home/jorobg/Coding/Maris/.hk/scratch/024-yolo-trial/increment-2-check.log`. Fixture proves 4 windows, 1 land-only skip, 4 boxes → 2 after NMS, exact lon/lat, no overwrite.
- Increment 3: `make check` — **exit 0**, 549 passed (21.79 s); log `/home/jorobg/Coding/Maris/.hk/scratch/024-yolo-trial/increment-3-check.log`. Eight trial tests cover both CLI modes with a fake model, bounded reads, metric box lengths, maximum one-to-one matching, coast/footprint eligibility, large-ship recall, missing inputs, foreign-scene rejection, PNG metadata and 24 slots. Expected comparison: YOLO=2, CFAR=2, shared=1; eligible AIS=2; YOLO proxy recall=1/2 overall and 1/1 large; CFAR=0.
- `bash -n /home/jorobg/Coding/Maris/.hk/scratch/024-yolo-trial/run-golden.sh` — exit 0; both CLI `--help` commands — exit 0; `git diff --check` — exit 0.
- `.venv-yolo` exists (25 MB), with ultralytics 8.4.220 installed without dependencies. CUDA torch and remaining dependencies are **not installed**; the large installation is included in the job script. Main `.venv` and `make check` dependencies unchanged.
- `nvidia-smi` — exit 9: cannot communicate with NVIDIA driver. No real model inference, whole-scene run, GPU/RSS benchmark, real detector counts, or real comparison image was produced. Peak RSS is measured and guarded at 3800 MiB in code; the real-scene <4 GB requirement remains unverified.

## Deviations

- **Fixed (fixer request, VH option):** `--band 2` reads VH in windows and uses configured `vh_db_range: [-32,-8]`; VV remains [-25,0]. Fake-model tests verify different detections and hand-calculated gray levels. Comparison inherits the inference summary's band/range unless `--band` is explicit.
- **Fixed (fixer request, existing outputs):** safe `--tag` selects `detections_yolo.<tag>.geojson`, its summary, and `yolo_compare.<tag>.png`/summary. Existing tagged or untagged files are refused/preserved, including exclusive publication against races; tests cover both bands beside sentinel original artifacts. Unsafe/empty tags are rejected.
- Fixer mechanical edits outside area: `config.yaml` adds the VH rendering range and updates provenance; `tests/fixtures/yolo_trial/README.md` records hand expectations. Task file updated as required. No changes to `requirements-yolo.txt`, `.venv-yolo`, main environment or `maris/detect.py`.
- **Not-fixed-with-reason (other findings in 006 inspection):** CFAR precision, black `detect.png`, downstream match categories and unverified Varna coverage belong to the separate 006 owner; modifying CFAR/pipeline is explicitly outside this task. This fix makes the YOLO comparison use the correct shared sea footprint.
- **Not-fixed-with-reason (real GPU evidence/training provenance):** real inference/RSS/accuracy remains a command-center job because this sandbox has no GPU. Checkpoint training stretch/polarization is undocumented; both VV/VH renders remain exploratory, with no claimed measured improvement or detector decision.

- **Fixed (inspection 28 Nov 11:40, comparison):** YOLO and CFAR points, AIS eligibility, matching and crop categories now share preprocess `mask.tif`; bounded 1-pixel mask reads reject legacy outside-mask/raster points. Summary reports exclusions separately from unavailable inputs.

- **Fixed (inspection 28 Nov 11:40, inference):** require preprocess `mask.tif`; removed land-only fallback that could admit pixels outside AOI. Empty-mask windows skip sigma0/model reads, and excluded detection centres are rejected even when the fake model emits them. Mask scene/grid/values are validated.

- Mechanical edits outside the area: `.gitignore` excludes `.venv-yolo/`; `config.yaml` holds all trial thresholds/rendering settings; tiny JSON/README fixture added under `tests/fixtures/yolo_trial/` (12 KB on disk). `maris/detect.py` was not modified.
- CUDA installation and whole-scene inference deferred under AGENTS §14 (long downloads/runs must be command-center jobs), with the additional driver failure recorded above. Scratch job installs binary wheels from PyPI, checks dependencies, verifies checkpoint SHA256, exercises one synthetic tile on CUDA, checks the 8 GiB environment/weights budget, then runs inference and comparison once.
- The chosen public YOLO card leaves training polarization, pixel spacing and radiometric stretch unspecified. Its Roboflow SAR-Ship lineage cannot be verified against the original SAR-Ship-Dataset. Fixed VV dB rendering is explicitly exploratory in config, module docs and summaries; no claim of reproducing training inputs or winning the detector gate.
- Compare accepts current CFAR `detect.geojson` as a fallback to requested `detections.geojson`; missing CFAR/AIS/coast data produces null/unavailable metrics, never false zero recall. Fewer than 24 examples leave labelled empty slots, not duplicated evidence.
- The task's 11:05 command-center correction was observed during implementation: the real job targets **S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4**, not the inland …2931 scene.

## Questions

- None blocking the fixer. Recommendation: command center runs the prepared job on the GPU host and inspects both new summaries/crop grids before deciding between YOLO and CFAR. Training input provenance remains undocumented, so retain the exploratory qualifier.

## Next

All three fixer increments are green; no further implementation increments. Run the prepared GPU job from this worktree (it installs/checks the isolated environment as needed, verifies weights, performs one CUDA smoke, and refuses any existing tagged outputs):

```bash
scripts/hk job start yolo-sea-trial -- bash /home/jorobg/Coding/Maris/.hk/scratch/024-yolo-trial/run-sea-trials.sh
```

The script sets `MARIS_DATA=/home/jorobg/Coding/Maris/data`, checks `sigma0.tif` and preprocess `mask.tif`, and runs these exact inference/comparison commands after setup:

```bash
scene=S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4
weights=/home/jorobg/Coding/Maris/data/models/yolo_trial/mewan-yolov8n-sar-best.pt
.venv-yolo/bin/python -m maris.yolo_trial --scene "$scene" --weights "$weights" --band 1 --tag sea-vv
.venv-yolo/bin/python -m maris.yolo_trial compare --scene "$scene" --tag sea-vv
.venv-yolo/bin/python -m maris.yolo_trial --scene "$scene" --weights "$weights" --band 2 --tag sea-vh
.venv-yolo/bin/python -m maris.yolo_trial compare --scene "$scene" --tag sea-vh
```

New artifacts are `detections_yolo.sea-vv.geojson`, `detections_yolo.sea-vv.summary.json`, `yolo_compare.sea-vv.png`, `yolo_compare.sea-vv.summary.json` and the corresponding `sea-vh` files under the A1F4 run. Existing untagged outputs remain historical evidence and are not changed. Inspect count/exclusion/availability flags and measured GPU/RSS; earlier whole-scene counts were invalid outside-AOI comparisons. The GPU commands are prepared and syntax-checked, not executed here.
