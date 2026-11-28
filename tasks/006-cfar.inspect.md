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

## Re-inspection 28 Nov 11:55 after fix 006 (main 507bdee), via `maris.run --force detect`

| Check | Result | Evidence |
|---|---|---|
| CFAR false alarms | PASS (on this scene) | 144 → 8 detections; fix session inspected all 8 chips: 0 pure speckle |
| CFAR recall vs AIS ≥1 km offshore | PASS (n=4) | 4 of 4 |
| detect memory | PASS | peak RSS 318 MiB (run.summary.json) |
| Match categories | FAIL → fix 008 | 7 suspected_spoofing are AIS ships in Burgas port outside the radar sea mask; 52 AIS-only at Varna port, also unobservable |
| Risk | follows | medium 7 (the false spoofing), high 0 |
| Recall on small ships | not checked | needs the team's labels (kit areas a01–a03 on this scene) |

## YOLO vs CFAR on sea only (11:50, yolo_compare.sea-vv / sea-vh)

CFAR 8 detections = 5 distinct ships (3 large, 2 small) + 3 split-response duplicates (fix 006 spawned). YOLO (MeWan v8n, VV or VH): 3 detections = the 3 large ships, 0 YOLO-only, misses both small ships. AIS ≥1 km offshore: CFAR 4/4, YOLO 3/4. n is tiny; decision waits for labels.

## xView3 (031, r34-10m-v1) vs CFAR on A1F4, 12:55

Both 5 detections, the same 5 ships (crop grid xview3_compare.r34-10m-v1.png: all "both"); xView3 positions on the hull centre, CFAR on the brightest peak. AIS ≥1 km offshore within 150 m: xView3 4/4, CFAR 3/4 (one CFAR peak 188 m from AIS). RTX 3060 Ti, peak RSS 1.8 GB. n is tiny; labels decide.

## xView3 vs CFAR on 0FF7 (western shelf, no AIS), 13:25

CFAR 169, xView3 53, 10 in common. "Both" crops: clear ships. CFAR-only crops: speckle in dark low-backscatter water (FAIL → fix 006 absolute floor / dual-pol). xView3-only crops: bright targets on black where VV = 0 (VH valid) around the Danube mouth → calibration bug suspected (fix 004). Evidence .hk/scratch/xview3-cfar-0ff7.png.

## Fine-tuned YOLO (030, LS-SSDD VV 8-bit, 49 epochs, 30 min, val mAP50 0.55), 14:05

A1F4: 5 detections = the same 5 ships as CFAR/xView3, AIS 4/4. 0FF7: 4,340 detections (95 shared with CFAR); crop grid yolo_compare.ft-vv.png shows it firing on isolated bright speckle in very dark water (~30.0–30.2 E, 44.2–44.4 N), the region with suspected VV calibration problems (fix 004 pending). Detector robustness so far: xView3 > CFAR > fine-tuned YOLO. Re-test after fix 004.

## A5000 validation after 004 recalibration (16:50)

A1F4: hybrid r34 = 5, xView3 full ensemble = 5 (same ships). 0FF7 (recalibrated; VV now valid at the Danube mouth): CFAR 109; xView3 candidates 3,139 (was 53 on the old calibration); hybrid 1,503 = 75 CFAR confirmed + 1,428 xView3-only (add threshold 0.75). Suspect: 004 keeps *uncorrected* sigma0 (noise not removed) in the affected swath, raising the noise floor there; or the A5000 tile size (256 px) differs from local. Not checked against crops yet. Evidence: .hk/scratch/032-xview3-detector/evidence-dmicvw_7/.

## Crop check of the 0FF7 hybrid (17:05, .hk/scratch/033/review-3/0FF7-hybrid-r34-a5000.png in the 033 worktree)

"both": real ships (cross sidelobes), many at the Sulina anchorage. "CFAR-only" (removed by the hybrid): mostly real compact ships → hybrid removal is wrong. "hybrid-only" (xView3 additions): all 6 sampled are empty speckle, clustered → false alarms. Conclusion: after 004, CFAR (109) is the reliable detector on 0FF7; xView3 on the recalibrated raster (A5000 tiles 256 px) is not. CFAR stays default. Investigation: task 039.
