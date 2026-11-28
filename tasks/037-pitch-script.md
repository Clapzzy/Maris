# 037-pitch-script

**Title.** Draft 3-minute pitch script and slide outline
**Size.** S
**Status.** merged 9ebdc9ca
**Area.** docs/pitch.md
**Secrets.** none

## Goal
Pitch Sun 29 Nov 15:05, about 3 minutes (2-minute cut too). Judging: relevance, innovation/value for future users, team quality, a third each. Use docs/research/cassini-winners.md (its "For Maris" section), the real results in tasks/*.inspect.md and docs/now.md, and the demo flow in docs/demo.md.

## Acceptance
- docs/pitch.md: a timed script (0:00–3:00) in plain spoken English, opening on one decision ("a Black Sea analyst choosing which vessel near a cable to review first"), the live demo walkthrough (5 steps) with what to say on each, the numbers we can defend with their source, prior art in one sentence (SheerSea, CASSINI 11; Sun et al. 2023 CFAR+ML), who would pay and a pilot ask, team roles (placeholders for names), and a closing line.
- A 2-minute cut (what to drop).
- A slide outline (max 7 slides, one line of content each).
- A "questions judges may ask" list with honest short answers (accuracy, false alarms, AIS coverage, why not just GFW, legal use of alerts).
- Every number marked with its source file, or "to fill after labels". No code changes.

## Approach
1. Draft the timed spoken script, five cached-demo actions, fallback wording and a source ledger in docs/pitch.md; distinguish historical comparisons from held-out accuracy.
2. Add the timed two-minute cut and at most seven one-line slides, preserving the decision, evidence, buyer, team and ask.
3. Add honest judge answers and finish the rehearsal/evidence checks; update this handoff and stop.
4. Each increment: read-only checks using existing tiny tests/fixtures/app/demo.json and tests/fixtures/accuracy/hand.json, task-specified timing/stages and hand-counted evidence; run make check.
5. Keep all implementation edits in docs/pitch.md; no new code, dependencies, network calls or shared-data writes.

## Receipts
- Increment 1: read-only checks against tests/fixtures/app/demo.json, source inspection entries and local links — exit 0. Five demo stages, fallback wording and synthetic-vs-real evidence boundaries verified; main script 344 spoken words before minor wording refinement.
- Increment 1: make check — exit 0; 1,137 passed, 3,141 existing dependency warnings, 127.93 s. Log: /home/jorobg/Coding/Maris/.hk/scratch/037-pitch-script/check-1.log.
- Increment 2: read-only checks using tests/fixtures/accuracy/hand.json — exit 0. Hand-counted synthetic scores excluded from pitch; contiguous 180-second and 120-second timelines, same five demo stages, seven one-line slides and local links verified.
- Increment 2: make check — exit 0; 1,137 passed, 3,141 existing dependency warnings, 124.66 s. Log: /home/jorobg/Coding/Maris/.hk/scratch/037-pitch-script/check-2.log.
- Increment 3: read-only checks using both existing fixtures — exit 0. Required judge topics, exact timelines, demo stages, slide limit, fallback wording and all local source links pass. Synthetic scores and historical inspection counts are excluded from spoken scripts/slides; pitch metrics remain “to fill after labels” under the repository's held-out-test rule.
- Increment 3: make check — exit 0; 1,137 passed, 3,141 existing dependency warnings, 122.15 s. Log: /home/jorobg/Coding/Maris/.hk/scratch/037-pitch-script/check-3.log.
- Final git diff --check — exit 0. Only docs/pitch.md and this required task handoff changed. No network, data processing, server, dependency, commit or shared-data write was performed. Real-stage delivery timing and offline visual rehearsal remain presenter checks, not claims made by these documentation checks.

## Deviations
None. Documentation checks reused existing tiny fixtures; no code or test files changed. Historical inspection counts are retained as sourced backstage context, with stage counts/accuracy explicitly pending held-out labels.

## Questions
None.

## Next
Implementation finished; stop after the third green increment. Presenter confirms role names, selects the approved cached scene and rehearses the chosen script offline using docs/demo.md. Replace metric placeholders only when a code-computed held-out report names its actual labels file and evaluation scope.

Exact next command from this worktree (presenter review):

```sh
less docs/pitch.md
```
