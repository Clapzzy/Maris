# Data sources and attribution

This inventory describes the implementation in this checkout, reviewed on
28 November 2026. Evidence comes from source, bundled feature metadata and prior
task receipts; no new network verification was performed. **Not checked** marks
missing or unresolved provenance, licence scope or required attribution wording.
Recorded terms below do not imply that every dataset is present in a demo run.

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
| [Cable illustration](../data_sources/cables.geojson) | Explicit data licence **not checked**. | “Maris illustrative Balchik–Poti route; approximate endpoints.” One straight line; no surveyed route source recorded. |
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
