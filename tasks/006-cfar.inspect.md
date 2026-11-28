# 006-cfar inspection, 28 Nov 11:40 (command center)

Scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4, first full pipeline run (preprocess → detect cfar → ais_lookup → match → risk), main at f759c5c.

| Check | Result | Evidence |
|---|---|---|
| Pipeline runs end to end on a full GRD under the 9G cap | PASS | job pipe-a1f4 DONE; all step summaries written |
| Sea area | note | preprocess: sea_pixels 1,392,787 (~139 km², Burgas Bay), AOI covers 18% of the scene |
| CFAR precision | FAIL | 144 detections; contact sheet of every 6th chip (.hk/scratch/cfar-a1f4-chips.png): ~4 of 24 real ships, ~20 speckle with no visible target. Visual estimate, not measured. |
| CFAR recall vs AIS | PASS (n=4) | yolo_compare.summary.json: 4 of 4 AIS ships ≥1 km offshore detected |
| Match categories plausible | FAIL (follows from precision) | match.summary.json: matched 16, dark 98, unmatched_radar 30; the dark points fill Burgas Bay uniformly (match.png) |
| detect.png usable | FAIL | renders an all-black frame |
| Varna AIS ships (43.19 N, 27.75–27.92 E) | not checked | 45 AIS-only there with no detections; likely outside the sea mask (port/coast buffer) |

YOLO trial (MeWan YOLOv8n, VV dB [-25,0]): 20 detections, 3 of 4 AIS ships; 17 YOLO-only, almost all on land outside the AOI (buildings, Danube barges near Ruse) because the trial does not apply the preprocess sea mask. Not a valid comparison yet.

Action: fix 006 spawned with this evidence.
