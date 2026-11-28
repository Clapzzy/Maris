# 047-shiptype-label

**Title.** Label SAR-classifier ship types "probable type (experimental)"
**Size.** S
**Status.** merged eca68997
**Area.** maris/shiptype.py, tests/test_shiptype*.py
**Secrets.** none

## Goal

Classifier v2 (045) is weak: balanced accuracy 0.568, tanker precision 0.30, Black Sea domain shift unmeasured. Wherever a type comes from the SAR classifier, the app and alert text must say so plainly. Today step 5 on scene 0FF7 shows "…; probably cargo (SAR classifier)".

## Acceptance

- A type whose source is the SAR classifier renders as `probable type: <kind> (experimental)`, e.g. `probable type: cargo (experimental)`, everywhere `type_label`/type text appears (app step 5, alert text, map popups if any).
- AIS-sourced and xView3-sourced labels are unchanged byte-for-byte (fixture test).
- The shiptype summary or geojson properties still record the source as the classifier, with its limitation string.
- `make check` green.

## From the build plan

Not applicable (polish of shipped steps).

## Decided by the command center

- Only the wording changes; no change to which source wins, thresholds or the gate.
- Do not run the pipeline on real scenes; the command center reruns `maris.shiptype` on A1F4 and 0FF7 and inspects the app.

## Approach

1. Change only the SAR classifier label in `maris/shiptype.py`; use the tiny shiptype scene fixture to verify exact wording, classifier provenance and limitations. Run `make check`.
2. Add fixture regressions proving AIS and xView3 labels remain byte-for-byte unchanged and retain source precedence. Run `make check`.
3. Verify cached classifier wording in app step 5, alert text and popup HTML, including read-only rendering. Run `make check`, then finish this task file.
No real-scene runs, source-selection, threshold or gate changes.

## Receipts

- Increment 1: `make check` exit 0; 1,442 passed (160.01 s). Exact experimental wording for all five classifier kinds, source, confidence, model reference and limitation string verified on the tiny shiptype fixture.
- Increment 2: `make check` exit 0; 1,444 passed (162.18 s). AIS and fishing/non-fishing xView3 label/reason bytes, confidence and precedence unchanged with classifier evidence available. Full log: `/home/jorobg/Coding/Maris/.hk/scratch/047-shiptype-label/increment-2-check.log`.
- Increment 3: targeted headless app tests exit 0 (3 passed); `make check` exit 0, 1,447 passed (161.36 s). Verified step 5, popup HTML, generated alert text, reasons fallback, plain drafts and already-labelled drafts; rendering leaves fixture files byte-for-byte unchanged and never classifies or reads radar. Full log: `/home/jorobg/Coding/Maris/.hk/scratch/047-shiptype-label/increment-3-check.log`.

## Deviations

None. Only the assigned code/tests and this task file changed; existing tiny fixtures reused. No real-scene pipeline runs or shared-data changes.

## Questions

None.

## Next

Command center review command: `git diff -- maris/shiptype.py tests/test_shiptype.py tasks/047-shiptype-label.md`.
Then the command center refreshes `maris.shiptype` outputs on A1F4 and 0FF7 using its normal cache-refresh workflow and inspects app step 5, alert text and popups. Existing output overwrite protection remains in place. No implementer work remains.
