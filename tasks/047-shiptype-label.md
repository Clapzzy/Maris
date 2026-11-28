# 047-shiptype-label

**Title.** Label SAR-classifier ship types "probable type (experimental)"
**Size.** S
**Status.** ready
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

## Receipts

## Deviations

## Questions

## Next
