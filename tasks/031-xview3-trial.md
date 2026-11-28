# 031-xview3-trial

**Title.** xView3 winning model on our Sentinel-1 scenes, compared with CFAR
**Size.** M
**Status.** merged 358a93e7
**Area.** maris/xview3_trial.py, requirements-xview3.txt, tests/test_xview3_trial.py, third_party/ (vendored inference code, untracked if large)
**Secrets.** none

## Goal

Founder's call (28 Nov 12:35): try the xView3 dark-vessel models before YOLO fine-tuning. xView3 (DIU + Global Fishing Watch, 2021–22) trained on ~1,000 Sentinel-1 IW GRD scenes (VV+VH) for exactly our task. Several top solutions published code and weights. If one runs on our scenes on this PC's RTX 3060 Ti (8 GB), it may beat CFAR on small ships and give length estimates and a vessel/non-vessel score.

## Acceptance

- Increment 1 (probe; write findings here): list the top xView3 solutions with public weights reachable without an account (GitHub releases, Zenodo, Hugging Face): at least selimsef/xview3_solution (2nd place; release `weights`, e.g. val_only_TimmUnet_resnet34_77_xview, Apache-2.0) and the 1st place (BloodAxe) solution if its weights are public. For each: licence, weight size, input channels (VV, VH, plus any ancillary bathymetry/wind/land layers the model expects and whether zeros are acceptable), normalisation (e.g. (dB+40)/15), pixel spacing (xView3 used 10 m GRD), tile size, outputs (centre, is_vessel, is_fishing, length), and GPU memory needed. Pick one that runs on 8 GB with only VV+VH (ancillary layers zero or synthesised, documented).
- Increment 2: `python -m maris.xview3_trial --scene SCENE_ID` (own venv `.venv-xview3` or reuse `.venv-yolo`'s torch, gitignored) reads `runs/<scene>/sigma0.tif` in windows only (peak RSS under 4 GB; whole-band reads crashed this machine), applies the model's normalisation, runs tiled GPU inference with overlap, keeps only detections on sea per `runs/<scene>/mask.tif`, and writes `detections_xview3.geojson` (lon/lat points, score, is_vessel, length_m, method `xview3:<model>`) and `detections_xview3.summary.json` (count, seconds, GPU, peak RSS).
- `python -m maris.xview3_trial compare --scene SCENE_ID`: same comparison as maris.yolo_trial compare (reuse its functions; do not copy them): vs CFAR `detect.geojson` within 150 m, vs AIS ≥1 km offshore, plus a 24-crop grid `xview3_compare.png`. Outputs never overwrite (use a --tag).
- Tests with a fake model (no torch in the main suite): windowing, normalisation, tile→geo, sea filter. `make check` green.
- Your sandbox has no GPU: give the exact `scripts/hk job start xview3 --mem 10G -- ...` command for S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 (Burgas Bay, CFAR = 5 ships, 4 AIS) and S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7.

## Decided by the command center

- Vendor only the minimal inference code needed (with its licence file); no training.
- Disk: keep venv + weights under 8 GB (105 GB free).

## Approach

1. Probe upstream public code/releases for the second- and first-place solutions; record inputs, licence, weights and memory uncertainty, select a VV/VH model, and test the fixed normalisation on a tiny hand-calculated fixture. Run `make check`.
2. Vendor the selected minimal inference architecture with licence; add isolated pinned dependencies, configuration, bounded overlapping raster inference, sea filtering, geolocation, provenance and exclusive output publication. Test using a fake model and tiny rasters. Run `make check`.
3. Reuse YOLO comparison functions with correct xView3 labels, add comparison/CLI fixture coverage and document exact setup/job commands for both scenes. Run `make check` and stop when green.

## Probe findings (increment 1)

Probed 2026-11-28 using unauthenticated GitHub API release listings and asset HEAD requests (HTTP 200 for each selected example). No account/credential or paid service. API receipts are in scratch `probe/*-releases.json` and `*-tree.json`.

| Solution | Public weights and licence | Inputs / normalisation | Spacing / tiles / outputs / memory |
| --- | --- | --- | --- |
| [selimsef, second place](https://github.com/selimsef/xview3_solution/tree/558c15a979f889851b86a797518268944866e820) | Apache-2.0. [Release weights](https://github.com/selimsef/xview3_solution/releases/tag/weights): selected `val_only_TimmUnet_resnet34_77_xview` **96,924,161 bytes**; NFNet 177,598,715; V2M 224,225,497; B7 265,727,753; V2L 483,907,757 each (two checkpoints). | Exactly **VV,VH**, no ancillary inputs. `conf_inf/r34.json` confirms two channels. `training/val_dataset.py` uses **(dB+40)/15**, invalid sentinel pixels become **0 after normalisation**, no clipping. Maris linear sigma0 therefore needs 10log10 first. No zero ancillary assumption needed. | xView3 10m GRD. Upstream `inference/run_inference.py`: 3584px tiles, 704px overlap, batch 1, FP16. Full-resolution centre regression (0..255), vessel/fishing logits, length in metres. Upstream uses threshold/dilation/components and region length maximum. No published single-ResNet34 VRAM measurement; select **512px, 128px overlap**, batch 1 FP16 as a conservative 8GB candidate; host measurement still required. |
| [BloodAxe, first place](https://github.com/BloodAxe/xView3-The-First-Place-Solution/tree/9a9600e7dfbaa24ff5a72c81061fbbbfed865847) | MIT. [Release 1.0](https://github.com/BloodAxe/xView3-The-First-Place-Solution/releases/tag/1.0): four B4 checkpoints **79,101,113 bytes each**, four V2S **122,772,185 each**, four B5 **121,712,865–121,713,185 each**, traced ensemble **1,304,877,218**. | Winning configs use **VH,VV** (opposite order), two channels; no bathymetry/wind/land input required. Default normalisation is **sigmoid((dB+20)*0.18)** (`configs/normalization/default.yaml`, `xview3/dataset/normalization.py`); alternative fixed config is dB/50, must use the checkpoint config. Do not invent zero ancillary channels for other experimental configs. | 10m GRD; final inference config 2048px tiles, step1536 (512 overlap), FP16 batch1; stride2 objectness, offsets, vessel/fishing, log1p length decoded via exp(relu)-1 to pixels, converted at 10m. README says ensemble tracing was tested on **24GB**, not evidence of an 8GB run. Individual model memory unpublished. Not selected: more dependencies/ensemble complexity. |

Selection: single selimsef ResNet34, upstream SHA `558c15a979f889851b86a797518268944866e820`. This trial changes tiling/postprocessing and omits ensemble/TTA; its scores are exploratory and not the winning submission's measured accuracy. The sea mask gates centres; valid land context remains visible to the model. Pixel spacing is resampled per bounded tile to the model's 10m grid because our EPSG:4326 grid has different east-west/north-south spacing.

## Receipts

- Increment 1: `make check` — **exit 0**, 1002 passed (71.34s).
- Increment 2: `make check` — **exit 0**, 1010 passed (64.47s); full log: scratch `increment-2-check.log`.
- Increment 3 targeted: `.venv/bin/python -B -m pytest -q -x tests/test_xview3_trial.py tests/test_yolo_trial.py` — **exit 0**, 39 passed (3.11s); scratch `targeted-check.log`.
- Handoff: `bash -n` on scratch `run-xview3.sh`, and isolated inference/comparison `--help` — **exit 0**. Exact module invocation paths/flags exercised on fake-model raster/AIS fixtures; no torch imported by the main suite.
- Increment 3: `make check` — **exit 0**, 1019 passed (75.14s); full log: scratch `increment-3-check.log`. Final increment green; implementation stopped as instructed.

## Deviations

- Mechanical edits outside the named files: `maris/yolo_trial.py` parameterises detector names/labels and accepts validated comparison settings (YOLO defaults preserved); `config.yaml` adds the xView3 settings; `.gitignore` excludes `.venv-xview3/`; tiny fixtures live under `tests/fixtures/xview3_trial/` as required by the working instructions.
- Reuse existing `/home/jorobg/Coding/Maris-wt/024-yolo-trial/.venv-yolo` runtime through a local `.pth` overlay instead of duplicating CUDA wheels. New overlay **26,206,858 bytes** + weights **96,924,161 bytes**, total **123,131,019 bytes** (existing shared YOLO runtime not duplicated or modified).
- Published checkpoint has eight `object_mask`/`conf_mask` head parameters absent from upstream's forward. Drop exactly those eight unused keys, then strict-load all others. `timm==1.0.22` replaces upstream 0.4.12 for current Python/torch compatibility; actual archive strict-load/forward smoke passed.
- A 10m local UTM lazy warp aligns the geographic Maris input to training spacing. Per-tile decoding + 30m centre dedup replaces upstream whole-scene output arrays; single-model trial omits ensemble/TTA and does not claim winning-system accuracy.

## Implementation evidence (increment 2)

- Cached checkpoint from the public release in **4.98s** at `$MARIS_DATA/models/xview3_trial/val_only_TimmUnet_resnet34_77_xview`; **96,924,161 bytes**, SHA-256 `e8996b174d0e8f352a6e4a9f7bf84f3cf5dbcb418498b4cead403aa687b8fda8`. Real inference checks this digest before loading. No weights in git.
- Actual archive CPU smoke: restricted loading with narrowly allowed old NumPy scalar metadata; all used state-dict keys match; forward on `1x2x32x32` returns four `1x1x32x32` maps; peak RSS **981.71 MiB**. This is a tiny compatibility check, not a whole-scene run or GPU measurement.
- Target scene inputs both have VV,VH sigma0 + preprocess sea mask. Burgas has `detect.geojson` + `ais_at_scene.parquet`; 24 Nov scene currently has neither comparator, so comparison must report unavailable rather than zero. Actual scene inference is left for command-center jobs.
- Target GPU memory and whole-scene RSS remain unmeasured in this GPU-free sandbox. Defaults: 512px tile, batch1 FP16, allocator cap7500MiB, RSS publication gate3800MiB. No model accuracy claim without held-out labels.

## Questions

None.

## Next

Run the prepared command-center job **from this worktree** (not launched in the implementation session):

```bash
scripts/hk job start xview3 --mem 10G -- bash /home/jorobg/Coding/Maris/.hk/scratch/031-xview3-trial/run-xview3.sh
```

The script sets `MARIS_DATA=/home/jorobg/Coding/Maris/data`, uses this worktree's `.venv-xview3/bin/python`, and runs these exact module commands sequentially:

```bash
.venv-xview3/bin/python -m maris.xview3_trial --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --tag r34-10m-v1
.venv-xview3/bin/python -m maris.xview3_trial compare --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --tag r34-10m-v1
.venv-xview3/bin/python -m maris.xview3_trial --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 --tag r34-10m-v1
.venv-xview3/bin/python -m maris.xview3_trial compare --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 --tag r34-10m-v1
```

Both steps refuse existing outputs, including tagged paths. Choose a fresh tag in the script for any later trial. Inspect `detections_xview3.r34-10m-v1.summary.json` (counts, runtime, GPU, GPU reserved peak, RSS) and `xview3_compare.r34-10m-v1.png` / `.summary.json`. The grid has 24 slots, with honest empty slots when fewer examples exist. Burgas task baseline is CFAR5 / AIS4; the job computes current comparator counts rather than hardcoding these. Nov24 missing CFAR/AIS is reported as unavailable. Confirm GPU/RSS on the host before making a performance claim; no held-out human-labelled accuracy has been measured.

### Recreating the isolated overlay (already prepared here)

No new CUDA wheels or services are required. Existing runtime path is `/home/jorobg/Coding/Maris-wt/024-yolo-trial/.venv-yolo` (Python3.14, torch2.9.1+cu128). It must remain present. From this worktree:

```bash
python -m venv .venv-xview3
.venv-xview3/bin/python - <<'SETUP'
import site
from pathlib import Path
(Path(site.getsitepackages()[0]) / 'yolo-runtime.pth').write_text(
    '/home/jorobg/Coding/Maris-wt/024-yolo-trial/.venv-yolo/lib/python3.14/site-packages\n')
SETUP
.venv-xview3/bin/python -m pip install --no-cache-dir --no-deps -r requirements-xview3.txt
```

The weights are already cached at `$MARIS_DATA/models/xview3_trial/val_only_TimmUnet_resnet34_77_xview`; the SHA-256 above and `config.yaml` identify the exact artifact. Inference performs no downloads. Source release URL: https://github.com/selimsef/xview3_solution/releases/download/weights/val_only_TimmUnet_resnet34_77_xview
