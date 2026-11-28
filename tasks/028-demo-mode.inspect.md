# 028-demo-mode inspection, 28 Nov 12:27 (command center)

Scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4, main 450de59, after `maris.alerts` (0 alerts at MEDIUM: all 5 ships LOW) and `maris.app_data --prepare`. App run headless on :8599 (job demo-app), screenshots with Playwright.

| Check | Result | Evidence |
|---|---|---|
| Demo opens on the real scene | FAIL | .hk/scratch/demo-a1f4-step1.png: "Cannot read cached demo: …/grd.summary.json: acquisition_time disagrees with product name" (microsecond time vs product-name time) |
| Five steps, Next button | not checked | blocked by the error |
| Streamlit "Deploy" toolbar hidden | FAIL | visible top right |

Fix 028 spawned.
