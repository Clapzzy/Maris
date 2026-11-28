# Architecture

Maris separates processing from the offline replay. `maris.run` invokes the scene
CLIs in order; Streamlit reads prepared files. AOI, thresholds and risk points
live in [`config.yaml`](../config.yaml).

```mermaid
flowchart TD
    S1["Copernicus Sentinel-1 IW GRD"] --> G["maris.grd"]
    G --> S["sigma0.tif · linear VV/VH"]
    S --> P["maris.preprocess"]
    L["context/land.gpkg"] --> P
    P --> PM["prep.tif + mask.tif + tiles/"]
    S --> D["maris.detect · CFAR / xView3 / hybrid"]
    PM --> D
    D --> DF["detect.geojson + chips/"]
    LOG["maris.ais_logger"] --> DB["ais/ais.sqlite"]
    DB --> A["maris.ais_lookup"]
    CAT["scenes.json · official product + footprint"] --> G
    CAT --> A
    A --> AF["ais_at_scene.parquet"]
    DF --> M["maris.match"]
    AF --> M
    PM --> M
    C["maris.context → context/*.geojson"] --> M
    M --> MF["match.geojson"]
    MF --> R["maris.risk"]
    C --> R
    L --> R
    GF["maris.gfw → gfw/gaps_*.geojson · optional"] --> R
    R --> RF["risk.geojson"]
    RF --> AL["maris.alerts → alerts/"]
    S --> AL
    PM --> AP["maris.app_data --prepare"]
    L --> AP
    DF --> AP
    AF --> AP
    MF --> AP
    RF --> AP
    AL --> AP
    AP --> UI["app.py · cached replay only"]
```

## Files and commands

Set `MARIS_DATA` to the shared data directory and `SCENE_ID` to the official
product name without `.SAFE`. Paths below are relative to
`$MARIS_DATA/runs/$SCENE_ID/` unless prefixed by `$MARIS_DATA`.
`START`/`END` are UTC dates (end exclusive); bbox variables are WGS84 degrees.
These are processing commands, to run before opening the demo.

| Step | Inputs | Outputs | Command |
| --- | --- | --- | --- |
| Catalogue | CDSE catalogue, config, AIS archive time bounds | `$MARIS_DATA/scenes.json`, `scenes.summary.json` | `python -m maris.scenes --start "$START" --end "$END"` |
| AIS archive (long-running job) | aisstream.io received messages | `$MARIS_DATA/ais/ais.sqlite` | `python -m maris.ais_logger` |
| Land (one-time job) | Cached/downloaded OSM polygons, AOI | `$MARIS_DATA/context/land.gpkg`, `landmask.summary.json` | `python -m maris.landmask --download` |
| Context | `data_sources/` or `$MARIS_DATA/context/incoming/` | `$MARIS_DATA/context/{cables,pipelines,eez,ports,zones,ignore}.geojson`, `context.summary.json`, `context.png` | `python -m maris.context --build` |
| GRD calibration | `scenes.json`, cached/downloaded measurement and annotation components | `sigma0.tif`, `grd.summary.json`, `grd.png` | `python -m maris.grd --scene "$SCENE_ID"` |
| Alternative radar fetch | CDSE Sentinel Hub, configured hotspot | `sigma0.tif`, `fetch.summary.json`, `fetch.png` | `python -m maris.fetch_s1 --scene "$SCENE_ID" --hotspot bg_ro_coast` |
| Preprocessing | `sigma0.tif`, `$MARIS_DATA/context/land.gpkg` | `prep.tif`, `mask.tif`, `tiles/`, `tiles.csv`, `preprocess.summary.json`, `preprocess.png` | `python -m maris.preprocess --scene "$SCENE_ID"` |
| Detection | `sigma0.tif`, `prep.tif`, `mask.tif`; local weights for neural methods | `detect.geojson`, `chips/`, `detect.summary.json`, `detect.png` | `python -m maris.detect --scene "$SCENE_ID" --method cfar` |
| AIS at acquisition | `$MARIS_DATA/ais/ais.sqlite`, `scenes.json` (or explicit time/bbox) | `ais_at_scene.parquet`, `ais_lookup.summary.json` | `python -m maris.ais_lookup --scene "$SCENE_ID"` |
| Matching | `detect.geojson`, `ais_at_scene.parquet`, `mask.tif`, context ports/ignore | `match.geojson`, `match.summary.json`, `match.png` | `python -m maris.match --scene "$SCENE_ID"` |
| Optional AIS gaps | GFW API, bbox and date range | `$MARIS_DATA/gfw/gaps_<start>_<end>.geojson` and summary | `python -m maris.gfw gaps --bbox "$WEST" "$SOUTH" "$EAST" "$NORTH" --start "$START" --end "$END"` |
| Risk | `match.geojson`, context cables/pipelines/zones; optional land and GFW gaps | `risk.geojson`, `risk.summary.json`, `risk.png` | `python -m maris.risk --scene "$SCENE_ID"` |
| Draft alerts | `risk.geojson`, `sigma0.tif` when candidates qualify | `alerts/{alerts.json,alerts.summary.json,alert_<n>.md,chip_<n>.png}`, root `alerts.summary.json` | `python -m maris.alerts --scene "$SCENE_ID" --min-level MEDIUM` |
| Display preparation | `prep.tif`, `mask.tif`, cached evidence/chips, land | `app.png`, `app.summary.json`, `demo-radar-focus.*`, optional `demo-land.geojson`, `demo.summary.json`, `demo-chip-<hash>.*` | `python -m maris.app_data --prepare --scene "$SCENE_ID"` |
| Offline replay | Prepared display files, summaries, GeoJSON/Parquet and alert drafts | Local interactive view | `streamlit run app.py -- --demo --scene "$SCENE_ID"` |
| Batch orchestration | Above prerequisites, `config.yaml` | Scene outputs, `run.summary.json`, `run.<step>.{stdout,stderr}.log` | `python -m maris.run --scene "$SCENE_ID"` |

`sigma0.tif` contains calibrated float power, not display intensities. `prep.tif`
contains fixed-range uint8 VV, VH and VV−VH display channels. `mask.tif=1` means
valid observable sea inside the AOI and outside buffered land; zero is excluded.
CFAR works on linear power. xView3/hybrid use local weights in the isolated GPU
environment (`--method xview3|hybrid`, `--ensemble r34|full`).

## Evidence and replay

Scene artifacts retain official product identity and acquisition time. Small
summaries record inputs, settings, counts and runtime; quicklooks aid inspection.
Shared context and cross-scene AIS/GFW data retain their own source/time metadata.
Manual labels stay separate; only held-out evaluation can support pitch metrics.

The batch order starts at GRD; it does not create the AIS archive, land or context.
Sentinel Hub fetch is an alternative producer of `sigma0.tif`, not an extra batch
step. Do not mix both producers in one run. The runner resumes from scene-checked
summary markers, applies a hard memory cap and stops at the first failure.
`--force STEP` preserves that step and downstream outputs as `.prev.*` backups.
Its GRD invocation uses `--delete-raw`, deleting downloaded components only after
successful publication; the standalone command above retains them.

Preparation happens once before replay, including raster reads and local display
cache creation. The app never fetches or runs detection; displayed counts come
from stage summaries. Missing evidence remains visibly unavailable; a missing
draft may show a labelled risk fallback. Alerts are drafts, never sent.
See [demo cache requirements and commands](demo.md) and
[source provenance and limits](data-sources.md).
