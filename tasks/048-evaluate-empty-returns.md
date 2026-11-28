# 048-evaluate-empty-returns

**Title.** evaluate: never count an unedited (zero-feature) label return as surveyed sea
**Size.** S
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
