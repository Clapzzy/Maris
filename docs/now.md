# Now (handover, Sat 28 Nov 01:00)

The live state the command center needs beyond `hk status` and the task files. Update it at each gate; delete what is no longer true.

## Links

- Team plan (Claude Doc, shared with the team): https://claude.ai/artifact/TccQc92GrA9REVAiXBu92g — gates, modules, file contracts, per-person schedule, AI queue, A5000 plan, decisions D1–D4, risks.
- Drive folder "Maris – CASSINI Hackathon 2026": build plan, task tracker, team hub.
- GitHub: git@github.com:Clapzzy/Maris.git (only the kit is pushed; everything since is local until D4 is answered).

## Machine

- Everything runs on this PC; Martin SSHes in from a laptop. Claude runs inside `tmux` session `maris`. Background spawns die with Claude unless started detached (see docs/hq.md step 2).
- `.env` has: AISSTREAM_KEY, LAB_TOKEN, SH_CLIENT_ID, SH_CLIENT_SECRET, CDSE_S3_ACCESS_KEY, CDSE_S3_SECRET_KEY, GFW_TOKEN. All five services were checked working on 27 Nov 23:50.
- Lab (Raya's CDSE account, Large): 4 CPU, 16 GB, no GPU, 132 GB scratch; see docs/lab.md. S3 keys are NOT on the lab (Martin has not decided whether to copy his keys to Raya's server); GRDs download on this PC (46 GB free).

## Running at handover

- Job `ais` (AIS logger, since 27 Nov 23:40), ~138 ships/hour. Must never stop.
- Job `grd-dev` (started 00:52, `--env CDSE_S3_ACCESS_KEY,CDSE_S3_SECRET_KEY`; `hk job start` takes `--env`, not `--secrets`): re-download + calibrate …040437…0FF7 with thermal-noise removal. The old outputs were kept as `no-tnr.sigma0.tif`, `no-tnr.grd.png` and `no-tnr.grd.summary.json` in the same run dir. Then inspect grd.png (tasks/004-grd-lab.inspect.md).
- Codex `fix 021` (detached): merge main, resolve the maris/grd.py conflict and keep 004's thermal-noise removal. Then check, merge, migrate.
- Codex `fix 010` (detached): 4 majors and 2 minors from Astra review 1127T225113-8bde17. Then check, merge (review already done).
- Codex `implement 022` (detached): research on CASSINI winners → docs/research/cassini-winners.md (the founder asked at 00:55).
- Codex `implement 013` (detached): accuracy module.
- pipe-grd failed only on scene-id naming (`acquisition_time disagrees`), which 021 fixes; rerun after the migration.

## Next, in order

1. When 021 merges: run `python -m maris.scene_id --migrate`, then preprocess → detect (cfar) → ais_lookup → match on both dev scenes; inspect (/inspect). The dev scenes have no own AIS (recording began 23:40), so matching will show everything dark: that is expected, not a bug.
2. Spawn `fix 003` with tasks/003-sh-fetch.inspect.md: Sentinel Hub has the data (Catalog API shows it under an id ending `_8B94_CO`), our Process request returns all no-data. Rerun job sh-dev2's command after the fix; quicklook must show the Varna–Balchik coast.
3. Remaining tasks: 011 alerts, 013 accuracy, 014 YOLO kit (needs a probe on dataset links), 015 labelling round trip (needs D2), 017 ignore list, 018 batch runner, 020 demo mode. Task files for 011, 014, 015, 017, 018, 020 are not written yet.
4. 009 increment 3 (EEZ download from geo.vliz.be) was approved in principle; respawn it with that host named.

## Scenes

- data/scenes.json: 107 S1 IW GRDH scenes over the AOI, 20–27 Nov; passes about 05:40 and 17:40 Sofia daily.
- Predicted from the 6-day S1C/S1D repeat (not checked against ESA's acquisition plan): **Sat 28 ~06:20 Sofia, track 109, BG/RO coast = golden-scene candidate** (inside AIS); Sun 29 ~06:10 track 36 (covers Varna–Balchik 98%) and ~05:20 Poti. Rerun `python -m maris.scenes --start 2026-11-28 --end 2026-11-29` after ~09:00 to see what landed.
- Dev scenes: Tue 24 15:59 S1C (…155932…BA35) covers the Varna–Balchik box 100%; Tue 24 04:04 S1D (…040437…0FF7) full GRD.

## Open decisions (Martin; recommendations in the plan doc)

- D1 detector decision at Sat 20:00 instead of 12:00 (CFAR first). D2 Label Studio. D3 golden scene by the data scouts by 09:00. D4 auto-push to GitHub.
- Copy S3 keys to the lab or keep GRD downloads on the PC.

## Learned tonight (do not relearn)

- aisstream's websocket handshake takes 13–25 s: open timeout is 60 s.
- CDSE JupyterHub: the server URL keeps a literal `@`; `/api/kernels` is reset by CDSE, so `hk lab` uses `/api/sessions`.
- GFW: Cloudflare blocks Python's default User-Agent (403, error 1010); GFW v3 has SAR only as density grids, not per ship.
- Sentinel Hub free tier rate-limits (429) after ~7 quick requests; one 8109×7793 box costs ~16 requests and ~250 processing units. Never pick a test box without checking scene footprint coverage first.
- Task branches: answer a stopped session by editing the task file on main and resetting its branch to main (`git -C ../Maris-wt/NNN-* reset --hard main`) when the branch holds only task-file notes; otherwise the branch sync conflicts.
- `hk spawn probe` only answers a task file's Questions section; research that writes a file needs `implement`. `hk job start` passes secrets with `--env`.
