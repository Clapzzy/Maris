# 048-evaluate-empty-returns

**Title.** evaluate: never count an unedited (zero-feature) label return as surveyed sea
**Size.** S
**Status.** merged 799d1105
**Area.** maris/evaluate.py, tests/test_evaluate*.py
**Secrets.** none

## Goal

Labellers returned unedited templates (0 features) for a01, a06 and a07. `maris.evaluate --incoming` counts each as a surveyed area with zero ships, so every detection inside becomes a false positive. On 0FF7 a07+a08 this gave CFAR precision 0.052; a08 alone gives 0.500. Numbers from this tool can go on slides, so an empty return must not silently score.

## Acceptance

- A returned area with zero ship/platform/unsure features is excluded from scoring by default and listed in accuracy.md and evaluate.summary.json under a visible "excluded returns" section with the reason "no features (unedited template?)".
- An explicit flag (e.g. `--allow-empty AREA[,AREA]`) lets an area that truly has no ships count as surveyed.
- Fixture test: one empty return plus one return with labels; only the labelled area counts toward area km² and FP.
- `make check` green.

## From the build plan

Not applicable (polish of shipped steps).

## Decided by the command center

- Separately, `collect_incoming` currently rglobs kit manifests under dist/labelkit including superseded-* subfolders, which raised "conflicting manifest area"; skip directories named superseded-* (the command center moved the one existing such folder out already).
- Do not touch matching gates or metrics definitions.

## Approach

1. Skip kit manifests beneath `superseded-*` directories; test a conflicting archived manifest using the existing tiny fixture, then run `make check`.
2. Exclude zero-feature returned areas before scoring; publish their scene, area and reason in Markdown/JSON. Test mixed and all-empty returns, area/FP counts, and neutral labels; run `make check`.
3. Add explicit `--allow-empty AREA[,AREA]` overrides, record them in outputs, and test selective CLI/API overrides plus invalid area names; run `make check`.
Keep matching gates and metric definitions unchanged. Reuse `tests/fixtures/evaluate/hand.json` for hand-counted expected scores.

## Receipts

- Increment 1: `make check` exit 0; 1439 passed (160.87 s). Conflicting manifests inside top-level and nested `superseded-*` kit directories are ignored.
- Increment 2: `make check` exit 0; 1443 passed (165.76 s). Mixed returns contribute only labelled area/FP; all-empty scenes remain unscored; platform/unsure returns remain surveyed; exclusions appear in Markdown and JSON.
- Increment 3 focused verification: `python3 -B -m pytest -q -x tests/test_evaluate.py` exit 0; 42 passed (3.53 s). Short/scoped selectors, comma-separated CLI overrides, unknown selectors, and explicitly confirmed empty shapefiles covered.
- Increment 3: `git diff --check && make check` exit 0; 1451 passed (161.93 s). All acceptance lines covered; matching gates and metric definitions unchanged.

## Deviations

- Updated `tests/fixtures/evaluate/README.md` outside the named code/test area to correct its old claim that empty returns always mark surveyed sea and document the fixture expectations. No new fixture data.

## Questions

None.

## Next

No implementation work remains. Command center review (no commit performed):
`git diff -- maris/evaluate.py tests/test_evaluate.py tests/fixtures/evaluate/README.md tasks/048-evaluate-empty-returns.md`

Usage: `--allow-empty a01,a06` explicitly surveys those empty returned areas across scenes; `--allow-empty SCENE_ID/a01` scopes confirmation to one scene. Exclusions and confirmations are recorded in `accuracy.md`, `evaluate.summary.json`, and collected-label summaries. Existing evaluation outputs remain untouched; reruns require a fresh `--out` directory.
