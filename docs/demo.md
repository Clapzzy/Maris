# Offline pitch demo

The main demo is the map page: `python scripts/serve_web.py --port 8700`, then open
<http://localhost:8700> (see the [README](../README.md)). This guide covers the earlier
Streamlit replay, kept as a fallback.

Run these commands from the repository root. Choose the approved golden
scene at rehearsal; the application does not hard-code one. Set `SCENE_ID` to its
full official Sentinel-1 product name (without `.SAFE`).

```bash
source .venv/bin/activate
export MARIS_DATA=$PWD/data
```

List the available cached products if needed:

```bash
python -c 'import os; from maris.app_data import discover_scenes; print("\n".join(s["scene_id"] for s in discover_scenes(os.environ["MARIS_DATA"])))'
```

After exporting the selected `SCENE_ID`, prepare and launch:

```bash
python -m maris.app_data --prepare --scene "${SCENE_ID:?Set SCENE_ID to the approved cached product name}"
streamlit run app.py -- --demo --scene "$SCENE_ID"
```

Open the local Streamlit address shown in the terminal. Omitting `--scene` keeps
the existing scene picker and prefers runs with risk results. Without `--demo`,
the original replay is available:

```bash
streamlit run app.py
```

Preparation reads only local files. It downsamples `prep.tif` into `app.png` and
`app.summary.json` for the regular replay. For the guided demo it also prepares
`demo-radar-focus.png` and `demo-radar-focus.summary.json`. These read only the
zoomed detection/observable-AIS window from `prep.tif` and `mask.tif`, targeting
`demo.radar_resolution_m` (25 m per pixel) with a `demo.radar_max_px` (2000 px)
long-side cap. The cap can make large views coarser; source pixels are never
upscaled. Band 1 is the fixed VV dB grayscale (`preprocess.vv_db_range`);
`mask.tif=0` and nodata pixels are transparent. The RGB and old scene-wide demo
caches stay intact. Run preparation once after this update, even for an
already-prepared scene. It converts cached `context/land.gpkg`, when present, into
`demo-land.geojson` and `demo.summary.json` under `runs/$SCENE_ID/`. Land is clipped
to the configured AOI and simplified only for display, with attribution retained
from `context/landmask.summary.json`. Existing valid caches are reused; conflicting
or stale caches are refused. Refresh derived caches if
their inputs changed. Preparation never replaces detections or changes labels.

Keep the chosen run, `scenes.json`, `context/`, `config.yaml`, `.streamlit/`, and
the installed Python environment on the laptop. The complete chain uses
`detect.geojson`, `detect.summary.json`, `match.geojson`, `match.summary.json`,
`ais_at_scene.parquet`, `risk.geojson`, `risk.summary.json`, and
`alerts/{alerts.json,alerts.summary.json,alert_1.md,chip_1.png}`, plus any ship chips
referenced by the risk file. The alert record's `chip` field controls the image;
other cached chip names also work. A missing/empty draft collection falls back to
the highest-points risk ship, breaking ties by nearest infrastructure distance.
The fallback shows that ship's reasons and chip, explicitly labelled as a
fallback. Both review-card paths show position and acquisition time. Chips render
at 320 px or more: preparation writes a separate `demo-chip-<hash>.png` and its
summary with an intrinsic width of at least `demo.chip_display_px` (320 px),
using nearest-neighbour upscaling. Detection chips use their red channel (the
same fixed VV dB grayscale as the overlay), rather than the three-band colour
composite. Original chips stay intact. A 200 m bar under the image uses the
original PNG's native `pixel_size_m`, or the alerts pipeline's recorded scale-bar
pixel span. Its fraction of the displayed width stays unchanged by upscaling.
If scale metadata is absent, the card says so rather than inventing a scale. Missing files
or summaries stay visibly unavailable.
Preserve file modification times when copying the prepared data (for example,
with `cp -a`), because the caches check source file size and modification time.

The scene step uses the full footprint from `scenes.json`, or the catalogue
footprint saved in `ais_lookup.summary.json`. An explicit AIS bbox or cached
radar rectangle is labelled as analysis area/coverage instead of a full scene
footprint. Rehearse with the full footprint available.

No map tiles, CDN scripts, external fonts or remote chip images are requested by
the demo. Leaflet and its images come from the installed wheel; cached land
provides the basemap. Without prepared land the map stays plain and says so.
The repository's `.streamlit/config.toml` disables usage telemetry and uses the
viewer toolbar to hide Deploy for the pitch. Start from the checkout so
Streamlit reads that configuration. Disconnect the laptop's
network and rehearse all five stages before the pitch.

Steps two through four share the bounding box of radar detections and observable
AIS, padded by `demo.focus_padding_m` (5000 m). AIS labelled `not_observable` by
`match.geojson` is excluded. With no positions, the view falls back to cached
radar coverage, then the AOI. The demo uses neutral ink and land colours, with
warm risk accents configured under `demo.palette`; regular replay keeps its
existing map colours. Metric rows contain at most three short labels.

Counts are read from stage summaries, never recounted from map features. The
review step repeats the risk counts from `risk.summary.json`, including when
there are no MEDIUM+ alerts. Displayed lengths round to whole metres and distances
to 0.1 km; stored evidence and scores stay unchanged. Hover
over a metric's help icon for its summary filename; hover over the scene label
for its metadata summary. Map tooltips name the layer/evidence file. Alert text
and chip also expose their cached file on hover. Illustrative infrastructure
remains labelled **placeholder**. Edit the five judge-facing sentences under
`demo.captions` in `config.yaml`; `demo.land_simplify_degrees` controls only the
prepared land display.

## Three-minute click script

The scene picker plus four **Next** clicks gives five stages. **Back** revisits a
stage; changing scene returns to the beginning. No typing is needed after launch.

| Time | Stage and action | Spoken cue |
| --- | --- | --- |
| 0:00–0:25 | Scene: point to the footprint and acquisition label. | “An analyst starts with a dated Copernicus radar pass over the Black Sea, through cloud and darkness.” |
| 0:25–1:00 | Next: radar and all cached detections. Hover the detection count's help icon. | “These are vessel candidates from the radar image; this summary records the count and keeps its source visible.” |
| 1:00–1:40 | Next: AIS comparison. Point to matched and dark categories and hollow AIS circles. | “We compare radar with received AIS at acquisition time. A dark candidate has no matching broadcast in this comparison; it needs checking.” |
| 1:40–2:20 | Next: cables/pipelines and risk colours. Call out any placeholder label. | “Proximity and the recorded risk rules put likely infrastructure concerns first. Illustrative routes are labelled; the analyst can see the limits of the evidence.” |
| 2:20–3:00 | Next: top draft, chip and reasons (or explicitly named fallback). | “This is a candidate for human review. The analyst receives the radar evidence and reasons, then checks patrol or VTS observations before deciding what to do.” |

Headless verification runs the entire guided sequence with socket connections,
DNS, raster reads and preparation functions blocked, checks embedded asset URLs,
and verifies that the cached run stays unchanged:

```bash
make check
```

## Backup video

From the checkout containing `scripts/record_demo.sh`, activate the shared Python
environment and record the prepared golden scene with this exact command:

```bash
source .venv/bin/activate
MARIS_DATA=data scripts/record_demo.sh S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --seconds-per-step 8 --captions
```

The output is
`dist/video/maris-demo-S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4.mp4`.
It is a silent 1920×1080 H.264 MP4, with eight seconds at each of the five stages
plus loading and transitions. `--captions` burns the displayed step sentences at
the bottom; omit it for the app's own captions only. Edit those sentences in
`config.yaml` under `demo.captions`. Use `--seconds-per-step 36` for roughly three
minutes, and `--out dist/video/maris-demo-sunday.mp4` to save a new take. Existing
outputs are refused; choose a fresh filename for each re-recording. `dist/` is
git-ignored. The command prints the absolute output path, duration and byte size.

Prerequisites are `node`, `streamlit` from the activated shared environment,
system `ffmpeg` with `libx264` (and `drawtext` for burned captions), and Chromium
installed for Playwright: run `npm install` once in the repo root (Playwright
1.64.1, pinned in package.json). Worktrees reuse the main checkout's copy via
`MARIS_PLAYWRIGHT`, which the Makefile exports. Set
`FFMPEG=/absolute/path/to/ffmpeg` to select another compatible executable.
`MARIS_DATA` defaults to this checkout's `data/` when omitted. Prepare caches
using the instructions above before recording; the recorder reads them as-is.

The command starts its own headless demo app on a free loopback port, waits for
health and for each stage's heading and map images, then clicks **Next** four
times. Each stage starts at the top and gently scrolls down halfway through its
pause to show evidence below the viewport. Browser requests stay local. It stops
and reaps that app by its exact PID before conversion, including on failure or
Ctrl-C. A cached-demo error, missing
stage or failed conversion exits non-zero and leaves no finished MP4. Review the
saved video before copying it to the pitch laptop. `make check` covers argument
parsing, port/PID handling with a fake server, the five-stage sequence with a fake
browser, and tiny real ffmpeg conversion; it launches no browser.
