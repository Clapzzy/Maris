import json
from pathlib import Path

import pytest
import yaml

from scripts import basemap


FIXTURES = Path(__file__).parent / "fixtures" / "basemap"


@pytest.fixture
def settings():
    return yaml.safe_load((basemap.ROOT / "config.yaml").read_text())["basemap"]


def test_xyz_hand_calculated_edges_and_size(settings):
    for case in json.loads((FIXTURES / "cases.json").read_text())["cases"]:
        assert list(basemap.tiles(case["bbox"], case["zoom"])) == list(map(tuple, case["tiles"]))
        result = basemap.plan(case["bbox"], case["zoom"], settings)
        assert result["tile_count"] == len(case["tiles"])
        assert result["total_max_bytes"] == len(case["tiles"]) * 262144
    assert basemap.TILE_URL.format(z=2, x=2, y=1).endswith("/g/2/1/2.jpg")


@pytest.mark.parametrize("bbox", [[1, 0, -1, 1], [0, 0, 1, 90], [0, 1, 1, 0], [0, 0, 181, 1], [0, 0, float("nan"), 1]])
def test_bad_bbox(bbox):
    with pytest.raises(ValueError):
        list(basemap.tiles(bbox, (5, 11)))


@pytest.mark.parametrize("zoom", ["-1", "11-5", "1-2-3", "15", "bogus"])
def test_bad_zoom(zoom):
    with pytest.raises(ValueError):
        basemap.zoom_range(zoom)


def test_dry_run_offline_no_writes_and_over_limit(settings, tmp_path, capsys, monkeypatch):
    import urllib.request

    def forbidden(*args, **kwargs):
        pytest.fail("dry-run must not access network")

    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(basemap, "urlopen", forbidden)
    out = tmp_path / "absent"
    assert basemap.main(["fetch", "--out", str(out), "--dry-run"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["bbox"] == [27.4, 40.9, 41.8, 46.7]
    assert report["licence"] == "CC BY 4.0"
    assert report["within_limit"] and not out.exists()
    with pytest.raises(SystemExit) as exc:
        basemap.main(["fetch", "--bbox", "-180", "-80", "180", "80", "--out", str(out), "--dry-run"])
    assert exc.value.code == 1
    assert not out.exists()
    settings["max_total_bytes"] = 3_000_000_001
    with pytest.raises(ValueError, match="3 GB"):
        basemap.plan([0, 0, 1, 1], (1, 1), settings)


@pytest.fixture
def fake_server(monkeypatch):
    """In-memory HTTP tile server: no socket, provider or background process."""
    import io
    from PIL import Image

    spec = json.loads((FIXTURES / "cases.json").read_text())["fake_tile"]
    buffer = io.BytesIO()
    Image.new("RGB", spec["size"], tuple(spec["rgb"])).save(buffer, format=spec["format"])

    class Response(io.BytesIO):
        status = 200

        def __init__(self, raw, headers):
            super().__init__(raw)
            self.headers = headers

    class Server:
        raw = buffer.getvalue()
        headers = {"Content-Length": str(len(raw)), "Content-Type": "image/jpeg"}
        requests = []
        now = 0.0
        actions = []

        def sleep(self, delay):
            self.now += delay

        def open(self, request, timeout):
            self.requests.append((request.full_url, self.now))
            assert request.get_header("User-agent").startswith("Maris-offline-basemap/")
            assert timeout > 0
            if self.actions:
                action = self.actions.pop(0)
                if action is not None:
                    raise action
            return Response(self.raw, self.headers)

    server = Server()
    monkeypatch.setattr(basemap, "urlopen", server.open)
    monkeypatch.setattr(basemap.time, "sleep", server.sleep)
    monkeypatch.setattr(basemap.time, "monotonic", lambda: server.now)
    return server


def four_tile_plan(settings):
    return basemap.plan([-1, -1, 1, 1], (1, 1), settings)


def test_fetch_fake_server_xyz_rate_resume_provenance(settings, tmp_path, fake_server):
    out = tmp_path / basemap.SOURCE
    result = basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    assert result["complete"] and result["downloaded_tiles"] == 4
    assert result["downloaded_bytes"] == 4 * len(fake_server.raw)
    assert fake_server.requests == [
        (basemap.TILE_URL.format(z=1, x=x, y=y), float(index))
        for index, (x, y) in enumerate([(0, 0), (0, 1), (1, 0), (1, 1)])]
    assert (out / "1/0/1.jpg").read_bytes() == fake_server.raw
    metadata = json.loads((out / "source.json").read_text())
    assert metadata["layer"] == "s2cloudless_3857"
    assert metadata["attribution"].endswith("(Contains modified Copernicus Sentinel data 2016)")
    mtimes = {p: p.stat().st_mtime_ns for p in out.rglob("*.jpg")}
    second = basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    assert second["complete"] and second["downloaded_tiles"] == 0 and second["skipped_tiles"] == 4
    assert len(fake_server.requests) == 4
    assert mtimes == {p: p.stat().st_mtime_ns for p in out.rglob("*.jpg")}
    assert not list(out.rglob("*.part"))


def test_interruption_leaves_completed_tiles_resumable(settings, tmp_path, fake_server):
    out = tmp_path / "cache"
    fake_server.actions = [None, KeyboardInterrupt()]
    with pytest.raises(KeyboardInterrupt):
        basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    summary = json.loads((out / "fetch.summary.json").read_text())
    assert not summary["complete"] and summary["downloaded_tiles"] == 1
    assert len(list(out.rglob("*.jpg"))) == 1 and not list(out.rglob("*.part"))
    result = basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    assert result["complete"] and result["downloaded_tiles"] == 3 and result["skipped_tiles"] == 1


def test_retry_after_and_transient_network_errors(settings, tmp_path, fake_server):
    from urllib.error import HTTPError, URLError

    fake_server.actions = [HTTPError("fixture", 429, "slow down", {"Retry-After": "7"}, None), URLError("offline")]
    result = basemap.fetch_tiles(tmp_path / "cache", four_tile_plan(settings), settings)
    assert result["complete"]
    # First retry honors seven seconds; second uses 2 * 2**1 = four seconds.
    assert [t for _, t in fake_server.requests] == [0, 7, 11, 12, 13, 14]


@pytest.mark.parametrize("failure", ["html", "truncated", "oversize", "oversize_stream", "wrong_dimensions", "404", "exhausted"])
def test_invalid_or_failed_tile_never_published(failure, settings, tmp_path, fake_server):
    import io
    from PIL import Image
    from urllib.error import HTTPError, URLError

    if failure == "html":
        fake_server.raw = b"<html>not a tile</html>"
        fake_server.headers = {}
    elif failure == "truncated":
        fake_server.raw = fake_server.raw[:-10]
    elif failure == "oversize":
        fake_server.headers = {"Content-Length": "9999999999"}
    elif failure == "oversize_stream":
        fake_server.raw = b"x" * (settings["max_tile_bytes"] + 1)
        fake_server.headers = {}
    elif failure == "wrong_dimensions":
        buf = io.BytesIO()
        Image.new("RGB", (1, 1)).save(buf, format="JPEG")
        fake_server.raw = buf.getvalue()
        fake_server.headers = {}
    elif failure == "404":
        fake_server.actions = [HTTPError("fixture", 404, "missing", {}, None)]
    else:
        fake_server.actions = [URLError("offline")] * settings["max_attempts"]
    out = tmp_path / "cache"
    with pytest.raises((ValueError, URLError)):
        basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    assert not list(out.rglob("*.jpg")) and not list(out.rglob("*.part"))
    assert not json.loads((out / "fetch.summary.json").read_text())["complete"]
    assert len(fake_server.requests) == (settings["max_attempts"] if failure == "exhausted" else 1)


def test_wrong_source_unknown_cache_and_corrupt_tile_preserved(settings, tmp_path, fake_server):
    out = tmp_path / "cache"
    out.mkdir()
    existing = out / "old.jpg"
    existing.write_bytes(b"unknown source")
    with pytest.raises(ValueError, match="no source.json"):
        basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    assert existing.read_bytes() == b"unknown source"
    (out / "source.json").write_text('{"source": "something-else"}')
    with pytest.raises(ValueError, match="conflicting"):
        basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    assert not fake_server.requests
    clean = tmp_path / "clean"
    basemap.fetch_tiles(clean, four_tile_plan(settings), settings)
    tile = clean / "1/0/0.jpg"
    tile.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="invalid JPEG"):
        basemap.fetch_tiles(clean, four_tile_plan(settings), settings)
    assert tile.read_bytes() == b"corrupt"


def test_size_guard_before_network_and_cached_extra_bytes(settings, tmp_path, fake_server):
    settings["max_total_bytes"] = 3 * settings["max_tile_bytes"]
    with pytest.raises(ValueError, match="size limit"):
        basemap.fetch_tiles(tmp_path / "absent", four_tile_plan(settings), settings)
    assert not (tmp_path / "absent").exists() and not fake_server.requests
    # Unrequested cached data counts against the cap, too.
    out = tmp_path / "existing"
    out.mkdir()
    (out / "source.json").write_text(json.dumps(basemap.source_metadata()))
    (out / "extra.bin").write_bytes(b"x" * 1000)
    settings["max_total_bytes"] = 4 * settings["max_tile_bytes"] + 500
    with pytest.raises(ValueError, match="size limit"):
        basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    assert not fake_server.requests


def test_preview_assets_local_tiles_and_credit(settings, tmp_path, fake_server):
    from html.parser import HTMLParser
    import re

    out = tmp_path / "basemap" / "cache with spaces"
    basemap.fetch_tiles(out, four_tile_plan(settings), settings)
    page = out.parent / "preview.html"
    html = page.read_text()

    class Assets(HTMLParser):
        local = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "script" and "src" in attrs:
                self.local.append(attrs["src"])
            if tag == "link" and attrs.get("rel") == "stylesheet":
                self.local.append(attrs["href"])

    parser = Assets()
    parser.feed(html)
    assert parser.local == ["_leaflet/leaflet.css", "_leaflet/leaflet.js"]
    for asset in parser.local:
        assert (page.parent / asset).is_file()
    assert 'L.tileLayer("cache%20with%20spaces/{z}/{x}/{y}.jpg", options)' in html
    options = json.loads(re.search(r"const options = (.*);", html).group(1))
    assert options["bounds"] == [[-1, -1], [1, 1]]
    assert options["minZoom"] == 1 and options["maxZoom"] == 1 and options["noWrap"]
    assert "Contains modified Copernicus Sentinel data 2016" in options["attribution"]
    assert "https://cloudless.eox.at" in options["attribution"]
    assert "https://eox.at" in options["attribution"]
    assert "connect-src 'none'" in html
    assert "tileload" in html and "tileerror" in html and "data-failed" in html
    licence = (page.parent / "_leaflet/LICENSE.txt").read_text()
    assert "BSD 2-Clause" in licence and "Vladimir Agafonkin" in licence
    assert "Redistribution and use" in licence
    css = (page.parent / "_leaflet/leaflet.css").read_text()
    for image in re.findall(r"url\((images/[^)]+)\)", css):
        assert (page.parent / "_leaflet" / image).is_file()


def test_cli_fake_fetch_and_dry_run_resume(tmp_path, fake_server, capsys):
    out = tmp_path / "basemap" / basemap.SOURCE
    args = ["fetch", "--bbox", "0", "0", "90", "66.51326044311186", "--zoom", "2", "--out", str(out)]
    assert basemap.main(args) == 0
    summary = json.loads((out / "fetch.summary.json").read_text())
    assert summary["complete"] and summary["downloaded_tiles"] == 1
    assert summary["bbox"] == [0, 0, 90, 66.51326044311186]
    assert Path(summary["preview"]).is_file()
    capsys.readouterr()
    assert basemap.main(args + ["--dry-run"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["remaining_tiles"] == 0 and report["cached_tiles"] == 1
    assert len(fake_server.requests) == 1


def test_preview_conflicting_assets_preserved(settings, tmp_path):
    parent = tmp_path / "basemap"
    (parent / "_leaflet").mkdir(parents=True)
    asset = parent / "_leaflet/leaflet.js"
    asset.write_text("unrelated content")
    with pytest.raises(ValueError, match="conflicting local preview asset"):
        basemap.write_preview(parent / "tiles", four_tile_plan(settings))
    assert asset.read_text() == "unrelated content"
