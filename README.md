# Maris · Black Sea Watch

**Maris compares what ships say about themselves (AIS) with what the Copernicus Sentinel-1 radar satellite actually sees, and ranks the vessels near Black Sea cables and pipelines that an analyst should look at first.** Every score is explained point by point, and every alert is a draft for human review; nothing is sent automatically.

Built by team Maris (Team 19) for Challenge #3 at the [12th CASSINI Hackathon](https://www.cassini.eu/hackathons), Bulgaria, 27–29 November 2026: *EU Space for Peace and Resilience*.

![The radar scene: a Sentinel-1 pass over the Bulgarian coast with ships, cables and pipelines](docs/img/01-radar-scene.png)

## What it does

| Step | What you see |
|---|---|
| 1 · Radar scene | A Sentinel-1 IW GRD pass, its footprint and the sea area analysed, over a cached satellite basemap. |
| 2 · Radar detections | Ship candidates found in the radar image (CFAR, optionally confirmed by an xView3 neural-network ensemble). |
| 3 · Compare with AIS | Radar detections next to the AIS positions received at the same time: matched, radar-only, AIS without echo, no AIS coverage. |
| 4 · Infrastructure and risk | Distance from every ship to the nearest subsea cable or pipeline; ships near infrastructure rise to the top. |
| 5 · Ship-to-ship transfer risk | Vessels close together far offshore, with distances measured on the radar image. |
| 6 · Draft for review | Headline, facts (time, waters, nearest infrastructure) and the points behind the score. |
| 7 · Alerting | Radar chip, vessel identification, the cable hazard zone and who the draft would go to after analyst review. |

<p>
<img src="docs/img/03-radar-vs-ais.png" width="49%" alt="Radar picture next to the AIS picture">
<img src="docs/img/04-infrastructure-risk.png" width="49%" alt="Distances from ships to subsea cables">
</p>

![Alerting step with vessel identification, radar chip and risk analysis](docs/img/07-alerting.png)

## Quick start (offline demo)

Everything the demo needs is in this repository: three processed Sentinel-1 scenes, infrastructure layers and the cached basemap.

```bash
git clone https://github.com/Clapzzy/Maris.git && cd Maris
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/serve_web.py --port 8700        # reads ./data by default
```

Open <http://localhost:8700>. The page opens on the newest scene (Sentinel-1D, 29 Nov 2026, 04:13 UTC, off Varna and Burgas). Use **Next**, the step dots, or click a vessel card or map dot.

## Risk score

Transparent points from `config.yaml` (`risk:`). Each reason is shown on screen.

| Reason | Points |
|---|---:|
| Dark: no AIS where our receivers hear other ships | +3 |
| AIS position disagrees with the radar (possible spoofing) | +3 |
| Within 2 km of a cable or pipeline | +3 |
| Within 10 km of a cable or pipeline | +1 |
| Slow (under 2 kn) near a cable | +2 |
| AIS gap in the last 7 days | +2 |
| Loitering near infrastructure | +2 |
| Another ship within 500 m, more than 10 km offshore | +2 |
| Ship longer than 100 m | +1 |
| No AIS coverage at all | 0 (lack of reception is not evidence) |

**3+ points = medium, 6+ = high.** A high score means "look at this first", not "this ship is guilty".

## Process a new scene

```bash
export MARIS_DATA=$PWD/data
python -m maris.run --scene "$SCENE_ID" --dry-run     # official Sentinel-1 product name, without .SAFE
python -m maris.run --scene "$SCENE_ID"               # GRD → preprocess → detect → AIS lookup → match → risk → alerts
python -m maris.viewmodel --scene "$SCENE_ID"         # ships.json for the map page
```

Downloading a GRD needs Copernicus Data Space credentials (`CDSE_S3_ACCESS_KEY`, `CDSE_S3_SECRET_KEY` in `.env`). AIS comes from our own logger (`python -m maris.ais_logger`, needs an `AISSTREAM_KEY`). The xView3 and hybrid detectors need a separate GPU environment (`requirements-xview3.txt`) and the pretrained weights:

```bash
python scripts/fetch_xview3_weights.py     # ~1.7 GB from the selimsef/xview3_solution release, SHA-256 checked
```

## What is in the repository

| Path | Contents |
|---|---|
| `maris/` | The pipeline: scenes, GRD calibration, land mask, CFAR, xView3 adapter, AIS logger and lookup, matching, context layers, risk, alerts, evaluation, view model. |
| `web/`, `scripts/serve_web.py` | The map page (static HTML/JS, Leaflet vendored, works offline). |
| `app.py` | The earlier Streamlit replay (fallback). |
| `config.yaml` | Area of interest, thresholds, risk points, matching rules. |
| `data/runs/*/` | Three processed scenes: `ships.json`, radar chips and land overlay used by the map page. |
| `data/context/` | Cables, pipelines, ports, EEZs, land polygons, fixed objects. |
| `data/basemap/` | Cached Sentinel-2 cloudless tiles for the Black Sea (EOX, 2016). |
| `data/models/` | Our fine-tuned YOLO and ship-type classifier checkpoints. The xView3 weights are fetched separately (see above). |
| `data/labels/` | Ship labels drawn by our team in QGIS for evaluation. |
| `data/examples/` | Two illustrative example ships used in the pitch demo; flagged `example: true` and excluded from every count. |
| `tests/` | 1,600+ tests with small fixtures (`make check`). |
| `docs/` | [Architecture and file contracts](docs/architecture.md), [data sources and attribution](docs/data-sources.md), [demo guide](docs/demo.md), the Figma design frames. |

## Results so far

Measured, not claimed. A hit is a detection within 50 m of a labelled ship.

| Test | Precision | Recall | Notes |
|---|---:|---:|---|
| Our CFAR on 55 ships labelled by the team near the Danube mouth (24 Nov 2026) | 61% | 62% | Scene never used for tuning. |
| Our CFAR on the xView3 benchmark, > 20 km offshore (9 scenes, 2,403 labels) | 81% | 55% | Near shore (< 2 km) precision drops to 8%. |
| xView3 ensemble on the same 9 scenes | 73% | 73% | The model was trained on these scenes, so this is not an independent test. |

On the demo pass (29 Nov 2026, 04:13 UTC) all 26 displayed detections are on water, at least 520 m from the mapped coast; 18 match a received AIS broadcast.

## Limits

- **AIS coverage is coastal.** Our feed comes from shore receivers, so AIS stops about 40 km offshore; ships out there are labelled "no AIS coverage", never "dark".
- **Cable routes are schematic** (TeleGeography Submarine Cable Map), so distances are approximate and marked as such.
- **Near-shore detection is weak:** ports, piers and rocks cause false alarms.
- **Sentinel-1 revisits** a given area about once or twice a day, so this is a daily review tool, not a live tracker.
- The two example ships in `data/examples/` are illustrative and have no radar chip.

## Data and attribution

Contains modified Copernicus Sentinel-1 and Sentinel-2 data (ESA). AIS via [aisstream.io](https://aisstream.io). Pipelines, ports and land © OpenStreetMap contributors (ODbL). Cable routes © [TeleGeography Submarine Cable Map](https://www.submarinecablemap.com) (CC BY-NC-SA 3.0, non-commercial use only). Basemap: [EOX Sentinel-2 cloudless 2016](https://s2maps.eu) (CC BY 4.0). EEZ boundaries: [Marine Regions](https://www.marineregions.org). xView3 model: [selimsef/xview3_solution](https://github.com/selimsef/xview3_solution) (see `third_party/xview3_selim/`). Full details in [docs/data-sources.md](docs/data-sources.md).

## Licence

Code: [MIT](LICENSE). Bundled data keeps its own licence (see Data and attribution above): notably the TeleGeography cable routes are non-commercial only, and the xView3 code in `third_party/xview3_selim/` keeps its upstream licence.

## Team

Martin Kurtev and Simeon Tsvetkov (software), Boris Ivanov (pitch), Nikolay Yordanov (business), Darian Arsovski and Diana Zhelezarska (data and domain research), Raya Ivanova (web design and GIS).

## Development

```bash
make check          # compile + tests
npm install         # Playwright for the browser tests and demo recorder
```

Keep credentials in `.env` (git-ignored). Large raw scenes and intermediates stay out of Git under `data/raw` and `data/runs`.
