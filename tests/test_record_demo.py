"""Recorder lifecycle, tiny video encoding, and the actual cached web walkthrough."""

import json
import os
from pathlib import Path
import subprocess
import sys

from test_web_server import web_data  # tiny cached ships and a 3×3 chip


ROOT = Path(__file__).resolve().parents[1]


def test_recording_arguments_and_server_lifecycle(tmp_path):
    result = subprocess.run(
        ["node", "tests/fixtures/record_demo/smoke.mjs", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    help_result = subprocess.run(
        [str(ROOT / "scripts/record_demo.sh"), "--help"],
        cwd=tmp_path, capture_output=True, text=True, timeout=10,
    )
    assert help_result.returncode == 0, help_result.stderr
    assert "SCENE_ID" in help_result.stdout


def test_five_stage_recording_and_h264_captions(tmp_path):
    result = subprocess.run(
        ["node", "tests/fixtures/record_demo/recording.mjs", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_actual_web_recording_and_scene_errors(web_data, tmp_path):
    # Sort an empty scene ahead of the requested one to catch missing deep links.
    empty = web_data / "runs/aaa-empty"
    empty.mkdir()
    (empty / "ships.json").write_text(json.dumps({"scene_id": "aaa-empty", "ships": []}))
    result = subprocess.run(
        ["node", "tests/fixtures/record_demo/web.mjs", str(web_data), str(tmp_path)],
        cwd=ROOT, env=dict(os.environ, MARIS_PYTHON=sys.executable),
        capture_output=True, text=True, timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_public_shell_command_defaults_to_web_and_publishes_mp4(web_data, tmp_path):
    scene = "S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4"
    run = web_data / "runs" / scene
    (web_data / "runs/fixture-scene").rename(run)
    document = json.loads((run / "ships.json").read_text())
    document["scene_id"] = scene
    (run / "ships.json").write_text(json.dumps(document))
    output = tmp_path / "with space.mp4"
    result = subprocess.run(
        [str(ROOT / "scripts/record_demo.sh"), scene, "--captions",
         "--seconds-per-step", "0.001", "--out", str(output)],
        cwd=tmp_path, env=dict(os.environ, MARIS_DATA=str(web_data), MARIS_PYTHON=sys.executable),
        capture_output=True, text=True, timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    metadata = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(output)],
        capture_output=True, text=True, check=True, timeout=10,
    ).stdout)
    video = metadata["streams"][0]
    assert (video["codec_name"], video["width"], video["height"]) == ("h264", 1600, 900)
    duration = float(metadata["format"]["duration"])
    assert duration > 0
    assert result.stdout == f"Output: {output}\nDuration: {duration:.2f} s\nSize: {output.stat().st_size} bytes\n"
    assert "Step 7/7: selected Detected Vessel - 2 (real-matched)" in result.stderr
    assert not list(tmp_path.glob(".maris-recording-*"))
