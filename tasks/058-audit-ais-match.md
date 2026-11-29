# 058-audit-ais-match

**Title.** Audit AIS coverage and radar–AIS matching on the demo scene (report only)
**Size.** S
**Status.** open
**Area.** dist/qa/058/ only (read-only audit; no code changes)
**Secrets.** none

## Goal
Founder: "I got no received AIS for these positions." On S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77 (MARIS_DATA=/home/jorobg/Coding/Maris/data), ais_at_scene has 75 reports, all within lon 27.44–28.38 and lat 42.42–43.40 (near the coast). Establish the facts.

## Acceptance
- From the raw AIS log (find it via config.yaml / maris/ais_logger.py; read-only), count reports and distinct MMSIs in the scene footprint for ±15, ±30 and ±60 min around 04:13:21 UTC, and draw a map: AIS positions, radar detections, footprint, and the coverage cells maris uses (≥20 reports within 20 km).
- For each of the 18 matched pairs: distance, time offset, length agreement, a verdict (plausible / suspicious). For each dark, unmatched_radar and no_ais_coverage ship: the nearest AIS report in time and space, and whether the label is justified.
- For every AIS ship inside the footprint with no radar match (ais_only), check whether it's small or near a port.
- dist/qa/058/report.md with numbers and PNG maps; a one-paragraph plain-English summary at the top for the founder. Do not change code. Finish within 40 minutes.
