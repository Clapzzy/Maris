# Data sources and attribution

This inventory describes the implementation in this checkout, reviewed on
28 November 2026. Evidence comes from source, bundled feature metadata and prior
task receipts; no new network verification was performed. **Not checked** marks
missing or unresolved provenance, licence scope or required attribution wording.
Recorded terms below do not imply that every dataset is present in a demo run.

## Offline satellite basemap (task 052)

Selected **EOX Sentinel-2 cloudless 2016**, layer `s2cloudless_3857`, matrix
set `g` (EPSG:3857), JPEG, zooms 5–11. Exact HTTPS tile URL:
`https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg`.
The upstream WMTS path is zoom/row/column; our cache is XYZ `z/x/y.jpg`.
The [provider capabilities](https://tiles.maps.eox.at/wmts/1.0.0/WMTSCapabilities.xml)
declare this layer **Creative Commons Attribution 4.0 International License**
([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).

The [provider FAQ](https://cloudless.eox.at/documentation/faq#licensing--permitted-use)
permits commercial embedded basemaps from the 2016 vintage. It requires credit,
fair use and no standalone raw-tile dataset redistribution. The endpoint section
recommends caching on-device and spacing requests. Use this cache within Maris,
not as a separate data product. 2018+ mosaics require paid commercial permission;
the script only supports 2016. No paid source or credential is needed.

Exact visible credit, following the
[provider licence page](https://cloudless.eox.at/documentation/license#attribution-requirement)
and the selected layer's capabilities (year 2016):

> EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016)

Link EOxCloudless to <https://cloudless.eox.at>, EOX IT Services GmbH to
<https://eox.at>, retain [EOX::Maps](https://maps.eox.at/) and the CC BY 4.0 link.
Keep credit visible in the map and exported pitch media. The 2016 mosaic is a
historical background, not the acquisition date of radar detections. These
basemap terms and WMTS metadata were checked online on 28 November 2026;
the inventory below retains its earlier verification status.

Run from this worktree (the default bbox and zoom also come from `config.yaml`):

```sh
python scripts/basemap.py fetch --bbox 27.4 40.9 41.8 46.7 --zoom 5-11 --out /home/jorobg/Coding/Maris/data/basemap/eox-s2cloudless-2016 --dry-run
```

The dry-run uses no network and writes nothing. It prints **5312 tiles** and
**1,392,508,928 bytes (1.39 GB)** as a conservative upper bound, not a measured
download size. Every JPEG is limited to 262144 bytes; larger responses fail.
Both the planned bound and actual cache bytes are guarded by a decimal 3 GB
ceiling. Existing files count against the budget. Basemap settings are in
`config.yaml`; the hard ceiling cannot be raised there.

After reviewing the dry-run, the command center starts the real download as a job:

```sh
scripts/hk job start satellite-basemap-052 --mem 1G -- /home/jorobg/Coding/Maris/.venv/bin/python /home/jorobg/Coding/Maris-wt/052-satellite-basemap/scripts/basemap.py fetch --bbox 27.4 40.9 41.8 46.7 --zoom 5-11 --out /home/jorobg/Coding/Maris/data/basemap/eox-s2cloudless-2016
```

At the configured one request/second, allow at least 89 minutes plus transfer and
retry time. Requests are sequential, with bounded exponential retries and
`Retry-After` handling for throttling. Rerun the same command after interruption:
finished JPEGs are validated and skipped; partial downloads are never published.
`source.json` identifies the provider/layer/licence and `fetch.summary.json`
records bbox, zooms, counts, bytes, configured thresholds, time and completion.
Unknown source directories, conflicting metadata and corrupt cached tiles fail
without replacing imagery. Investigate them or select a fresh output directory.

Open `$MARIS_DATA/basemap/preview.html` directly from disk after fetching.
The viewer uses only sibling XYZ tiles and `_leaflet/` assets, copied from the
already pinned `django-leaflet==0.34.0` package (Leaflet 1.9.3, BSD-2-Clause;
copyright and licence retained in `_leaflet/LICENSE.txt`). No CDN or local server
is needed. The map reports loaded/missing tiles and has no online tile fallback;
disconnect networking and zoom through 5–11 before the pitch. A fixture browser
check proves local loading; it does not establish real imagery coverage.

## Radar, AIS and reference layers

| Dataset and source URL | Use and repository evidence | Licence | Attribution line |
| --- | --- | --- | --- |
| [Copernicus Sentinel-1 IW GRD](https://dataspace.copernicus.eu/explore-data/data-collections/sentinel-data/sentinel-1) | VV/VH measurements and calibration/noise annotations via CDSE S3 (`maris/grd.py`); alternative Sentinel Hub Process fetch (`maris/fetch_s1.py`). Official product/time retained in outputs. | Exact Sentinel data licence text **not checked**; none bundled. | “Contains modified Copernicus Sentinel-1 data (2026).” Exact required wording **not checked**; use the acquisition year for other scenes. |
| [Copernicus DEM via Sentinel Hub](https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/DEM.html) | Server-side `COPERNICUS_30` orthorectification in the alternative fetch, configured in `config.yaml`. The default GRD path has no terrain correction. | DEM-specific terms **not checked**. | Copernicus DEM; exact provider/copyright line **not checked**. |
| [aisstream.io](https://aisstream.io/) | Live received AIS archived to `$MARIS_DATA/ais/ais.sqlite`, then estimated at scene midpoint. `maris/ais_logger.py`, `maris/ais_lookup.py`. | Data reuse/redistribution terms **not checked**; API access is not a recorded data licence. | “AIS received via aisstream.io.” Required wording **not checked**. |
| [Global Fishing Watch SAR presence](https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/v3/4wings/report) | `public-global-sar-presence:latest`; cached **density grids**, not individual ships. `maris/gfw.py`, [task 016](../tasks/016-gfw.md). | Dataset-specific licence/redistribution terms **not checked**. | “Global Fishing Watch, SAR presence density.” Required wording **not checked**. |
| [Global Fishing Watch AIS gaps](https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/v3/events/) | `public-global-gaps-events:latest`; cached events optionally inform risk. Task 016 records a response resolved to v5.0; query summaries retain dataset/date provenance. | Dataset-specific licence/redistribution terms **not checked**. | “Global Fishing Watch, AIS gap events.” Required wording **not checked**. |
| [Marine Regions World EEZs, VLIZ WFS](https://geo.vliz.be/geoserver/MarineRegions/wfs) | Six Black Sea state features bundled in [`eez.geojson`](../data_sources/eez.geojson); clipped and simplified, with exact request, retrieval time, source ID and raw-response hash. | **CC BY 4.0**, recorded in each feature; [licence](https://creativecommons.org/licenses/by/4.0/). | “Flanders Marine Institute (VLIZ), Marine Regions, World EEZs. Clipped and simplified by Maris.” |
| [EMODnet Human Activities: Offshore Installations](https://ows.emodnet-humanactivities.eu/geonetwork/srv/api/records/ddbe3597-4e3f-4e74-8d31-947c4efef2e9) | `emodnet:platforms` WFS records in [`ignore.geojson`](../data_sources/ignore.geojson); fixed-structure evidence, mobile units excluded. [Bundled provenance](../data_sources/README.md#fixed-offshore-structures-ignore-list). | **CC BY 4.0**, per archived metadata and feature records; [licence](https://creativecommons.org/licenses/by/4.0/). | “EMODnet Human Activities; data originator Cogea Srl. Filtered and combined by Maris.” |
| [OpenStreetMap via Overpass](https://overpass-api.de/api/interpreter) | Offshore structures in the combined ignore layer; source IDs, tags and merged `source_records` retained. Some way/relation positions are approximate bbox centres. | **ODbL 1.0**, recorded in features; [copyright/attribution](https://www.openstreetmap.org/copyright), [licence](https://opendatacommons.org/licenses/odbl/1-0/). | “© OpenStreetMap contributors.” Retain ODbL information and the separate EMODnet credit for the combined database. |
| [OpenStreetMap pipeline features](../data_sources/pipelines.geojson) | The bundle contains 15 OSM features. Multiple segments can represent one pipeline. Maris clipped and simplified the linework. Positional accuracy is unspecified. | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), recorded in each feature. | [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright). |
| [TeleGeography Submarine Cable Map](https://www.submarinecablemap.com/api/v3/cable/cable-geo.json) | Six Black Sea/Kerch Strait systems in [`cables.geojson`](../data_sources/cables.geojson), clipped and simplified from cached source segments; source names retained, approximate and schematic. Fetch time, URL and raw SHA-256 are in the bundle and `context.summary.json`. | **CC BY-NC-SA 3.0**, [licence](https://creativecommons.org/licenses/by-nc-sa/3.0/). A commercial product needs a licence from TeleGeography. | Cable routes © TeleGeography Submarine Cable Map (CC BY-NC-SA 3.0), schematic |
| [OSM land polygons](https://osmdata.openstreetmap.de/data/land-polygons.html) | Actual land-mask source: `land-polygons-split-4326.zip` → AOI-clipped `$MARIS_DATA/context/land.gpkg`. Source and attribution retained in `landmask.summary.json` and demo basemap metadata. `maris/landmask.py`. | **ODbL 1.0**, recorded by the implementation; [OSM copyright](https://www.openstreetmap.org/copyright). | “© OpenStreetMap contributors, ODbL. Land polygons clipped by Maris.” |

[Natural Earth](https://www.naturalearthdata.com/) is **not used** by the current
land-mask implementation. Its licence and attribution were **not checked** here;
do not credit it for the OSM-derived basemap.

GFW SAR cells must stay labelled “GFW density, not per-ship” and cannot supply
detector precision/recall. A gap event or missing received AIS does not establish
intentional shutdown. Query dates do not prove current coverage or global data
freshness. EEZ simplification is approximate; overlapping claims and source names
are retained without resolving sovereignty. The bundled ignore layer has 23
positions, fetched 28 November; Galata, Kavarna, Lebada and Midia are missing by
name. It is not a complete or current survey.

The cable bundle publishes KAFOS, Caucasus Cable System, Georgia-Russia, Kardesa,
Energy Bridge Cable and Kerch Strait Cable. These are source-map routes, not
surveyed positions or evidence that a system is operational. Of seven systems
with positive-length bbox intersections, MedNautilus Submarine System is excluded:
its clipped lines run southwest from Istanbul (28.9882°E, 41.0406°N) to 40.9°N,
in the Sea of Marmara/on land, without a Black Sea or Kerch Strait water segment.
The exclusion's source ID, reason and clipped geometry are retained in the bundle
and context summary. This is an explicit geographic review in `context:` settings,
not an automatic water-mask classification. The old Balchik–Poti placeholder is
archived in `cables-before-telegeography-9771395dfb6f68287fc36c740b64f07a689ea247ddac1543a8a5c1c4cc4e0973.geojson`
and is no longer an active cable input.

## Training data and model assets

| Dataset/model and source URL | Use and evidence | Licence | Attribution line |
| --- | --- | --- | --- |
| [LS-SSDD-v1.0](https://github.com/TianwenZhang0825/LS-SSDD-v1.0-OPEN), [authors' paper](https://www.mdpi.com/2072-4292/12/18/2997) | Sentinel-1 ship-detection dataset underlying the exploratory fine-tune. Full official release was not downloaded by task 030. | Upstream repository **Apache-2.0**, recorded by [task 030](../tasks/030-yolo-finetune.md); scope of the original imagery/data grant **not checked**. | “Tianwen Zhang et al., LS-SSDD-v1.0.” |
| [MyAuroralPlace/LS_SSDD_small_single mirror](https://huggingface.co/datasets/MyAuroralPlace/LS_SSDD_small_single/tree/5478a3f287fdee0ca80897931af2af9a614d26bf) | Actual selected derivative: revision `5478a3f287fdee0ca80897931af2af9a614d26bf`; task 030 records archive hash/inventory, also embedded in `maris/yolo_train.py`. | Mirror archive `data.yaml` declares **CC BY 4.0**, per task 030; lineage and reconciliation with upstream terms **not checked** independently. | “LS-SSDD-v1.0, Tianwen Zhang et al.; derivative distributed by MyAuroralPlace, revision 5478a3f.” |
| [selimsef xView3 code and weights](https://github.com/selimsef/xview3_solution/releases/tag/weights) | Pretrained VV/VH model and six-checkpoint ensemble; names, URLs, sizes and hashes in `config.yaml`. Architecture vendored at upstream commit `558c15a979f889851b86a797518268944866e820`; weights stay outside Git. | **Apache-2.0**, per upstream probe in [task 031](../tasks/031-xview3-trial.md) and bundled [licence](../third_party/xview3_selim/LICENSE). Checkpoint-specific grant not separately bundled: **not checked** beyond that probe. | “selimsef, xview3_solution, second-place xView3 solution; Apache-2.0. Inference adapted by Maris.” Retain the bundled licence and [modification notes](../third_party/xview3_selim/README.md). |
| [MeWan2808 YOLOv8n SAR checkpoint](https://huggingface.co/MeWan2808/yolov8n-sar-vessel-detection) | Exploratory baseline and optional fine-tune starting point. [Task 024](../tasks/024-yolo-trial.md) records model-card probe; original SAR-Ship lineage, polarization and radiometric stretch are unverified. | **MIT**, per model card recorded in task 024; underlying training-data permissions **not checked**. | “MeWan2808, yolov8n-sar-vessel-detection.” |

The LS-SSDD mirror has an undocumented uint8 stretch, lacks pure-background chips
and shares parent scenes across its train/validation/test chip splits. Its
validation score is not scene-independent Black Sea accuracy. Public checkpoint
training histories do not establish independence from a new evaluation set.
xView3 training imagery itself is not downloaded by the Maris inference path;
the checkpoint/code licence is not a licence for that imagery.

## Local illustrations and evaluation labels

| Dataset and repository URL | Licence | Attribution line and limits |
| --- | --- | --- |
| [Archived cable illustration](../data_sources/cables-before-telegeography-9771395dfb6f68287fc36c740b64f07a689ea247ddac1543a8a5c1c4cc4e0973.geojson) | Explicit data licence **not checked**. | “Maris illustrative Balchik–Poti route; approximate endpoints.” Preserved for history; not used by the active context build. |
| [Port points](../data_sources/ports.geojson) | Explicit data licence **not checked**. | “Maris approximate port locations.” Eight placeholder points; upstream coordinate provenance **not checked**. |
| [Zones](../data_sources/zones.geojson) | Explicit data licence **not checked**. | “Maris placeholder zones.” Currently empty; it supplies no verified war-affected/thin-AIS boundaries. |
| Manual held-out labels: [label-kit contract](../tasks/026-label-kit.md), `$MARIS_DATA/labels/` | Annotation redistribution licence and annotator attribution **not checked**; record with each returned set. | “Maris manual radar labels, single annotator; source product and labelled area recorded in the evaluation.” Never use them for model training or edit detections to fit labels. |
| [Test fixtures](../tests/fixtures/) | Separate fixture redistribution terms **not checked**; source credits remain applicable to recorded excerpts. | “Maris synthetic test fixtures”; GRD XML excerpts credit Copernicus Sentinel-1, recorded GFW responses credit Global Fishing Watch. Fixture READMEs identify synthetic versus recorded inputs. These are not pitch evaluation labels. |

Incoming researcher files replace a context layer's bundled inputs. Their
licence, upstream URL and attribution are **not checked** by this inventory;
inspect `context.summary.json`, feature metadata and the source files for the
actual run. Preserve `placeholder`, `approximate`, source IDs, hashes, retrieval
times, licences and attribution when copying derived products. See
[context input rules](../data_sources/README.md).

## Overnight scene scan

`maris.scan plan` queries only the public CDSE catalogue endpoint already used
by `maris.scenes`, within `scenes.max_requests` (100 maximum). It reads cached
OSM pipelines/land and the local AIS archive; it downloads no radar imagery.
`scan.recent_since` and `scan.pipeline_since` select recent AOI passes and older
passes within `scan.pipeline_distance_m` of the union of non-placeholder OSM
pipeline lines. Recent passes sort first; older passes sort by pipeline length
inside their footprint. Sea fraction uses the footprint clipped to the AOI in
EPSG:6933. Pipeline distance/length use an AOI-centred WGS84 AEQD projection.
`has_ais_reports` describes temporal reports anywhere in the archive within the
configured ±30 minutes; `ais_ships` counts distinct MMSIs inside the footprint.
Neither establishes continuous reception. Actual dark/no-coverage decisions
remain with the existing matching configuration, including its own AIS window.

From the task worktree, prepare a new plan without overwriting an older plan:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.scan plan --out dist/scan/plan.ready.json
```

The command center starts the long job; the implementer does not download scenes:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data scripts/hk job start scene-scan --mem 9G --env CDSE_S3_ACCESS_KEY,CDSE_S3_SECRET_KEY -- /home/jorobg/Coding/Maris/.venv/bin/python -m maris.scan run --plan /home/jorobg/Coding/Maris-wt/050-scene-scan/dist/scan/plan.ready.json
```

Add `--limit N` after the plan path to bound newly attempted scenes. Each scene
uses the existing GRD → preprocess → CFAR → AIS lookup → match → AIS gaps →
risk → cheap cached/size-based ship type → alerts → app preparation CLIs under
the existing memory cap. Risk/detection/matching settings are unchanged.
Unsupported single-polarisation products remain visible in the plan and are
skipped by the dual-polarisation GRD pipeline. The runner preserves existing
runs and raw inputs, and archives its catalogue as `scenes.scan-*.json` so AIS
lookup retains the official footprint without replacing `scenes.json`.

Before every new scene it requires at least `scan.reserve_bytes` (20 decimal GB)
plus the catalogue product size. On success, retained GeoJSON and both radar
overlays are checked before cleanup. On failure, the error summary is retained
and raw/large named intermediates are removed before continuing. A cleanup
failure stops the batch. Only scan-owned scene SAFE/zip paths and named
`sigma0.tif`, `prep.tif`, `mask.tif`, `tiles/` intermediates above 200 decimal MB
are eligible (tile-directory size is aggregate). Every GeoJSON and summary,
quicklook, chip and app cache survives. Symlinks are refused. A1F4, 0FF7,
`xv3_*`, labels, AIS, models, training data and unrelated runs are preserved.

`dist/scan/scan.log.json` records each planned/completed deletion with its path
and logical byte size. Per-scene `scan-cleanup.summary.json` records completed
removals and SHA-256 hashes of prepared overlays when their raster inputs were
removed. The app accepts those cached overlays only for a successful,
scene-matched scan and completed cleanup; live rasters, settings and focus
inputs retain the usual stale-cache checks. `dist/scan/results.md` reports saved
counts and the highest-scoring candidate's reasons, with missing values shown
as missing. Rerunning the same plan preserves previous rows and journals and
attempts only new scenes. Results are candidates for review, not accuracy
metrics or evidence of intentional AIS shutdown.

The scan never probes SSH. Each scene's `run.summary.json.pending_a5000.command`
is an exact deferred `scripts/a5000_scan.sh` launcher for both Hybrid and xView3.
The command center may wrap that saved command in a separate `hk job start`
with the same two S3 environment variables. Because cleanup removes model
inputs, this explicit GPU job downloads/rebuilds them in isolated
`data/detectors/{hybrid,xview3}` roots, one method at a time, invokes the existing
`scripts/a5000.sh`, runs the same post-processing and cleans its own raw/large
intermediates. It preserves CFAR evidence and refuses existing detector runs.
It requires the existing A5000 access and cached weights; scan itself installs
no models, starts no remote job and makes no paid call.
