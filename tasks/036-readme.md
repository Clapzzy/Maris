# 036-readme

**Title.** README and architecture page a judge can read in 3 minutes
**Size.** S
**Status.** ready
**Area.** README.md, docs/architecture.md, docs/data-sources.md
**Secrets.** none

## Goal
Submission (TAIKAI, Sun 15:00) needs a project summary and likely a repo link. Judges score relevance, innovation/user value and team quality.

## Acceptance
- README.md: one-paragraph pitch (who, which decision, how), a 6-step "how it works" (Sentinel-1 GRD → calibration → sea mask → detection CFAR/xView3/hybrid → AIS matching → risk + alerts → app), how to run the demo offline (exact commands from docs/demo.md), the batch runner (`python -m maris.run`), repo map (one line per module), and limits stated plainly (approximate cable routes, single-annotator labels, AIS coverage gaps).
- docs/architecture.md: a mermaid diagram of modules and files (run dir contract: sigma0.tif, prep.tif, mask.tif, detect.geojson, ais_at_scene.parquet, match.geojson, risk.geojson, alerts/), one table of each step's inputs/outputs/command.
- docs/data-sources.md: every dataset with URL, licence and attribution line (Copernicus Sentinel-1, aisstream.io, Global Fishing Watch, Marine Regions EEZ CC BY 4.0, EMODnet, OpenStreetMap ODbL, Natural Earth/land mask source, LS-SSDD, xView3 weights Apache-2.0). Read the repo to get these right; mark anything unverified "not checked".
- No code changes. make check green.
