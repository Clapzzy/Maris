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
summary = {"scene_id": scene, "count": 3,
           "counts_by_category": {"matched": 2, "dark": 1},
           "counts_by_level": {"low": 2, "medium": 0, "high": 1}}
target = run / f"{step}.summary.json"
with target.open("x") as output:
    json.dump(summary, output)
