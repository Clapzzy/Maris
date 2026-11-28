# Maris

Maris helps maritime analysts decide which vessel candidates near Black Sea cables and pipelines need attention first. It detects candidates in Copernicus Sentinel-1 radar, compares received AIS broadcasts, ranks infrastructure risk with explainable rules, and drafts alerts for human review. Built for Challenge #3 at the 12th CASSINI Hackathon, 27–29 November 2026.

## How it works

1. **Radar and calibration:** select a Sentinel-1 IW GRD product; calibrate VV/VH measurements to linear sigma0 at 10 m sampling.
2. **Sea mask:** exclude land, a coastal buffer, nodata and pixels outside the analysis area; prepare radar channels and tiles.
3. **Detection:** use CFAR, pretrained xView3, or their hybrid; retain candidate positions, radar chips and detector provenance.
4. **AIS matching:** estimate received AIS positions at acquisition time, then classify radar/AIS matches, dark candidates and possible position discrepancies.
5. **Risk and alerts:** score proximity to cables/pipelines and other configured evidence; write reasons and alert drafts. Nothing is sent automatically.
6. **App:** replay the prepared scene, detections, AIS comparison, risk and review card from local files.

See [architecture and file contracts](docs/architecture.md) and [data sources and attribution](docs/data-sources.md).

## Run the offline demo

Use the installed demo environment and cached data. These are the exact demo-laptop commands from [docs/demo.md](docs/demo.md), including its checkout path:

```bash
cd /home/jorobg/Coding/Maris-wt/028-demo-mode
source /home/jorobg/Coding/Maris/.venv/bin/activate
export MARIS_DATA=/home/jorobg/Coding/Maris/data
```

List cached products:

```bash
python -c 'import os; from maris.app_data import discover_scenes; print("\n".join(s["scene_id"] for s in discover_scenes(os.environ["MARIS_DATA"])))'
```

Export `SCENE_ID` as the approved cached product's full official name, without `.SAFE`, then prepare once and launch:

```bash
python -m maris.app_data --prepare --scene "${SCENE_ID:?Set SCENE_ID to the approved cached product name}"
streamlit run app.py -- --demo --scene "$SCENE_ID"
```

Open Streamlit's local address; four **Next** clicks cover five stages. Preparation reads local rasters; the app reads prepared artifacts only. Keep the run, `scenes.json`, `context/`, `config.yaml`, `.streamlit/` and installed environment locally; copy caches with `cp -a`. Disconnect and rehearse using [the full demo guide](docs/demo.md).

## Process a scene before the demo

From the checkout containing the pipeline, with the environment and `MARIS_DATA` set:

```bash
python -m maris.run --scene "${SCENE_ID:?Set SCENE_ID to the official product name}" --dry-run
python -m maris.run --scene "$SCENE_ID"
```

The runner executes GRD → preprocessing → detection → AIS lookup → matching → risk → alerts → app preparation, resuming from scene-checked summaries. Outputs and logs go under `$MARIS_DATA/runs/$SCENE_ID/`; settings live in `config.yaml`. Default detection is CFAR; `--method xview3|hybrid` needs a separate GPU environment and local weights. Supply the catalogue, land/context layers, AIS archive and CDSE credentials for uncached GRD. The runner's `--delete-raw` removes downloaded GRD components after publication. Run long processing as a command-center job before the pitch.

## Repository map

| Module or file | Purpose |
| --- | --- |
| `maris/__init__.py` | Package identity. |
| `maris/scenes.py` | Catalogue Sentinel-1 products and AIS time overlap. |
| `maris/scene_id.py` | Validate official product identity and legacy run migration. |
| `maris/fetch_s1.py` | Alternative cached Sentinel Hub sigma0 fetch. |
| `maris/grd.py` | Download GRD components and calibrate sigma0. |
| `maris/landmask.py` | Prepare the cached OSM land mask. |
| `maris/preprocess.py` | Prepare channels, sea mask and tiles. |
| `maris/cfar.py` | CFAR statistics and candidate blobs. |
| `maris/detect.py` | Publish CFAR, xView3 or hybrid detections. |
| `maris/ais_logger.py` | Archive received AIS to SQLite. |
| `maris/ais_lookup.py` | Estimate AIS positions at scene time. |
| `maris/match.py` | Match and classify radar/AIS evidence. |
| `maris/context.py` | Normalise infrastructure and reference layers. |
| `maris/gfw.py` | Cache GFW SAR density and AIS-gap context. |
| `maris/risk.py` | Score candidates and record reasons. |
| `maris/alerts.py` | Draft alert text and radar chips. |
| `maris/app_data.py` | Prepare and read offline display artifacts. |
| `app.py` | Streamlit replay and guided demo. |
| `maris/labelkit.py` | Export crops and collect separate manual labels. |
| `maris/accuracy.py` | Evaluate detections against held-out labels. |
| `maris/yolo_trial.py` | Isolated exploratory YOLO inference/comparison. |
| `maris/yolo_train.py` | Isolated public-data YOLO fine-tuning. |
| `maris/xview3_trial.py` | xView3 model adapter, tiling and trial tools. |
| `maris/run.py` | Orchestrate the batch processing chain. |
| `config.yaml` | AOI, thresholds, risk points and demo captions. |
| `tests/fixtures/` | Tiny fixtures with independent expected results. |

## Limits

The bundled Balchik–Poti cable is illustrative. Bundled pipelines use approximate OpenStreetMap linework with unspecified positional accuracy. Test labels come from a single annotator. AIS coverage has gaps: “dark” means no matching broadcast here, and a position discrepancy does not establish spoofing. Coastal masking hides some ships; detection has false positives and misses. GRD is not terrain-corrected; summaries flag skipped noise corrections. Risk scores prioritise review. Pitch precision/recall must come from code-generated held-out evaluation naming its label file; none is claimed here.

## Working in this repo

Large data and weights live in `$MARIS_DATA` (git-ignored). Keep credentials out of Git. Run `make check` for compilation and fixture tests. [Command-center workflow](docs/hq.md); [CDSE lab guide](docs/lab.md).
