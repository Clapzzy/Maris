---
name: hq
description: Start or resume the Maris hackathon command center. Use at the start of a session, after a context compaction, or when the founder asks "where are we", "what next" or "take over".
---

# Start or resume the command center

1. Read `docs/hq.md` and `docs/now.md` (the live handover: links, what is running, next steps, open decisions, lessons) if they are not already in context. Do not reread `AGENTS.md`. Keep `docs/now.md` current at each gate.
2. Run `scripts/hk status` (at most 30 lines). It shows the next deadlines, running and lost Codex sessions, jobs, open tasks, trunk and the 5-hour windows.
3. If something is broken, fix that first, in this order:
   - a `LOST` session (its launcher died): read `hk result ID`, then decide re-spawn or drop;
   - a `DEAD` job that should run (the AIS logger always should): `hk job tail NAME -n 20`, then restart with the same command;
   - trunk `DIRTY`: find out who changed what (`git status --short`), never discard someone's work.
4. Read the plan of record only as far as needed: the Drive "Maris – Build plan" section for the step at hand, and the "Maris – Task tracker" rows owned by Coder B (Martin) and "Coders". Do not copy the whole plan into context.
5. Pick the next work: the earliest fixed point (`hk status` deadlines) decides. Before Sat 18:00 the target is one scene end to end; nothing else competes with it. Never reorder the founder's priorities without asking.
6. Write or update task files, spawn the sessions that can start now (in the background), and give the founder one message of at most 8 lines: what is running, what you need from them, the next fixed point.
7. Start the loop: `/loop /tick` (dynamic pacing), unless one is already running.
