"""Synthetic child CLI. Counts are hand supplied, never derived from Maris."""
import json
import os
from pathlib import Path
import sys

module = sys.argv[sys.argv.index("-m") + 1].split(".")[-1]
step = "app" if module == "app_data" else module
scene = sys.argv[sys.argv.index("--scene") + 1]
data = Path(os.environ["MARIS_DATA"])
run = data / "runs" / scene
if step == "grd":
    raw = data / "raw/grd" / (scene + ".SAFE")
    raw.mkdir(parents=True)
    (raw / "measurement.tif").write_bytes(b"raw")
    (run / "sigma0.tif").write_bytes(b"radar")
if step == "preprocess":
    (run / "prep.tif").write_bytes(b"prep")
    (run / "mask.tif").write_bytes(b"mask")
with (data / "calls.jsonl").open("a") as output:
    output.write(json.dumps(dict(scene=scene, step=step, args=sys.argv[1:])) + "\n")
if os.environ.get("SCAN_FAIL_SUFFIX") == scene[-4:] and step == "detect":
    print("fixture detection failed", file=sys.stderr)
    sys.exit(7)
summary = dict(scene_id=scene, count=3, output_ships=2,
               counts_by_category=dict(matched=1, dark=1, no_ais_coverage=1),
               counts_by_level=dict(low=1, medium=1, high=1))
(run / f"{step}.summary.json").write_text(json.dumps(summary))
if step in {"detect", "match", "risk"}:
    (run / f"{step}.geojson").write_text(json.dumps(dict(type="FeatureCollection", scene_id=scene,
        features=[dict(type="Feature", id="ship-1", geometry=dict(type="Point", coordinates=[28, 43]),
                       properties=dict(points=6, level="high", reasons="Dark +3, near pipeline +3 = 6, HIGH"))])))
if step == "app":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from maris import app_data
    settings = app_data.load_settings(Path(sys.argv[sys.argv.index("--config") + 1]))
    for demo in (False, True):
        image = "demo-radar-focus.png" if demo else "app.png"
        manifest = "demo-radar-focus.summary.json" if demo else "app.summary.json"
        signature = (app_data.demo_overlay_signature(run, settings) if demo else
                     app_data.overlay_signature(run / "prep.tif", settings["preprocess"]["quicklook_max_px"]))
        (run / image).write_bytes(b"cached PNG surrogate")
        (run / manifest).write_text(json.dumps(dict(scene_id=scene, image=image, signature=signature,
                                                    bounds=[[43, 28], [44, 29]])))
