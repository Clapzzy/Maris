"""Node smoke exercises recording helpers with tiny fakes; no browser in checks."""

from pathlib import Path
import subprocess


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
