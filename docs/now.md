# Now (handover, Sat 28 Nov 23:15 Sofia)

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

## Jobs running at handover (21:10)

- `ais`, `demo-app`, `sunday-batch` (watches for the Sun scene, runs maris.run incl. aisgaps), `sunday-a5000` (waits for sunday-batch, then A5000 hybrid).
- `xv3-benchmark-evening` (started 20:10 by a Codex app session Martin ran while Claude was rate-limited): `maris.benchmark run --all --methods cfar,xview3,hybrid --a5000` on the 6 ingested scenes. When it ends read dist/benchmark/xview3.md, check per-scene counts against validation.csv, and state that the xView3 models were trained on xView3 (not independent).
- `dl-xv3-more`: 3 more validation scenes (9b89b9dcce7dc85ev, 590dd08f71056cacv, 8204efcfe9f09f94v), unpacked then archive removed, metadata.json written. A detached chain (.hk/detached/xv3-more-chain.out) starts `xv3-ingest-more` when the download and the evening benchmark have both finished. Then run `maris.benchmark run --scene xv3_<id> --methods cfar,xview3,hybrid --a5000` for each and produce one report over all 9 (check how the report aggregates first). The signed links expire Sun 00:12. The 6 original archives were deleted after extraction and verification to free disk.
- Disk: ~46 GB free before the 3 new scenes (~6 GB each after the archive is removed). Keep ≥ 20 GB for Sunday's GRD and run.

## Checked 21:15–21:25 (Sat)

- App opened by Claude on A1F4 and 0FF7 (probe servers :8611 pid 3076273, :8612 pid 3076274; kill by PID when done). 0FF7 opens. Step 3 shows "Unverified (no AIS coverage) 101" with an honest caption; OSM credit under every map and a Pipelines OSM/ODbL credit on step 4 (link is default blue). Jargon still visible: "Top risk candidate · reasons fallback", "+0 … = 1, LOW" (not changed: ask Martin).
- Shiptype run on both (CPU torch 2.9.1+cpu installed into .venv for `maris.classify apply`): A1F4 5 ships (4 AIS-typed, 1 xView3 "type unknown"); 0FF7 101 (75 classifier: cargo 59, tanker 14, other 2; 26 unknown). App shows "probably cargo (SAR classifier)" → task 047 renames to "probable type: cargo (experimental)"; rerun shiptype on both after merge and look again.
- Labels: a07 returned empty again (0 features); a08 has 6 ships. `maris.evaluate` on a08 alone (dist/eval-0ff7-a08): CFAR 3 TP / 3 FP / 3 FN; xView3 2/5/4; YOLO-ft 0/0/6. 6 ships is too few for a slide. Including empty a07 counted it as ship-free sea (CFAR precision 0.052, dist/eval-0ff7-a07a08-invalid) → task 048. Superseded a07 kit moved to dist/labelkit-superseded/. Drive also has c01 and b01 returns (721/769 B, not checked, likely empty).
- Merged + pushed: 047 (main 2a4c810; app step 5 on 0FF7 now reads "probable type: cargo (experimental)", seen in the app; shiptype outputs regenerated, old ones in runs/<scene>/aside-shiptype-2130/), 048 (main 4b910c9; verified on real returns: a07 listed as excluded "no features", a08 numbers unchanged, superseded kit skipped).
- Placeholder video: dist/video/maris-demo-placeholder.mp4 (91 s = A1F4 43 s + 0FF7 48 s, captions on, recorded with scripts/record_demo.sh; needs PATH=.venv/bin). Frames checked.
- xView3 benchmark (6 scenes) done 22:17: dist/benchmark/xview3.md. Ship labels 1518 = validation.csv per scene (ship = vessel non-LOW, unsure = LOW, platform = is_vessel False), checked. Overall: xview3 P 0.723 R 0.742 F1 0.733; hybrid P 0.752 R 0.626 F1 0.683; cfar P 0.272 R 0.511 F1 0.355. 049 merged (shore bins fixed: FP now split <2 km / 2–20 / >20 and sum to totals; cached rescoring; --force). **xView3/hybrid numbers are in-sample, not held-out**: checkpoint is selimsef `val_only_TimmUnet_resnet34_77_xview`; his README: "In the end I used pure validation data with small holdout sets for evaluation" (github.com/selimsef/xview3_solution). Only CFAR's xView3 numbers are clean. Slides: CFAR only, or xView3 numbers labelled 'model trained on these scenes'. **9-scene report done 23:33: dist/benchmark/xview3-9-shore-fixed.md** (2403 ship labels = validation.csv per scene, checked). CFAR (held-out, honest): P 0.258 R 0.444 F1 0.326; >20 km from shore P 0.814 R 0.549; <2 km P 0.084. xView3 P 0.725 R 0.726 F1 0.726 and hybrid F1 0.656 are in-sample (val_only checkpoint). xv3-bench-more died only at the final combine (thresholds changed by 049 mid-run); its inference was reused.
- Drive returns c01 (S1C 11 Nov) and b01 (Bosphorus 18 Nov) are also empty templates. Only a08 (6 ships) has labels. Martin says more labelled ships exist: location unknown, asked.

## Night plan (Martin, 23:10)

- Martin chose a new map page (web, Leaflet/MapLibre) built from his WIP design (tasks/051-design/*.png; Figma access Sunday). Streamlit stays as fallback. Tonight only the parts any design needs.
- Demo may show 1–2 example high/medium ships (proof of concept). Martin 23:20: no on-screen tag; explained in the presentation. Data keeps `example: true` so counts and slide numbers never include them.
- Raw scene data may be deleted once results are saved (Martin's rule); results never.
- Running Codex: 050 scene scan (plan + runner that deletes raw after results), 051 ships.json view model, 052 offline satellite basemap. After 051 merges: bare map page reading ships.json. Claude: merge only, 60-min wakeups; full inspection after the Claude 5h reset (~03:00).
- Next for Claude: read 050 plan.json, start `hk job` scan on top scenes; A5000 xView3/hybrid on the scanned scenes.

## Merged at 21:05 (all pushed; main = f99ffc8)

- 045 classifier v2: test 1032 chips (cargo/tanker/other). Balanced accuracy 0.568 vs baseline 0.333; macro-F1 0.471 vs 0.285, so the gate passed. Plain accuracy is 0.580, below always-cargo at 0.745, and tanker precision is 0.30. The Black Sea domain shift is unmeasured. Not yet run on the scenes: `python -m maris.shiptype --scene <A1F4|0FF7>`, then look at the app; label it "probable type (experimental)".
- 025 fix: forced reruns move stale demo caches aside and regenerate them.
- 042 fix: ingest write failure fixed, per-scene status shown, exception chain printed.
- Codex app session work (Martin ran it 20:08–20:43 directly in trunk; reviewed and merged by Claude via branch codex-app-inspect-044, make check green): honest AIS captions for no reception, a "no alert drafted" state, OSM/EMODnet route credits in the app, a summary fallback when the cached scene is unreadable, and tasks/044-ais-coverage.inspect.md, 045-classifier-v2.inspect.md and 046-evening-handover.md (046 is an empty stub). Backup of the raw edits: git stash@{0}.
- The 0FF7 app failed to open because of my leftover diagnostics (no-tnr.*, grd-before-noise-guard.*). They are now moved to runs/<0FF7>/experiments-recal-20261128/. Not yet re-checked in the app.

## Done and verified tonight

- 043 real routes (merged 4671342): 15 OSM pipeline segments (TurkStream, Blue Stream, CPC, Kuban–Crimea), extents plausible; cables stay one placeholder (Balchik–Poti) — no allowed source has cable routes in the AOI. Context rebuilt, risk rerun. TODO: OSM/EMODnet attribution line in the app.
- 044 AIS coverage (merged 65872a9): 0FF7 101 dark → 101 `no_ais_coverage` LOW (0 AIS reports that day: logger started 27 Nov); A1F4 unchanged (4 matched, 1 unmatched_radar, all LOW). Own-log export: 4 offshore gaps, 13 loiters near infrastructure; gap MMSI 304667000 (22:43 → 14:30) verified in sqlite. Gaps are our reception gaps, not proof of switch-off — say so in the pitch.
- xView3 validation: 6 scenes (most labels) downloaded, SHA1-checked, extracted, ingested (data/train/xview3/<id>/, metadata.json product names from ESA_xView3_sceneName_mapping.csv). validation.txt signed links expire **Sun 00:12 Sofia**; 44 more scenes available until then (~1.4 GB each, `aria2c --input-file`, see pick6.aria2 pattern).
- Labels: the two returned files (Burgas a01, shelf a06) are **the empty template** (0 features, identical schema) — edits never saved. Martin was given the fix text (attribute table check → Edit → Save → zip from the same folder, or Features To JSON). New areas a07 (Danube-mouth anchorage, ~45 detections) and a08 (off Constanța) uploaded in VV/VH parts; READ ME doc not yet updated for them. Returned files go to labels/incoming/, then `python -m maris.evaluate --incoming labels/incoming`.
- Classifier v1 (041): 0.599 vs always-cargo 0.882 → not used.

## Next, in order

1. Look at the app on both scenes (0FF7 should open now; Unverified wording; route credits). Run shiptype on both scenes, then look again.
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

## Sun 12:50 (main 8bb7926)

- Demo = new map page (web/, Figma design, 7 steps): `MARIS_DATA=$PWD/data .venv/bin/python scripts/serve_web.py --port 8700` → http://localhost:8700. Streamlit app is the fallback.
- Demo scene 5C77 (S1D 29 Nov 04:13 UTC): 26 ships, 18 AIS-matched, 1 dark, 2 high / 16 medium / 8 low. Highs: matched ships 0.1 and 0.6 km from the Caucasus Cable System at 0.5 and 1.7 kn.
- Real cables (055): 6 TeleGeography systems (CC BY-NC-SA 3.0, schematic); placeholder gone.
- Labels (team, QGIS): A1F4 a01 = 6, 0FF7 a07 = 53 (+ a08 = 6). 0FF7, 55 ships, 50 m match: CFAR P 0.61 R 0.62; YOLO-ft P 0.58 R 0.53; xView3 r34 single model R 0.20. A1F4: CFAR 0/5 because offsets are 52–82 m (just over 50 m). 100 m variant not run (founder's call). Outputs in dist/eval-0ff7-v2 and dist/eval-a1f4-v2.
- Scan (050): 4 extra 28 Nov evening scenes; nothing better than 5C77 (Novorossiysk mediums = CPC terminal, no AIS coverage). dist/scan/results.md.
- Video: founder records it after the freeze with `scripts/record_demo.sh <scene> --captions --out dist/video/…` (web mode by default).
