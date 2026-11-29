import json
from pathlib import Path

import pytest

from maris import app_data as data

FIXTURE = json.loads((Path(__file__).parent / "fixtures/app/fixture.json").read_text())
SCENE = FIXTURE["scene"]
FRACTIONAL = json.loads((Path(__file__).parent / "fixtures/app/fractional_summaries.json").read_text())
ROUTE_CREDITS = Path(__file__).parent / "fixtures/app/route_credits.json"


def write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))


@pytest.fixture
def run(tmp_path):
    folder = tmp_path / "runs" / SCENE
    collection = {"type": "FeatureCollection", "scene_id": SCENE, "features": FIXTURE["ships"]}
    for name in ("risk", "match", "detect"):
        write_json(folder / f"{name}.geojson", collection)
    write_json(folder / "match.summary.json", {"scene_id": SCENE, "counts": FIXTURE["summary_counts"]})
    return tmp_path, folder


def test_scene_picker_and_fallback(run):
    root, folder = run
    fallback = root / "runs" / FIXTURE["fallback_scene"]
    write_json(fallback / "detect.geojson", {"type": "FeatureCollection", "features": []})
    (root / "runs" / "unrelated").mkdir()
    assert data.discover_scenes(root) == [
        {"scene_id": SCENE, "has_risk": True},
        {"scene_id": FIXTURE["fallback_scene"], "has_risk": False}]
    loaded = data.load_scene(root, SCENE)
    assert loaded["source"] == "risk.geojson"
    assert loaded["utc"] == "2026-11-27 12:00:00 UTC"
    assert loaded["local"] == "2026-11-27 14:00:00 EET"
    assert loaded["category_counts"] == {"dark": 7, "matched": 9, "ais_only_small": 2}
    assert loaded["missing"] == ["preprocess", "ais_lookup", "alerts"]
    (folder / "risk.geojson").unlink()
    assert data.load_scene(root, SCENE)["source"] == "match.geojson"
    assert data.ship_color({"level": "high"}, False) == "grey"
    (folder / "match.geojson").unlink()
    assert data.load_scene(root, SCENE)["source"] == "detect.geojson"
    (folder / "detect.geojson").unlink()
    assert data.load_scene(root, SCENE)["source"] is None
    assert data.load_scene(root, SCENE)["category_counts"] == FIXTURE["summary_counts"]


def test_empty_and_provenance(run, tmp_path):
    root, folder = run
    assert data.discover_scenes(tmp_path / "absent") == []
    for name in ("../x", "arbitrary", SCENE + ".SAFE"):
        with pytest.raises(ValueError):
            data.load_scene(root, name)
    write_json(folder / "risk.geojson", {"type": "FeatureCollection", "scene_id": FIXTURE["fallback_scene"], "features": []})
    with pytest.raises(ValueError, match="provenance"):
        data.load_scene(root, SCENE)
    write_json(folder / "risk.geojson", {"type": "FeatureCollection", "acquisition_time": "2026-11-27T13:00:00Z", "features": []})
    with pytest.raises(ValueError, match="acquisition_time"):
        data.load_scene(root, SCENE)


@pytest.mark.parametrize("stamp", [
    "2026-11-28T04:21:15.202805Z", "2026-11-28T06:21:15.202805+02:00",
    "2026-11-28T04:21:27.702693+00:00", "2026-11-28T04:21:40Z",
])
def test_fractional_acquisition_inside_product_interval(stamp):
    data.check_provenance({"acquisition_time": stamp}, FRACTIONAL["scene"], "fixture")


@pytest.mark.parametrize("stamp", [
    "2026-11-28T04:21:14.999999Z", "2026-11-28T04:21:40.000001Z",
    "2026-11-28T04:21:15.202805", "invalid",
])
def test_invalid_acquisition_still_refused(stamp):
    with pytest.raises(ValueError):
        data.check_provenance({"acquisition_time": stamp}, FRACTIONAL["scene"], "fixture")


@pytest.mark.parametrize("demo", [False, True])
def test_real_shape_fractional_summaries_in_both_app_modes(tmp_path, monkeypatch, demo):
    import sys
    from streamlit.testing.v1 import AppTest

    scene = FRACTIONAL["scene"]
    folder = tmp_path / "runs" / scene
    for name, summary in FRACTIONAL["summaries"].items():
        write_json(folder / name, summary)
    for name, collection in json.loads(ROUTE_CREDITS.read_text()).items():
        feature = collection["features"][0]
        feature.update(type="Feature", geometry={"type": "LineString", "coordinates": [[0, 0], [1, 1]]})
        write_json(tmp_path / "context" / f"{name}.geojson", {"type": "FeatureCollection", "features": [feature]})
    feature = json.loads(json.dumps(FIXTURE["ships"][0]))
    feature["properties"].update(scene_id=scene, acquisition_time="2026-11-28T04:21:15.202805Z")
    for name in ("detect", "match", "risk"):
        write_json(folder / f"{name}.geojson", {"type": "FeatureCollection", "scene_id": scene,
                   "acquisition_time": "2026-11-28T04:21:15.202805Z", "features": [feature]})
    write_json(folder / "alerts/alerts.json", [])
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["app.py"] + (["--demo", "--scene", scene] if demo else []))
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception and not app.error
    assert app.selectbox[0].value == scene
    if demo:
        assert "Sentinel-1C, 28 Nov 06:21 Sofia, Copernicus" in app.markdown[0].value
        for index in range(1, 5):
            app.button[1].click().run(timeout=20)
            assert not app.exception and not app.error
            assert app.subheader[0].value.startswith(f"{index + 1} / 5")
            if index == 1:
                assert app.metric[0].value == "5"
            if index == 3:
                assert any("Pipelines · [© OpenStreetMap contributors]" in item.value for item in app.caption)
                assert any(item.value == "Cables · illustrative route" for item in app.caption)
        assert any("reasons fallback" in item.value for item in app.markdown)
    else:
        assert next(metric.value for metric in app.metric if metric.label == "matched") == "4"
        assert any("Pipelines · [© OpenStreetMap contributors]" in item.value for item in app.caption)
        assert any(item.value == "Cables · illustrative route" for item in app.caption)


def test_route_credits_follow_only_displayed_features():
    from app import route_credits

    context = json.loads(ROUTE_CREDITS.read_text())
    osm = ("Pipelines · [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) "
           "([ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/))")
    assert route_credits(context) == [
        "Cables · EMODnet Human Activities ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), illustrative route",
        osm,
    ]
    context["cables"]["features"].clear()
    assert route_credits(context) == [osm]


@pytest.mark.parametrize("level,color", [("low", "green"), ("medium", "orange"), ("HIGH", "red"), (None, "grey")])
def test_risk_colors(level, color):
    assert data.ship_color({"level": level}, True) == color


def test_context_real_bundle_and_local_override(run):
    root, _ = run
    layers = data.load_context(root)
    assert layers["cables"]["features"]
    assert len(layers["cables"]["features"]) == 6
    assert all(not f["properties"]["placeholder"]
               and f["properties"]["display_name"].endswith("[approximate]")
               and f["properties"]["source"] == "TeleGeography Submarine Cable Map"
               for f in layers["cables"]["features"])
    assert {f["properties"]["country"] for f in layers["eez"]["features"]} == {
        "BGR", "ROU", "UKR", "RUS", "GEO", "TUR"}
    assert all(not f["properties"]["placeholder"]
               and f["properties"]["display_name"].endswith("[approximate]")
               and f["properties"]["licence"] == "CC BY 4.0"
               for f in layers["eez"]["features"])
    write_json(root / "context/cables.geojson", {"type": "FeatureCollection", "features": []})
    assert data.load_context(root)["cables"]["features"] == []


def test_ais_and_ship_details(run):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from PIL import Image

    root, folder = run
    pq.write_table(pa.Table.from_pylist(FIXTURE["ais"]), folder / "ais_at_scene.parquet")
    ships = data.load_scene(root, SCENE)["ships"]
    positions = data.load_ais(root, SCENE, ships, True)
    assert [(row["lon"], row["lat"], row["matched"]) for row in positions] == [(28.21, 43.81, True), (28.31, 43.71, False)]
    assert all(row["matched"] is None for row in data.load_ais(root, SCENE, ships, False))
    (folder / "chips").mkdir()
    Image.new("RGB", (2, 2), "red").save(folder / "chips/ship-000001.png")
    write_json(folder / "alerts/drafts.json", {"alerts": [
        {"ship_id": "ship-000001", "text": "Draft: review dark vessel near cable."},
        {"ship_id": "ship-000002", "text": "Another ship"}]})
    detail = data.ship_details(root, SCENE, ships["features"][0])
    assert detail["mmsi"] == "no AIS"
    assert detail["length_m"] == 120
    assert detail["chip"].startswith(b"\x89PNG")
    assert detail["alerts"] == ["Draft: review dark vessel near cable."]
    assert detail["reasons"] == FIXTURE["ships"][0]["properties"]["reasons"]
    assert data.safe_asset(folder, "../../secret.png") is None
    assert data.safe_asset(folder, "/etc/passwd") is None
    (folder / "outside").symlink_to(root)
    assert data.safe_asset(folder, "outside/runs/" + SCENE + "/risk.geojson") is not None  # resolves back inside this run
    (root / "outside.txt").write_text("outside")
    assert data.safe_asset(folder, "outside/outside.txt") is None
    bad = dict(FIXTURE["ais"][0], scene_id=FIXTURE["fallback_scene"])
    pq.write_table(pa.Table.from_pylist([bad]), folder / "ais_at_scene.parquet")
    with pytest.raises(ValueError, match="provenance"):
        data.load_ais(root, SCENE, ships, True)


def make_radar(folder):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    radar = FIXTURE["radar"]
    with rasterio.open(folder / "prep.tif", "w", driver="GTiff", width=2, height=2,
                       count=3, dtype="uint8", crs="EPSG:4326",
                       transform=from_origin(radar["west"], radar["north"], .1, .1)) as target:
        target.write(np.array(radar["pixels"], dtype="uint8"))
        target.update_tags(scene_id=SCENE, acquisition_time="2026-11-27T12:00:00+00:00")
    with rasterio.open(folder / "mask.tif", "w", driver="GTiff", width=2, height=2,
                       count=1, dtype="uint8", crs="EPSG:4326",
                       transform=from_origin(radar["west"], radar["north"], .1, .1)) as target:
        target.write(np.ones((2, 2), dtype="uint8"), 1)
        target.update_tags(scene_id=SCENE)



def test_offline_overlay_bounds_pixels_and_read_only_cache(run, monkeypatch):
    import io
    from PIL import Image
    import rasterio

    root, folder = run
    assert data.load_overlay(root, SCENE) is None
    make_radar(folder)
    document = data.prepare_overlay(root, SCENE)
    assert document["bounds"] == [[43.8, 28.0], [44.0, 28.2]]
    assert (document["width"], document["height"]) == (2, 2)
    before = {p.name: p.stat().st_mtime_ns for p in folder.iterdir() if p.is_file()}
    monkeypatch.setattr(rasterio, "open", lambda *a, **k: pytest.fail("cached load must not read raster"))
    overlay = data.load_overlay(root, SCENE)
    image = Image.open(io.BytesIO(overlay["image"]))
    assert list(image.getdata()) == [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 255, 255)]
    assert image.info["scene_id"] == SCENE
    assert data.prepare_overlay(root, SCENE) == document
    assert {p.name: p.stat().st_mtime_ns for p in folder.iterdir() if p.is_file()} == before
    (folder / "prep.tif").touch()
    with pytest.raises(ValueError, match="stale"):
        data.prepare_overlay(root, SCENE)


def test_overlay_cli_and_downsampling(run, monkeypatch, capsys, tmp_path):
    import yaml

    root, folder = run
    make_radar(folder)
    settings = data.load_settings()
    settings["preprocess"]["quicklook_max_px"] = 1
    config = tmp_path / "app-config.yaml"
    config.write_text(yaml.safe_dump(settings))
    monkeypatch.setenv("MARIS_DATA", str(root))
    data.main(["--prepare", "--scene", SCENE, "--config", str(config)])
    assert json.loads(capsys.readouterr().out)["width"] == 1
    assert data.load_overlay(root, SCENE, settings)["bounds"] == [[43.8, 28], [44, 28.2]]


def test_headless_import_and_offline_map_layers(run, monkeypatch):
    import importlib
    import socket
    import pyarrow as pa
    import pyarrow.parquet as pq
    import rasterio

    root, folder = run
    make_radar(folder)
    data.prepare_overlay(root, SCENE)
    pq.write_table(pa.Table.from_pylist(FIXTURE["ais"]), folder / "ais_at_scene.parquet")
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("network forbidden"))
    monkeypatch.setattr(rasterio, "open", lambda *a, **k: pytest.fail("raster computation forbidden in app"))
    monkeypatch.setattr(data, "prepare_overlay", lambda *a, **k: pytest.fail("pitch must not prepare data"))
    app = importlib.import_module("app")
    view = data.load_view(root, SCENE)
    chart = app.build_map(view)
    groups = {child.layer_name: child for child in chart._children.values() if hasattr(child, "layer_name")}
    assert set(groups) == {"Radar quicklook", "Cables", "Pipelines",
                           "EEZs", "Ships by risk", "AIS positions at scene time", "Unmatched AIS (hollow)"}
    assert len(groups["Ships by risk"]._children) == 3
    assert len(groups["AIS positions at scene time"]._children) == 1
    unmatched = next(iter(groups["Unmatched AIS (hollow)"]._children.values()))
    assert unmatched.options["fill"] is False
    assert all(url.startswith("data:") for _, url in chart.default_js + chart.default_css)
    assert not any(type(child).__name__ == "TileLayer" for child in chart._children.values())
    chart.get_root().render()
    script = chart.get_root().script.render()
    assert '"crs": L.CRS.EPSG4326' in script or 'L.CRS.EPSG4326' in script
    assert "28.2" in script and "44.0" in script
    popup = app.detail_html(view["details"]["ship-000001"])
    assert "no AIS" in popup and "120 m" in popup and "Dark +3" in popup
    unsafe = dict(view["details"]["ship-000001"], reasons="<script>alert(1)</script>")
    assert "<script>" not in app.detail_html(unsafe)
    assert "$(" not in script


def test_streamlit_headless_replay_and_partial_scene(run, monkeypatch):
    import socket
    import rasterio
    from streamlit.testing.v1 import AppTest

    root, folder = run
    make_radar(folder)
    data.prepare_overlay(root, SCENE)
    monkeypatch.setenv("MARIS_DATA", str(root))
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("network forbidden"))
    monkeypatch.setattr(rasterio, "open", lambda *a, **k: pytest.fail("raster computation forbidden"))
    monkeypatch.setattr(data, "prepare_overlay", lambda *a, **k: pytest.fail("preparation forbidden"))
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception
    assert not app.error
    assert app.selectbox[0].value == SCENE
    assert [(item.label, item.value) for item in app.metric] == [("dark", "7"), ("matched", "9"), ("ais only small", "2")]
    assert any("14:00:00 EET" in element.value for element in app.markdown)
    assert any("ais_lookup" in element.value for element in app.caption)
    assert {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()} == before
    (folder / "risk.geojson").unlink()
    (folder / "match.geojson").unlink()
    (folder / "match.summary.json").unlink()
    (folder / "app.summary.json").unlink()
    app.run(timeout=20)
    assert not app.exception and not app.error
    assert not app.metric
    assert any("Radar overlay unavailable" in element.value for element in app.info)
    assert any("detect.geojson" in element.value for element in app.caption)


def test_streamlit_empty_state(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest

    monkeypatch.delenv("MARIS_DATA", raising=False)
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception
    assert "Set MARIS_DATA" in app.info[0].value
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    app.run(timeout=20)
    assert not app.exception
    assert "No cached scene runs" in app.info[0].value
