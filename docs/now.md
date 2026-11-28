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

## Running at handover (Sat 11:00)

- Command center died 01:15–10:40: OOM. `detect` on the full …0FF7 GRD read whole bands (11 GB RSS); the jobs were in Claude's tmux scope and systemd stopped the whole scope. The AIS logger survived. Until 023 merges, start every job and spawn under `systemd-run --user --scope -p MemoryMax=9G` and run only one full-scene step at a time.
- Job `ais`: fine, ~125 ships/hour.
- Job `grd-gold` (scope maris-grd-gold, 9G cap): GRD + calibration of the test scene **S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4** (calibrated; job pipe-a1f4 running). It is mostly inland Bulgaria: sea only in a Burgas Bay corner and at the 28.0 E edge near Varna; 23 AIS ships ±15 min inside the footprint. No Saturday pass covers the western Black Sea. **Demo golden scene candidate: Sun 29 ~04:12 UTC S1D, Varna–Balchik 100%** (S1C 23 Nov 04:12 track + 6 days; predicted, not checked against ESA's plan); expect it on CDSE ~09:00–10:00 Sofia; the pipeline must be one command by then. …2931 was a mistake: inland Romania, no sea; its sigma0 (4.8 GB) can be deleted with the founder’s ok.
- Codex detached: `implement 023` (hk job scopes), `fix 006` (tiled CFAR, under 3 GB), `fix 003` (SH no-data), `fix 013` (accuracy split major).
- Context layers built (`maris.context --build`): cables 1, pipelines 2, ports 8, ignore 1, eez 0, zones 0 (placeholders).
- data/scenes.json is now 28–29 Nov; the 20–27 Nov list is kept as data/scenes.2026-11-27.json.
- …BA35 (SH fetch) is all no-data (preprocess valid_pixels=0) until 003 is fixed.

## Next, in order

1. When 006 merges: pipeline on the golden scene (preprocess → detect cfar → ais_lookup → match → risk), one step at a time, capped; then /inspect. Same for …0FF7.
2. Write task files for 011 alerts, 014 YOLO kit, 015 labelling (needs D2), 017 ignore list, 018 batch runner, 020 demo mode; respawn 009 increment 3 (EEZ).
3. For the founder: SheerSea (11th, Italy) is prior art for SAR+AIS; position on cable/pipeline prioritisation. 12th pitch length and video/repo requirements not verified.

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
- systemd stops a whole scope on OOM: a job started from Claude's shell lives in tmux's scope; cap jobs in their own scope.
