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

## Running at handover (Sat 14:10)

- Codex blocked until 15:53 (accounts 1 and 3 at 100% of the 5h window; account 2 shows 0% but codex-lb refuses it: 'No account selected … rate limit'). Queue at 15:53, in order: respawn fix 004 (VV zeros around the Danube mouth on 0FF7; WIP 4ae53df), fix 006 (CFAR absolute floor/dual-pol; WIP e2533da), then implement 032 (xView3 as detector + A5000 ensemble).
- Detector evidence (tasks/006-cfar.inspect.md): A1F4 all three find the same 5 ships; 0FF7 CFAR 169 / xView3 53 / fine-tuned YOLO 4,340. Lead candidate xView3; decision on the team's labels.
- A5000: WireGuard /etc/wireguard/maris-a5000.conf (wg-quick up maris-a5000, not enabled at boot); `ssh a5000` = gorobg@192.168.1.75, key ~/.ssh/id_ed25519_a5000; 2× RTX A5000 but ~18 GB each held by user andrey's llama server (ask before expecting full GPUs); ~/maris has venv (torch 2.9.1+cu128, uv in ~/maris/bin), 15 GB disk free; upload ~57 MB/s.
- Demo app on A1F4 passes all 5 steps (resolution fix merged); 0FF7 full rehearsal via maris.run passed all 8 steps.
- Jobs: ais, sunday-batch (watch from 2026-11-29T00:00Z, min-sea 0.15, alerts step included).
- Figma: new page 'Redesign — editorial' (3 screens + style notes) in file 6s6wFmGhYMv5XPhBWp6TbD.
- git stash@{0}: someone's cfar.py docstring edit, kept for its owner.

## Next, in order

1. 15:53: respawn 004, 006; then 032. Re-run CFAR/xView3/YOLO comparisons after 004.
2. Labels from the team → labelkit collect → accuracy for each detector (same areas).
3. 18:00 gate status to the founder.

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

## Agenda (paused 15:15 at the founder's request: design brief first, Claude usage ~90%)

1. 004 merge was in flight (calibration fix: VV noise over-subtraction). Then recalibrate 0FF7: `cd ../Maris-wt/004-grd-lab && MARIS_DATA=$PWD/../Maris/data ../Maris/scripts/hk job start grd-recal-20261124 --mem 12G --env CDSE_S3_ACCESS_KEY,CDSE_S3_SECRET_KEY -- sh ../Maris/.hk/scratch/004-grd-lab/recalibrate.sh ../Maris/.venv/bin/python`, then `maris.run --scene …0FF7 --force preprocess`.
2. 006 merged (CFAR −15 dB floor + VH agreement: 0FF7 169 → 10, A1F4 5/5). Rerun comparisons after step 1.
3. Codex implement 032 running (xView3 detector + hybrid CFAR→xView3 + A5000 script).
4. Labels from the team → labelkit collect → accuracy per detector.

- D4 answered 28 Nov 17:05: push allowed (no Claude attribution). Pushed main e102998; use `hk merge --push` from now on. Backup ref of the pre-reword main: branch backup-before-reword.

## Agenda from Sat 18:50 (Claude usage low; Codex does the work, Claude verifies)

Running: Codex 042 fix (ingest "Write failed" on real xView3 scenes; then run ingest + benchmark commands it gives), 043 fix (real OSM pipelines via maps.mail.ru mirror; cables stay placeholder), 044 (no "dark" without AIS coverage + gaps/loiter from own AIS log), 045 (classifier v2, gated on beating majority baseline 0.882). xv3-ingest2 failed (Write failed) → 042 fix.

Claude must verify before merge (do not trust Codex receipts alone):
1. 043 DONE 19:05: merged+pushed 4671342; real OSM pipelines (15 segs, plausible extents), context rebuilt, risk rerun: A1F4 5 low, nearest real TurkStream ~101 km; 0FF7 101 medium, nearest placeholder Balchik–Poti cable. TODO: OSM/EMODnet attribution line in the app.
2. 044 DONE 19:20: merged+pushed 65872a9; both scenes refreshed (0FF7 101 no_ais_coverage LOW; A1F4 4 matched + 1 unmatched LOW). Gap MMSI 304667000 verified in sqlite. TODO: look at the app on 0FF7 myself for "Unverified" wording. Codex fix 025 running: forced reruns leave stale demo caches (I moved them to app-cache-before-044-* and re-prepared by hand).
3. 045: metrics.json baseline vs model (balanced acc, macro-F1), gate result; run the A5000 command it gives; shiptype unchanged if gate fails.
4. xv3-benchmark: read dist/benchmark/xview3.md; check counts per scene match validation.csv; note xView3 models trained on xView3 (not independent).
5. Labels: teammates' returns were the empty template (0 features). Await re-sends of a01/a06 plus new a07 (Danube mouth anchorage, ~45 dark) and a08 (off Constanța) in Drive "Returned labels" (connector now sees user files).
6. Sunday: sunday-batch/sunday-a5000 auto; golden scene by 10:00, re-record video by 12:00.
