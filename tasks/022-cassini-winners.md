# 022-cassini-winners

**Title.** Research: what winning CASSINI Hackathon projects have in common
**Size.** S
**Status.** merged f1cdcbfd
**Area.** docs/research/cassini-winners.md
**Secrets.** none

## Goal

Maris pitches on Sun 29 Nov 15:05 at the 12th CASSINI Hackathon (maritime challenge; our project detects ships in Sentinel-1 SAR, matches them to AIS and flags "dark" vessels with a risk score). Judging is a third each: relevance, innovativeness and value for future users, team quality. Find out what past CASSINI winners (hackathons 1–11, national and final/EU-level winners, plus CASSINI Mentoring/Prizes follow-ups where visible) did, and turn it into concrete advice for our demo, pitch and submission.

## Acceptance

- `docs/research/cassini-winners.md` lists at least 12 past winning projects, each with: edition, country/location, challenge, project name, one-line idea, Copernicus/Galileo data used, and a source URL. Mark anything not confirmed by a source as "not checked".
- Separate list of maritime / SAR / AIS / fisheries / illegal-activity winners from any edition, with what made them stand out (where a source says so).
- A "common patterns" section: 6–10 patterns, each backed by at least two of the listed projects (name them). Cover: problem framing, named end user / customer, business model, demo form (live app vs video vs prototype), use of EU space data (Copernicus + Galileo/EGNSS), team presentation, follow-up (did they get CASSINI prizes, incubation, funding).
- What the official rules / judging guidelines / TAIKAI submission page say a submission must contain (pitch length, video, deck, repo), with URLs.
- A "for Maris" section of at most 10 bullets: concrete changes to our pitch, demo or submission, ranked by expected effect on the three judging criteria. No code changes.
- Every claim has a URL; nothing invented. If a site blocks automated fetching, say so and move on.

## From the build plan

Sources to try first: cassini.eu (hackathons pages, winners announcements, "CASSINI Hackathon results"), euspa.europa.eu news, taikai.network (CASSINI hackathon pages and past project submissions), LinkedIn/press posts of winning teams, GitHub repos of winners.

## Decided by the command center

- Research only; write just the one markdown file. Use a normal browser-like User-Agent if a site refuses the default one.
- Do not contact anyone, sign in anywhere, or post anything.

## Approach

1. Research official CASSINI/EUSPA winner announcements and public TAIKAI rules/submissions; record URLs and unverified fields explicitly.
2. In one increment, write `docs/research/cassini-winners.md`: at least 12 winners, maritime shortlist, 6–10 evidenced patterns, submission requirements and ranked Maris advice.
3. Check every acceptance line against the brief, run `make check`, and record the result and any source-access limits here. No code or test changes.

## Receipts

- 2026-11-28: Created `docs/research/cassini-winners.md` with 25 winning projects spanning editions 1–11, 10 maritime/SAR/fisheries/illegal-activity shortlist entries, a separate Maritime Prize comparison, eight patterns, follow-up receipts, submission guidance and eight ranked Maris recommendations. Each winner has location, challenge/theme, idea, data details or explicit `not checked`, and linked sources.
- Acceptance audit: 25 winner rows; eight pattern rows, each naming at least two listed projects; eight Maris bullets; no undefined Markdown reference links. Exact challenge tracks not established by sources are explicitly `not checked`.
- `git diff --check` — exit 0 before final task-record update.
- `make check` — exit 0; compileall succeeded; **385 passed, 928 warnings in 14.41s**. No code or tests added or changed.
- Used web search and direct public fetches. Official winner announcements, EUSPA follow-ups, the 12th participant playbook and the organisers' 11th/12th guide anchor the report. Browser-like User-Agent resolved a Copernicus PDF fetch refusal. TAIKAI's rules body/form fields remained absent from public fetched text; those details are marked `not checked`. Source snapshots/downloads remain in the assigned scratch directory.

## Deviations

- None. Only the research deliverable and this required task record changed in the worktree; no code, tests, dependencies, shared data, commits or external postings changed.

## Questions

- No blocking research questions. Handoff verification: what are the current local pitch duration and mandatory TAIKAI video/deck/repository upload fields? Recommended answer: use the team's existing local schedule and submission access to verify them; do not substitute historical two-/three-minute pitches or the homepage-linked 7th–10th rule PDF for confirmed 12th requirements. The deliverable marks these limitations `not checked`.

## Next

- Implementation complete; stop after the single green increment.
- Exact command for command-center review: `cat docs/research/cassini-winners.md`.
- Before submission, apply the ranked pitch/demo recommendations and verify the open submission fields through existing team access. No additional implementation or background job is needed.
