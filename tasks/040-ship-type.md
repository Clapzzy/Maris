# 040-ship-type

**Title.** Every ship gets a type: from AIS when matched, from size and xView3 heads when dark
**Size.** S
**Status.** ready
**Area.** maris/shiptype.py, maris/risk.py (reasons text only), maris/app_data.py (type field only), tests/test_shiptype.py
**Secrets.** none

## Goal
Founder's call (28 Nov 17:20): classification adds the most visible value left. Judges should read "Dark vessel, about 140 m, likely cargo or tanker" instead of only a length.

## Acceptance
- `python -m maris.shiptype --scene S` writes `runs/<S>/shiptype.geojson` (or adds properties to a copy of risk.geojson; never overwrite inputs): per ship `type_class` in {cargo, tanker, fishing, passenger, tug/service, pleasure, other, unknown}, `type_source` in {ais, xview3, size}, `type_confidence` (high for AIS, model score for xView3, low for size).
  - AIS-matched ships: ITU ship_type code from `data/ais/ais.sqlite` table static_data (mmsi, ship_type, name, length) mapped to the classes (document the code table: 30 fishing, 31–32 tug, 36–37 pleasure, 52 tug, 60–69 passenger, 70–79 cargo, 80–89 tanker, …).
  - Dark ships: if xView3 outputs with is_fishing/is_vessel exist for the scene (tagged files from tasks 031/032), use them (is_fishing > 0.5 → fishing); else a size rule (<15 m pleasure/fishing-small, 15–60 m fishing/service, >100 m cargo or tanker), marked low confidence.
- Risk reasons and the app's ship popup / step-5 card show the type with its source in plain words ("likely tanker (AIS)", "probably fishing (radar model)", "large: cargo or tanker (size only)"). Never claim a type the evidence does not support.
- `maris.run` gains a `shiptype` step after match (before risk) if it fits cleanly; otherwise document the command.
- Tests on fixtures (code mapping, precedence ais > xview3 > size, wording). make check green.
