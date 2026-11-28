"""Synthetic CLI: append an invocation and publish only hand-specified counts."""

import json
import os
from pathlib import Path
import sys

step, scene = sys.argv[1:3]
data = Path(os.environ["MARIS_DATA"])
run = data / "runs" / scene
with (data / "calls.jsonl").open("a") as output:
    output.write(json.dumps({"step": step, "data": str(data), "args": sys.argv[3:]}) + "\n")
if os.environ.get("FAKE_FAIL") == step:
    print("fixture step failed", file=sys.stderr)
    sys.exit(7)
if os.environ.get("FAKE_ALLOCATE") == step:
    # 256 MiB is denied by the test's 64 MiB hard virtual-memory cap.
    bytearray(256 * 1024 * 1024)
if os.environ.get("FAKE_DEMO_CACHE"):
    if step == "match":
        with (run / "match.geojson").open("x") as output:
            output.write('{"type":"FeatureCollection","features":[]}')
    if step == "app":
        # Model app_data's signature check, cached reuse and exclusive writes.
        signature = {"match_mtime_ns": (run / "match.geojson").stat().st_mtime_ns}
        assets = json.loads(Path(__file__).with_name("demo_cache.json").read_text())
        for name, content in assets.items():
            if name.startswith("demo-") and name.endswith(".summary.json"):
                manifest = run / name
                if manifest.exists():
                    if json.loads(manifest.read_text())["signature"] != signature:
                        print("app preparation: Radar overlay cache is stale; prepare a fresh run before the pitch",
                              file=sys.stderr)
                        sys.exit(1)
                    continue
                image = name.replace(".summary.json", ".png")
                if (run / image).exists():
                    raise FileExistsError(f"refusing to overwrite {image}")
                with (run / image).open("x") as output:
                    output.write(assets[image])
                content = json.dumps({"scene_id": scene, "signature": signature, "image": image})
            elif name.endswith(".png"):
                continue  # Image and manifest are prepared together.
            elif (run / name).exists():
                continue
            with (run / name).open("x") as output:
                output.write(content)
summary = {"scene_id": scene, "count": 3,
           "counts_by_category": {"matched": 2, "dark": 1},
           "counts_by_level": {"low": 2, "medium": 0, "high": 1}}
target = run / f"{step}.summary.json"
with target.open("x") as output:
    json.dump(summary, output)
