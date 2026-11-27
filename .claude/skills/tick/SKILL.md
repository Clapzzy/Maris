---
name: tick
description: One pass of the hackathon command-center loop. Run by /loop (e.g. `/loop /tick` or `/loop 20m /tick`); checks sessions, jobs and deadlines, starts the next work, and picks the next wake-up.
---

# One tick

Keep it cheap: one `hk status`, then act only on what changed. Never read Codex logs or code.

1. `scripts/hk status`.
2. **Finished sessions** (a `last` line you have not handled; background notifications usually brought you here already): `hk result ID`, then
   - green and no questions → `hk check TASK`; risk trigger (matching, risk score, accuracy numbers, anything on a slide) and before Sat 18:00 → `hk spawn review TASK` in the background; otherwise `hk merge TASK` and, if it changes pipeline output, `/inspect`;
   - a question → answer it in the task file if it is yours, batch it for the founder if not, then spawn a fresh session;
   - failed, stalled or no-quota → read the last 15 lines of its result, re-spawn with a sharper task or fewer increments.
3. **Jobs.** A `DEAD` job that should run: tail it, restart it once with the same command. Dead twice in an hour → `PushNotification` to the founder with the last error line. A log older than 15 minutes on a job that should be writing (the AIS logger) counts as dead.
4. **Lab.** If lab jobs are running: `hk lab ps`. Remember the lab keeps a server alive only 8 hours after the last activity; your `lab ps` counts as activity only if it reaches the server (if `ps` fails with 503/404 the server is gone: tell the founder to restart the Large server).
5. **Deadlines.** If a fixed point is within 60 or within 15 minutes and you have not said so yet, `PushNotification` with the one-line state and your recommendation (e.g. "18:00 checkpoint in 15 min: detection+match run on S1D_0610, alerts not merged; recommend dropping drift now").
6. **Idle capacity.** If fewer than 4 sessions run and a ready task's area does not overlap a running one, spawn it in the background. Codex usage is not the constraint; overlapping areas are.
7. **Next wake-up** (dynamic `/loop` only; pass the same prompt back):
   - a fixed point within 60 minutes, or work you are waiting on that will not notify you: 600 s;
   - normal working hours: 1200–1800 s;
   - night with only training or downloads running: 2700–3600 s;
   - nothing running and nothing ready: stop the loop and tell the founder in one line what you need.
   Mark the tick `noop` when nothing changed.

Never mark a tick as progress unless you changed something (spawned, merged, restarted, notified, wrote a task or inspection).
