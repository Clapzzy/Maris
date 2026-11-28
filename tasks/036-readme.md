# 036-readme

**Title.** README and architecture page a judge can read in 3 minutes
**Size.** S
**Status.** merged a377c9f3
**Area.** README.md, docs/architecture.md, docs/data-sources.md
**Secrets.** none

## Goal
Submission (TAIKAI, Sun 15:00) needs a project summary and likely a repo link. Judges score relevance, innovation/user value and team quality.

## Acceptance
- README.md: one-paragraph pitch (who, which decision, how), a 6-step "how it works" (Sentinel-1 GRD → calibration → sea mask → detection CFAR/xView3/hybrid → AIS matching → risk + alerts → app), how to run the demo offline (exact commands from docs/demo.md), the batch runner (`python -m maris.run`), repo map (one line per module), and limits stated plainly (approximate cable routes, single-annotator labels, AIS coverage gaps).
- docs/architecture.md: a mermaid diagram of modules and files (run dir contract: sigma0.tif, prep.tif, mask.tif, detect.geojson, ais_at_scene.parquet, match.geojson, risk.geojson, alerts/), one table of each step's inputs/outputs/command.
- docs/data-sources.md: every dataset with URL, licence and attribution line (Copernicus Sentinel-1, aisstream.io, Global Fishing Watch, Marine Regions EEZ CC BY 4.0, EMODnet, OpenStreetMap ODbL, Natural Earth/land mask source, LS-SSDD, xView3 weights Apache-2.0). Read the repo to get these right; mark anything unverified "not checked".
- No code changes. make check green.

## Approach
1. Increment 1: inspect demo/run/module contracts; write the README pitch, six steps, exact offline commands, module map and limits; compare commands with docs/demo.md and run `make check`.
2. Increment 2: trace actual run artifacts and CLI arguments; write the architecture diagram and input/output/command table; verify against source and existing fixtures, then run `make check`.
3. Increment 3: inventory datasets and provenance; write source URLs, licences and attribution with explicit “not checked” gaps; cross-check repository evidence and run `make check`.
4. Documentation only: use existing tiny-fixture checks; do not add code or implementation-mirroring tests.

## Receipts
- Increment 1: `make check` → exit 0; 1,137 passed, 3,141 warnings (128.35 s). Log: `/home/jorobg/Coding/Maris/.hk/scratch/036-readme/increment-1-check.log`.
- README audit → exit 0: six numbered steps, every `maris/*.py` module mapped, six offline command lines copied verbatim from `docs/demo.md`; `git diff --check` → exit 0.
- Increment 2: `make check` → exit 0; 1,137 passed, 3,141 warnings (127.02 s). Log: `/home/jorobg/Coding/Maris/.hk/scratch/036-readme/increment-2-check.log`.
- Architecture audits → exit 0: all eight batch CLI modules and required run files present; preprocessing/detection/matching/risk output names match source constants; every displayed Python CLI flag exists in its module parser. `git diff --check` → exit 0.
- Increment 3: `make check` → exit 0; 1,137 passed, 3,141 warnings (115.60 s). Log: `/home/jorobg/Coding/Maris/.hk/scratch/036-readme/increment-3-check.log`.
- Documentation audit → exit 0: all local links resolve, code fences and table columns balance, required datasets/licences/attribution fields present. Provenance checked against bundled GeoJSON metadata, `data_sources/README.md`, source/config, third-party licence and tasks 016/024/030/031. Unverified terms and lineage explicitly marked “not checked”; no external requests made.
- Confirmed branch `036-readme` at supplied base `fd8ef18f503f8f3e9c164277fb2e2c78d88d6532`. Only the three assigned documentation files and this required task record changed; no code, tests, data, dependencies, commits or jobs changed/started.

## Deviations
None. Required task bookkeeping is the only edit outside the three assigned documentation files. Existing independently specified fixtures cover the documented pipeline and offline replay; no new code or fixtures were added for this documentation-only task.

## Questions
None blocking. Missing licence details are marked “not checked” as required; recommendation: verify those source terms before redistributing datasets or model assets.

## Next
All 3 increments are complete; stop implementation after the final green check. Command center: review README.md, docs/architecture.md and docs/data-sources.md, then run from `/home/jorobg/Coding/Maris`:

```bash
scripts/hk check 036-readme
```
