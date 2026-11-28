# Now (handover, Sat 28 Nov 20:50 Sofia)

The live state the command center needs beyond `hk status` and the task files. Read this, then `scripts/hk status`, then `/loop /tick`. Update it at each gate; delete what is no longer true.

## Fixed points (Sofia)

Sun 29 Nov: golden scene chosen by 10:00 · backup video re-recorded by 12:00 · **code freeze 14:00** · TAIKAI submission 15:00 · pitch 15:05. Outward-facing actions (TAIKAI, emails, messages) need Martin's explicit yes. GitHub push is allowed (`hk merge --push`, never Claude attribution).

## Links

- Team plan (Claude Doc): https://claude.ai/artifact/TccQc92GrA9REVAiXBu92g
- Design brief (Claude Doc): https://claude.ai/artifact/V8xR2iJZuYgauY1b3LZh8A · Figma file 6s6wFmGhYMv5XPhBWp6TbD (pages "Redesign — editorial", "Wireframes — for designer"). Designer has the wireframes; when screens come back, Codex implements them (app is currently a narrow centered column).
- Drive "Maris – CASSINI Hackathon 2026" (1-84O1PbNkCVcPLUMeudxFru33VXUL7Nv) → "Labelling kit (ArcGIS Pro)" (1g8x6zAb7XhM6K-ZWeDVkVh8VOkV9Gr7A) → "Returned labels" (1UHy3eHonZMEp6sIsGB28uDCA5DjReL-Q). The Drive connector was reconnected 18:30 and now sees files the team uploads.
- GitHub git@github.com:Clapzzy/Maris.git; origin/main = 4f53ed8.

## Machine

- This PC; Martin SSHes in from a laptop. `.env` holds AISSTREAM_KEY, LAB_TOKEN, SH_*, CDSE_S3_*, GFW_TOKEN (never read or print it).
- A5000: `sudo wg-quick up maris-a5000` (not on at boot), `ssh a5000` (gorobg@192.168.1.75). 2× RTX A5000 free (andrey's llama stopped), **13 GB disk free there**. Launchers `scripts/a5000.sh`, `scripts/a5000_classify.sh`. Codex cannot ssh or use GPUs: GPU jobs are started by Claude with `hk job start`.
- Disk here: ~55 GB free. /tmp is a 7.8 GB tmpfs (RAM).

## Jobs running at handover

- `ais` (logger → data/ais/ais.sqlite, ~17k msgs since 27 Nov), `demo-app` (Streamlit), `sunday-batch` (watching for Sun scene, runs maris.run), `sunday-a5000` (waits for sunday-batch, then A5000 hybrid).
- `xv3-benchmark-evening` (started 20:10 from **trunk code**, not by me — Martin or a Codex app session): `maris.benchmark run --all --methods cfar,xview3,hybrid --a5000` on the 6 ingested xView3 scenes (data/runs/xv3_*). I stopped my duplicate run from the 042 worktree to avoid colliding. When it ends: read dist/benchmark/xview3.md. If it fails on the bug the 042 fix addressed, merge 042 first (below) and rerun.

## ⚠ Trunk is dirty (not mine)

Between 20:10 and 20:22 someone edited trunk directly: README.md, app.py, config.yaml, docs/data-sources.md, maris/app_data.py, tasks/035-evaluate.md, tests/test_app_*.py, tests/test_evaluate.py, plus new tasks/044-ais-coverage.inspect.md (an inspection of 044 in the app: published 0FF7 app fails on `no-tnr.grd.summary.json` provenance; wording fixes). Ask Martin whose it is before committing or stashing. `hk merge` refuses until trunk is clean.

## Ready to merge (checks green, blocked only by dirty trunk)

- **045 classifier v2** (`hk check` green): model data/models/classify/opensarship-v2-045. Test 1032 chips, classes cargo/tanker/other: balanced accuracy 0.568 vs baseline 0.333, macro-F1 0.471 vs 0.285 → gate passed. Plain accuracy 0.580 < always-cargo 0.745. Tanker precision 0.30. Domain shift (Chinese ports → Black Sea) unmeasured. If shown in the app, label it "probable type (experimental)". After merge: `python -m maris.shiptype --scene <A1F4|0FF7>`, then look at the app.
- **025 fix** (`hk check` green): forced reruns now move stale demo caches aside and regenerate them (tonight `--force match/risk` broke the app on both scenes; I moved caches to runs/*/app-cache-before-044-* and re-prepared by hand).
- **042 fix** (not yet checked): ingest "Write failed" fix, per-scene status, exception chain. Run `hk check 042-xview3-benchmark`, merge.

## Done and verified tonight

- 043 real routes (merged 4671342): 15 OSM pipeline segments (TurkStream, Blue Stream, CPC, Kuban–Crimea), extents plausible; cables stay one placeholder (Balchik–Poti) — no allowed source has cable routes in the AOI. Context rebuilt, risk rerun. TODO: OSM/EMODnet attribution line in the app.
- 044 AIS coverage (merged 65872a9): 0FF7 101 dark → 101 `no_ais_coverage` LOW (0 AIS reports that day: logger started 27 Nov); A1F4 unchanged (4 matched, 1 unmatched_radar, all LOW). Own-log export: 4 offshore gaps, 13 loiters near infrastructure; gap MMSI 304667000 (22:43 → 14:30) verified in sqlite. Gaps are our reception gaps, not proof of switch-off — say so in the pitch.
- xView3 validation: 6 scenes (most labels) downloaded, SHA1-checked, extracted, ingested (data/train/xview3/<id>/, metadata.json product names from ESA_xView3_sceneName_mapping.csv). validation.txt signed links expire **Sun 00:12 Sofia**; 44 more scenes available until then (~1.4 GB each, `aria2c --input-file`, see pick6.aria2 pattern).
- Labels: the two returned files (Burgas a01, shelf a06) are **the empty template** (0 features, identical schema) — edits never saved. Martin was given the fix text (attribute table check → Edit → Save → zip from the same folder, or Features To JSON). New areas a07 (Danube-mouth anchorage, ~45 detections) and a08 (off Constanța) uploaded in VV/VH parts; READ ME doc not yet updated for them. Returned files go to labels/incoming/, then `python -m maris.evaluate --incoming labels/incoming`.
- Classifier v1 (041): 0.599 vs always-cargo 0.882 → not used.

## Next, in order

1. Clear trunk ownership with Martin; merge 045, 025, 042 (`hk check` each again if main moved).
2. Benchmark result → dist/benchmark/xview3.md; check per-scene counts against validation.csv; state that xView3 models were trained on xView3 (not independent).
3. Look at the app myself on both scenes (Unverified wording, attribution, 044 inspection findings) — never claim UI state without looking.
4. Labels when they arrive → evaluate → only numbers from code-generated held-out evaluation go on slides.
5. Sunday: inspect sunday-batch output from ~07:00, choose golden scene by 10:00, re-record video by 12:00 (`MARIS_DATA=$PWD/data scripts/record_demo.sh <scene> --captions --out dist/video/maris-demo-sunday.mp4`), freeze 14:00 (`/freeze`).

## Learned (do not relearn)

- aisstream handshake takes 13–25 s (open timeout 60 s). GFW blocks Python's default UA; GFW v3 has SAR only as density grids.
- Sentinel Hub free tier 429s after ~7 quick requests; check footprint coverage before choosing a box.
- `hk spawn probe` only answers Questions; research that writes files needs `implement`. `hk job start` takes `--env`. Spawn detached: `setsid nohup scripts/hk spawn … > .hk/detached/X.out 2>&1 < /dev/null &`. `hk spawn fix NNN --note "<finding>"` is the way to hand Codex a live-use bug.
- `hk merge` fails "merged main into …; run hk check again" whenever main moved; recheck then merge. It also refuses on a dirty trunk.
- A job started from a worktree (`cd ../Maris-wt/X && scripts/hk job start`) lives in that worktree's .hk/jobs and is invisible to the trunk monitor.
- Stopping a maris.run job leaves `runs/<scene>/.run.lock`; check the PID is dead, then move the lock aside.
- App caches: demo-radar-focus signature includes match.geojson mtime; any rerun from match onward needs `python -m maris.app_data --prepare --scene S` after moving demo-*.png, demo-*.json, demo-land.geojson AND demo.summary.json aside (fixed in 025, pending merge).
- overpass-api.de refuses this network; https://maps.mail.ru/osm/tools/overpass/api/interpreter works (configured as fallback by 043).
- Drive connector: user-uploaded files were invisible until the connector was disconnected/reconnected; uploads > ~7 MB fail, so split kits into VV/VH zips (`zip` is not installed; use Python zipfile).
- OpenSARShip_2 has malformed XML in several scenes (045 repairs 23, excludes 3 with reasons).
- Codex receipts are not trusted: verify real-data outputs yourself before merging (Martin's rule).
- systemd stops a whole scope on OOM: keep heavy steps in capped jobs, one full-scene step at a time.
