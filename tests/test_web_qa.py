"""Browser regressions use the handwritten three-vessel presentation fixture."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from test_web_server import web_data

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("case", ["card", "dot", "history", "race", "ais"])
def test_keyboard_focus_and_scene_history(web_data, tmp_path, case):
    """Activation retains focus; Back restores scene, step and selected vessel."""
    doc = json.loads((web_data / "runs/fixture-scene/ships.json").read_text())
    doc["scene_id"] = "second-scene"
    # No second chip is needed: the regression stays on steps 1–4.
    second = web_data / "runs/second-scene"
    second.mkdir()
    (second / "ships.json").write_text(json.dumps(doc))
    result = subprocess.run(
        ["node", "tests/fixtures/web/qa.mjs", str(web_data), str(tmp_path),
         f"regression-{case}"], cwd=ROOT,
        env=dict(os.environ, MARIS_PYTHON=sys.executable),
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_distance_labels_use_measured_rectangles_after_resize(web_data, tmp_path):
    """Pixel coordinates and visibility expectations are handwritten in JSON."""
    result = subprocess.run(
        ["node", "tests/fixtures/web/qa.mjs", str(web_data), str(tmp_path),
         "regression-labels"], cwd=ROOT,
        env=dict(os.environ, MARIS_PYTHON=sys.executable),
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_detail_risk_colors_agree_with_selected_vessel(web_data, tmp_path):
    """Low/medium/high details must use the same risk palette as their cards."""
    result = subprocess.run(
        ["node", "tests/fixtures/web/qa.mjs", str(web_data), str(tmp_path),
         "regression-risk"], cwd=ROOT,
        env=dict(os.environ, MARIS_PYTHON=sys.executable),
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
