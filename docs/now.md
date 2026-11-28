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

## Running at handover (Sat 11:50)

- Merged today: 023 job scopes, 013 accuracy fix, 006 tiled CFAR, 003 SH fix, 005 AOI clip, 025 batch runner (`python -m maris.run`), 027 alerts, 009 EEZ (6 states), 028 demo mode. Context rebuilt (eez 6).
- First full pipeline run on …A1F4 (pipe-a1f4): works, but CFAR precision is bad (~4 real ships in 24 sampled chips; 144 detections in 139 km² sea). See tasks/006-cfar.inspect.md. YOLO trial ran on GPU (job yolo-trial, .venv-yolo in the 024 worktree): 3/4 AIS ships, but 17/20 detections on land (no sea mask).
- Codex running: fix 006 (CFAR false alarms), fix 024 (YOLO sea mask + VH), fix 026 (label collect majors), implement 029 (ignore list).
- Label kit zips: dist/labelkit/<scene>/<short>_aNN.zip. A1F4: 3 areas of 10 km ready (checked a01 visually). 0FF7: job kit-0ff7 cutting 6 areas of 25 km. Team labels in ArcGIS Pro; returned files go to `python -m maris.labelkit collect` (after fix 026).
- Job `ais` fine. Nophyx cleanup done (72 GB free).
- Monitor-driven loop: a Monitor wakes the command center when any `last`/`job` line changes.

## Next, in order

1. Fix 006 lands → rerun detect→match→risk→alerts on A1F4 via `python -m maris.run --scene … --force detect`; inspect chips again; then app_data --prepare and look at the demo (028).
2. Fix 024 lands → GPU rerun of YOLO with sea mask on A1F4 and 0FF7.
3. Tonight: start `python -m maris.run --watch --since 2026-11-29T00:00Z --every 600` as job sunday-batch (needs the founder's ok on the Sunday golden scene).
4. Founder open: xView3 trial yes/no; system cache cleanup; Sunday scene; D4 push.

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
