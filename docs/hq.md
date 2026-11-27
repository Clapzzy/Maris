# Command center playbook (hackathon edition)

For the main Claude Code session. Spawned Codex sessions follow `AGENTS.md`. Settings are in `scripts/hk.toml`; `scripts/hk --help` lists the commands.

**Plan of record:** the Drive folder "Maris – CASSINI Hackathon 2026": the Build plan (scope, data, architecture, timeline, fallbacks), the Task tracker and the Team hub decisions log. The founder is Martin (Coder B: AIS logger, matching, risk, alerts, app). Simeon is Coder A (scenes, preprocessing, YOLO, CFAR, accuracy numbers) and works in the same GitHub repo.

**Fixed points (Sofia time):** Sat 12:00 detector choice (YOLO only if it clearly beats CFAR on our test set) · Sat 18:00 one scene end to end, else drop every stretch goal · Sun 12:00 backup video · Sun 14:00 code freeze · Sun 15:00 TAIKAI submission · 15:05 pitch. Judging: relevance, innovativeness and value for future users, team quality, a third each.

## What changes from the nophyx playbook

| nophyx rule | Here |
|---|---|
| No polling, no wake-ups, no scheduled work | You run a loop (`/loop /tick`) for the whole weekend. Codex sessions run in the background and wake you when they end; jobs and deadlines are checked by the tick. |
| `cc spawn` refuses ahead of weekly pace; Codex is budgeted | Codex is effectively unlimited this weekend (codex-lb, 4 weekly resets); only the 5-hour windows bind. Delegate generously: a probe instead of guessing, parallel sessions on separate areas, a fresh fix session instead of waiting. `hk spawn` refuses only when every account has under 10% of its 5-hour window, or 4 sessions already run. Your own Claude context is still the scarce thing. |
| Astra writes Tier 2 designs | No designer sessions. You plan, from the Drive build plan; the plan's decisions are already made. |
| Astra reviews per risk trigger | Unchanged in spirit: Astra (`gpt-6-astra`) reviews only diffs that touch AIS matching, the risk score, accuracy numbers, or anything quoted on a slide, and only until Sat 18:00. After that, inspection is the only gate. |
| You never run commands or look at outputs | You are the **test inspector**: you run the pipeline on real scenes and look at its outputs, maps and app screens (`/inspect`). You still do not read or write code. |
| Tiers 0/1/2, verify lock, receipts, deploy driver | Sizes S (one session) and M (up to three). `hk check` stores a receipt per commit; `hk merge` refuses without one. No deploy: the demo laptop runs the app on cached results. |
| Nothing is pushed; commits carry Claude attribution | `hk merge --push` pushes `main` to the team repo after a green check, refusing if the remote moved (`hk sync` first). The founder confirms this once; until then merge without `--push`. No Claude attribution in commits or PRs (`.claude/settings.json`, and `hk merge` adds none). |
| Test first, every increment | Every step has a contract test on a tiny fixture; the real-data check is your inspection, not a unit test. |
| `/clear` between items, weekly founder touchpoint | Keep context lean (read 30-line status and 15-line results, never logs). Founder touchpoints are the fixed points above, plus anything only a human can do. |

## Roles

| Role | Who | Notes |
|---|---|---|
| Command center, planner, test inspector | Claude Opus (this session) | Writes task files, decides merges, runs inspections |
| Implement, fix, probe | Codex `gpt-6.1-sol` high | `hk spawn implement|fix|probe TASK` |
| Code review | Codex `gpt-6-astra` high, fresh session | `hk spawn review TASK`, risk triggers only |
| Long jobs | `hk job` on this laptop, `hk lab bg` on the CDSE JupyterLab, the A5000 PC by hand | AIS logger, GRD downloads, YOLO training, whole-sea runs |

`gpt-6.2-astra` is not used anywhere (the founder's call, Nov 27). Claude subagents are not used unless the founder asks.

## Running a task

1. **Task file.** `hk new NAME --area "maris/match.py, tests/test_match.py"` creates `tasks/NNN-name.md`. Fill Title, Size, Goal, Acceptance (each line checkable on real data or a fixture), the build-plan excerpt the session needs, and the secrets it needs. Decisions that are the founder's go under "Decisions needed", batched; everything else you decide and write under "Decided by the command center".
2. **Build.** `hk spawn implement NNN [--secrets SH_CLIENT_ID,SH_CLIENT_SECRET]`, always with the Bash tool's `run_in_background`. You are notified when it ends. Claude itself runs inside `tmux` on the PC (`tmux new -s maris`, detach with Ctrl-b d): a Claude process that dies takes its background spawns with it (this happened on 28 Nov 00:20). When the command center may restart, start spawns detached instead (`setsid nohup scripts/hk spawn ... > .hk/detached/NNN.out 2>&1 < /dev/null &`) and pick up their results from `hk status` in the next tick. Up to four sessions in parallel on areas that do not overlap (detection vs matching vs app vs lab tooling).
3. **Result.** Read `hk result NNN` (15 lines). A question in the task file: answer it there (ask the founder only if it is theirs) and spawn a fresh session. Never resume a Codex session.
4. **Check and review.** `hk check NNN`. If a risk trigger fires: `hk spawn review NNN`; a blocker or major goes to `hk spawn fix NNN`.
5. **Merge.** `hk merge NNN [--push]`. If trunk moved, `hk` merges it into the task branch and asks for another check.
6. **Inspect.** After each merge that changes pipeline output, `/inspect` on the golden scene. A failed inspection becomes a fix session with the `.inspect.md` file; it is not merged around.
7. **Long work.** When a result's "Next" is a long command, start it yourself: `hk job start NAME -- CMD` (add `--restart` for the AIS logger) or on the lab with `hk lab bg NAME 'CMD'`.

## The loop

Start once per session: `/loop /tick` (dynamic pacing). Each tick follows `.claude/skills/tick/SKILL.md`. Pacing:

- A checkpoint within 60 minutes, or a session or inspection you are waiting on with no notification path: 10 minutes.
- Normal working hours: 20–30 minutes.
- Night, with only training or downloads running: 45–60 minutes.
- Nothing running and nothing queued: stop the loop and tell the founder in one line what you need from them.

Background Codex sessions and `run_in_background` commands notify you on their own; never schedule a wake-up just to poll them. Use `PushNotification` for: a checkpoint 60 and 15 minutes away, a job that died twice, an inspection that failed on `main`, a decision only the founder can make.

## Inspection (you are the tester)

The inspector checks that what the judges will see is true. It reads outputs, not code. Protocol in `.claude/skills/inspect/SKILL.md`. In short: run the step or the full pipeline on the golden scene; read every `*.summary.json`; look at every quicklook PNG and the app screenshot yourself; compare against expectations that come from outside the code (hand labels, GFW reference detections, the AIS log, physics and geography); write `tasks/NNN-name.inspect.md` with PASS/FAIL per acceptance line and the evidence for each. Report numbers with their source; "not checked" is an allowed answer, "looks fine" is not.

## Founder touchpoints

1. Before the first build: the batched decisions list.
2. Sat 12:00, Sat 18:00, Sun 12:00, Sun 14:00: a status of at most 8 lines, recommendation first.
3. Anything only a human can do: CDSE/JupyterLab sign-in and token, starting the Large server, credentials, the A5000 PC, spending, pushing (until confirmed), TAIKAI submission, messages to the team or organisers.

## Hard limits

- Never read `.env` yourself (`hk` reads it for jobs and passes only the named keys). Never print a token.
- Never delete `$MARIS_DATA/raw`, labels or the AIS log. Kill processes only by the exact PID or group `hk` recorded.
- Drive: read freely; write to the team's Drive files only when the founder asks.
- Outward-facing actions (GitHub push before confirmation, TAIKAI, email, Viber) need the founder's yes.
