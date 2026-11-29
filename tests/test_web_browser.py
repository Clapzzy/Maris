"""Exercise the actual local adapter and browser without starting a server."""

import os
import json
from pathlib import Path
import subprocess
import sys

import pytest
from PIL import Image

from test_web_server import web_data  # shared fixture, generated chip stays tiny

ROOT = Path(__file__).resolve().parents[1]


def run_browser(data, output, mode):
    result = subprocess.run(["node", "tests/fixtures/web/smoke.mjs", str(data), str(output), mode],
                            cwd=ROOT, env=dict(os.environ, MARIS_PYTHON=sys.executable),
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.mark.parametrize("cached", [False, True])
def test_walkthrough_fixture(web_data, tmp_path, cached):
    if cached:
        source = web_data / "basemap/test-source"
        tile = source / "5/18/11.png"
        tile.parent.mkdir(parents=True)
        (source / "source.json").write_text(json.dumps({"attribution": "Fixture author", "acquisition_year": 2016}))
        Image.new("RGB", (2, 2), "white").save(tile)
    run_browser(web_data, tmp_path, "cached" if cached else "fixture")
    assert (tmp_path / "fixture-detail.png").is_file()


def test_missing_fields_empty_scene_and_deep_links(web_data, tmp_path):
    path = web_data / "runs/fixture-scene/ships.json"
    doc = json.loads(path.read_text())
    doc["ships"][0]["nearest_infrastructure"]["distance_m"] = None
    doc["ships"][0]["ais"]["name"] = "<script>throw Error('unsafe')</script>"
    path.write_text(json.dumps(doc))
    (path.parent / "chips/real.png").unlink()
    empty = web_data / "runs/empty"
    empty.mkdir()
    (empty / "ships.json").write_text(json.dumps({"scene_id": "empty", "ships": []}))
    run_browser(web_data, tmp_path, "edge")


def test_six_viewport_layout_matrix(web_data, tmp_path):
    """Handwritten fixture cards/counts must fit every requested screen and step."""
    result = subprocess.run(
        ["node", "tests/fixtures/web/qa.mjs", str(web_data), str(tmp_path)],
        cwd=ROOT, env=dict(os.environ, MARIS_PYTHON=sys.executable),
        capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    audit = json.loads((tmp_path / "layout.json").read_text())
    assert len(audit["results"]) == 6 * 7
    assert audit["errors"] == []
    assert all(row["failures"] == [] for row in audit["results"])
