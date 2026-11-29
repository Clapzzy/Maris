"""Release copy scan and an independent tiny check of screenshot comparison math."""
from pathlib import Path
import runpy

from PIL import Image
import pytest
from scripts.serve_web import WebApp

ROOT = Path(__file__).resolve().parents[1]


def test_local_design_assets_are_served(tmp_path):
    app = WebApp(tmp_path)
    status, kind, font = app.get("/vendor/Inter.woff2")
    assert (status, kind, font[:4]) == (200, "font/woff2", b"wOF2")
    assert "SIL OPEN FONT LICENSE Version 1.1" in app.get("/vendor/Inter-OFL.txt")[2].decode()
    assert app.get("/triangle-alert.svg")[:2] == (200, "image/svg+xml")
    assert app.get("/logo.png")[:2] == (200, "image/png")
    with Image.open(ROOT / "web/logo.png") as logo:
        assert max(logo.size) <= 96


def test_shipped_web_contains_no_mock_values():
    for path in (ROOT / "web").rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for text in ("Burgas Bay", "7/10", "Katrina", "Balchik", "Active"):
                assert text.encode() not in data, f"{path}: {text}"


def test_design_comparison_uses_known_pixel_values(tmp_path):
    compare = runpy.run_path(str(ROOT / "tests/fixtures/web/compare_designs.py"))["compare"]
    source, target = tmp_path / "black.png", tmp_path / "white.png"
    Image.new("RGB", (2, 2), "black").save(source)
    Image.new("RGB", (2, 2), "white").save(target)
    assert compare(source, target) == dict(size=[2, 2], mean_absolute_rgb_error=255., changed_pixels_percent=100.)
    assert compare(source, source) == dict(size=[2, 2], mean_absolute_rgb_error=0., changed_pixels_percent=0.)
    Image.new("RGB", (1, 1)).save(target)
    with pytest.raises(ValueError, match="sizes disagree"):
        compare(source, target)
