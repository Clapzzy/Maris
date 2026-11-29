"""Read-only adapter tests; no listening server and no external requests."""

from io import BytesIO
import json
from pathlib import Path

import pytest
from PIL import Image

from scripts.serve_web import FALLBACK_TILE, UNAVAILABLE_CHIP, WebApp, handler_for

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/web/scene.json"


@pytest.fixture
def web_data(tmp_path):
    run = tmp_path / "runs/fixture-scene"
    (run / "chips").mkdir(parents=True)
    (run / "ships.json").write_bytes(FIXTURE.read_bytes())
    Image.new("RGB", (3, 3), "white").save(run / "chips/real.png")
    (run / "private.json").write_text('{"private": true}')
    (tmp_path / "runs/not-ready").mkdir()
    return tmp_path


def test_scene_enumeration_assets_and_boundaries(web_data):
    app = WebApp(web_data)
    assert app.scenes() == [{"scene_id": "fixture-scene", "acquisition_time": "2026-11-28T04:21:15+00:00"}]
    assert app.get("/")[0:2] == (200, "text/html")
    assert b"Black Sea Watch" in app.get("/")[2]
    assert app.get("/vendor/leaflet/leaflet.js")[0] == 200
    assert app.get("/data/runs/fixture-scene/ships.json")[2] == FIXTURE.read_bytes()
    assert app.get("/data/runs/fixture-scene/chips/real.png")[0:2] == (200, "image/png")
    for path in ["/data/runs/fixture-scene/private.json", "/data/runs/fixture-scene/../fixture-scene/ships.json",
                 "/data/runs/fixture-scene/%2e%2e/fixture-scene/ships.json", "/../config.yaml", "/.env",
                 "/data/runs/fixture-scene/chips/missing.png", "/data/basemap/../../config.yaml"]:
        assert app.get(path)[0] == 404, path
    (web_data / "runs/fixture-scene/chips/real.png").unlink()
    assert app.get("/data/runs/fixture-scene/chips/real.png") == (200, "image/svg+xml", UNAVAILABLE_CHIP)
    (web_data / "runs/fixture-scene/chips/real.png").symlink_to(ROOT / "config.yaml")
    assert app.get("/data/runs/fixture-scene/chips/real.png")[2] == UNAVAILABLE_CHIP


def test_basemap_cache_and_plain_fallback(web_data):
    app = WebApp(web_data)
    assert app.basemap() is None
    source = web_data / "basemap/test-source"
    source.mkdir(parents=True)
    (source / "source.json").write_text(json.dumps({"attribution": "Fixture author", "licence": "CC BY 4.0", "acquisition_year": 2016}))
    assert app.basemap() is None  # metadata alone is not cached imagery
    tile = source / "5/18/11.png"
    tile.parent.mkdir(parents=True)
    Image.new("RGB", (2, 2)).save(tile)
    assert app.basemap() == {"url": "/data/basemap/test-source/{z}/{x}/{y}.png", "min_zoom": 5,
                             "max_zoom": 5, "attribution": "Fixture author", "licence": "CC BY 4.0", "acquisition_year": 2016}
    assert app.get("/data/basemap/test-source/5/18/11.png")[2] == tile.read_bytes()
    assert app.get("/data/basemap/test-source/5/18/12.png") == (200, "image/svg+xml", FALLBACK_TILE)


def test_http_handler_without_binding_socket(web_data):
    class Socket:
        def __init__(self):
            self.output = BytesIO()

        def makefile(self, mode, *args):
            return BytesIO(b"GET /api/scenes HTTP/1.0\r\n\r\n") if mode == "rb" else self.output

        def sendall(self, value):
            self.output.write(value)

    socket = Socket()
    handler_for(WebApp(web_data))(socket, ("127.0.0.1", 0), None)
    headers, body = socket.output.getvalue().split(b"\r\n\r\n", 1)
    assert b"200 OK" in headers
    assert b"Content-Type: application/json" in headers
    assert json.loads(body)[0]["scene_id"] == "fixture-scene"


def test_optional_precomputed_land_provenance(web_data):
    app = WebApp(web_data)
    assert app.land("fixture-scene") is None
    run = web_data / "runs/fixture-scene"
    document = json.loads(FIXTURE.read_text())
    metadata = {key: document[key] for key in ("scene_id", "acquisition_time")}
    collection = dict(metadata, type="FeatureCollection", features=[{
        "type": "Feature", "properties": {}, "geometry": document["scene"]["footprint"]}])
    (run / "demo-land.geojson").write_text(json.dumps(collection))
    summary = dict(metadata, attribution="Fixture coastline, ODbL")
    (run / "demo.summary.json").write_text(json.dumps(summary))
    assert app.land("fixture-scene") == {"collection": collection, "attribution": "Fixture coastline, ODbL"}
    assert json.loads(app.get("/api/land?scene=fixture-scene")[2])["collection"] == collection
    summary["scene_id"] = "different-scene"
    (run / "demo.summary.json").write_text(json.dumps(summary))
    assert app.land("fixture-scene") is None
    assert app.land("../fixture-scene") is None


def test_demo_notifications_endpoints_and_admin_assets(web_data):
    app = WebApp(web_data)
    assert app.get("/admin.html")[0:2] == (200, "text/html")
    assert app.get("/admin")[0:2] == (200, "text/html")
    assert app.get("/sw.js")[0] == 200
    assert app.get("/alerts-data.js")[0] == 200
    assert app.get("/api/notifications/stream")[0:2] == (200, "text/event-stream")

    status, ctype, body = app.get("/api/notifications/history")
    assert (status, ctype) == (200, "application/json")
    assert json.loads(body) == {"notifications": [], "subscribers": 0}

    assert app.post("/api/notifications/push", b"{bad json")[0] == 400
    q = app.hub.subscribe()
    try:
        payload = {"title": "CRITICAL Varna", "body": "1.1 km from KAFOS", "tier_num": 3}
        status, ctype, body = app.post("/api/notifications/push", json.dumps(payload).encode())
        assert (status, ctype) == (200, "application/json")
        res = json.loads(body)
        assert res["delivered_to"] == 1
        assert res["notification"]["title"] == "CRITICAL Varna"
        assert res["notification"]["alert_id"].startswith("BS-")
        assert q.get_nowait()["title"] == "CRITICAL Varna"
    finally:
        app.hub.unsubscribe(q)

    hist = json.loads(app.get("/api/notifications/history")[2])
    assert len(hist["notifications"]) == 1
    assert app.post("/api/notifications/clear", b"")[0] == 200
    assert json.loads(app.get("/api/notifications/history")[2])["notifications"] == []


def test_http_post_handler_without_binding_socket(web_data):
    class Socket:
        def __init__(self, raw_request):
            self.raw_request = raw_request
            self.output = BytesIO()

        def makefile(self, mode, *args):
            return BytesIO(self.raw_request) if mode == "rb" else self.output

        def sendall(self, value):
            self.output.write(value)

    payload = json.dumps({"title": "Socket Push", "body": "Test body"}).encode()
    raw = (
        f"POST /api/notifications/push HTTP/1.0\r\n"
        f"Content-Length: {len(payload)}\r\n"
        f"Content-Type: application/json\r\n\r\n"
    ).encode() + payload
    sock = Socket(raw)
    handler_for(WebApp(web_data))(sock, ("127.0.0.1", 0), None)
    headers, body = sock.output.getvalue().split(b"\r\n\r\n", 1)
    assert b"200 OK" in headers
    assert json.loads(body)["notification"]["title"] == "Socket Push"
