# 040-ship-type

**Title.** Every ship gets a type: from AIS when matched, from size and xView3 heads when dark
**Size.** S
**Status.** merged bdcc8755
**Area.** maris/shiptype.py, maris/risk.py (reasons text only), maris/app_data.py (type field only), tests/test_shiptype.py
**Secrets.** none

## Approach
1. Add conservative AIS / xView3 / size classification and configurable thresholds;
   hand-written fixtures prove code mapping, precedence, size boundaries and wording.
2. Add the offline CLI, read-only AIS lookup and scene-validated tagged model inputs;
   fixture runs prove provenance, summaries, matching and refusal to overwrite.
3. Surface cached type wording through risk reasons and app popup / step-5 text;
   fixture integration proves display and unchanged risk points. Run make check each increment.
4. Keep runner unchanged: risk input selection exceeds the reasons-only area;
   document the standalone command after risk, before alerts/app preparation.

## Receipts
- Increment 1: `make check` — exit 0; 1248 passed (139.77 s).
- Increment 2: targeted pytest initially exit 1 (test setup used detector parent
  instead of detector root; corrected setup); `make check` — exit 0;
  1257 passed (140.69 s). Log: /tmp/040-ship-type-increment-2.check.log.
- Increment 3 focused check: `python -B -m pytest -q -x tests/test_shiptype.py
  tests/test_risk.py tests/test_app_data.py tests/test_app_demo.py` — exit 0;
  216 passed (15.91 s), before final empty-scene test.
- Real-data smoke in a temporary scratch copy of scene
  S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 — exit 0;
  5 ships: AIS 4 (cargo 2, tanker 2), size 1 (unknown); every popup has source
  wording, risk points unchanged. Shared inputs read only; scratch copy removed.
- Increment 3: `git diff --check && make check` — exit 0;
  1264 passed (141.30 s). Log: /tmp/040-ship-type-increment-3.check.log.
  All three increments completed; no further implementation work pending.

## Deviations
- Mechanical config.yaml shiptype settings and tests/fixtures/shiptype additions
  required by the pipeline contract; no dependencies added.
- Runner unchanged: making risk consume a new input would exceed the reasons-only
  area. Run the standalone command after risk (a match-only run also works).
  shiptype.geojson is an annotated copy, including type-aware reasons, while
  risk.geojson and all scores stay intact. The app overlays only cached type fields
  onto popup reasons and both drafted/fallback step-5 cards; no app.py change.
- Size-only ambiguous groups retain type_class=unknown and low confidence, with
  explicit alternatives in type_label. No unsupported single class is asserted.
- Model association uses unique one-to-one positions within the configured gate;
  ordinal IDs from different detectors are not evidence. Native heads win over
  external heads; external file priority is detect, tagged xview3, tagged hybrid,
  then sorted trials. --model-file selects a particular external trial.

## Questions
None.

## Next
Command center can publish types for the existing scene
(run from this worktree, after risk and before presenting the app):

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data /home/jorobg/Coding/Maris/.venv/bin/python -m maris.shiptype --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4
```

This creates shiptype.geojson and shiptype.summary.json without replacing any
inputs. Existing cached alerts can remain: the app adds the cached type wording
when reading them. No server, job, commit or push was started.

## Goal
Founder's call (28 Nov 17:20): classification adds the most visible value left. Judges should read "Dark vessel, about 140 m, likely cargo or tanker" instead of only a length.

## Acceptance
- `python -m maris.shiptype --scene S` writes `runs/<S>/shiptype.geojson` (or adds properties to a copy of risk.geojson; never overwrite inputs): per ship `type_class` in {cargo, tanker, fishing, passenger, tug/service, pleasure, other, unknown}, `type_source` in {ais, xview3, size}, `type_confidence` (high for AIS, model score for xView3, low for size).
  - AIS-matched ships: ITU ship_type code from `data/ais/ais.sqlite` table static_data (mmsi, ship_type, name, length) mapped to the classes (document the code table: 30 fishing, 31–32 tug, 36–37 pleasure, 52 tug, 60–69 passenger, 70–79 cargo, 80–89 tanker, …).
  - Dark ships: if xView3 outputs with is_fishing/is_vessel exist for the scene (tagged files from tasks 031/032), use them (is_fishing > 0.5 → fishing); else a size rule (<15 m pleasure/fishing-small, 15–60 m fishing/service, >100 m cargo or tanker), marked low confidence.
- Risk reasons and the app's ship popup / step-5 card show the type with its source in plain words ("likely tanker (AIS)", "probably fishing (radar model)", "large: cargo or tanker (size only)"). Never claim a type the evidence does not support.
- `maris.run` gains a `shiptype` step after match (before risk) if it fits cleanly; otherwise document the command.
- Tests on fixtures (code mapping, precedence ais > xview3 > size, wording). make check green.
