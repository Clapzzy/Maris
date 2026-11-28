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

## Running at handover (Sat 12:50)

- End to end on S1C_…_A1F4 via `python -m maris.run`: CFAR 5 ships (split responses merged), 4 matched, 1 unmatched radar, 59 AIS not_observable (ports), risk all LOW, 0 alerts. Demo app runs all 5 steps (job demo-app on :8599; screenshots .hk/scratch/demo_step*.png); presentation fix 028 running (black overlay, zoom, step-5 counts, rounding, chip size, no blue/cyan).
- Job `sunday-batch`: `maris.run --watch --since 2026-11-29T00:00Z --every 600 --min-sea 0.15` (restarted 12:35 on main 148dc14 with the alerts step). Expected scene: Sun ~04:12 UTC S1D Varna–Balchik.
- Codex: fix 028 (demo look), implement 031 (xView3 trial; founder said try it before YOLO). Job yolo-ft-prepare (LS-SSDD VV 8-bit subset; train next with .hk/scratch/030-yolo-finetune/train-yolo.sh).
- Label kit in Drive "Maris – CASSINI Hackathon 2026/Labelling kit (ArcGIS Pro)" with READ ME doc and "Returned labels" folder (https://drive.google.com/drive/folders/1g8x6zAb7XhM6K-ZWeDVkVh8VOkV9Gr7A).
- git stash@{0}: someone's uncommitted cfar.py docstring removal (12:01), kept for its owner.
- Disk: 105 GB free after cache cleanup.

## Next, in order

1. 028 lands → re-screenshot the demo; then rehearse `maris.run` on …0FF7 end to end.
2. yolo-ft-prepare done → start train-yolo.sh (GPU job). 031 done → xView3 GPU run on A1F4 and 0FF7 → compare with CFAR.
3. Labels returned → `maris.labelkit collect` → `maris.accuracy` for CFAR, YOLO, xView3 (same areas).
4. 18:00 gate: one scene end to end (met at pipeline level on A1F4; app polish pending).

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
