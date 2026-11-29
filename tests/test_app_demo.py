"""Tiny cached runs; expected summary counts intentionally exceed map features."""

import json
from pathlib import Path
import re

import pytest

from maris import app_data as data
from test_app_data import FIXTURE, SCENE, make_radar, write_json

DEMO = json.loads((Path(__file__).parent / "fixtures/app/demo.json").read_text())


@pytest.fixture
def demo_run(tmp_path):
    from PIL import Image
    import pyarrow as pa
    import pyarrow.parquet as pq

    folder = tmp_path / "runs" / SCENE
    for name in ("detect", "match", "risk"):
        features = json.loads(json.dumps(FIXTURE["ships"]))
        if name == "risk":
            for feature, props in zip(features, DEMO["risk_properties"]):
                feature["properties"].update(props)
            features.reverse()  # Ranking must use points, then distance, not file order.
        write_json(folder / f"{name}.geojson", {
            "type": "FeatureCollection", "scene_id": SCENE, "features": features})
        write_json(folder / f"{name}.summary.json", dict(DEMO[f"{name}_summary"], scene_id=SCENE))
    write_json(tmp_path / "scenes.json", [{"product_name": SCENE, "footprint": DEMO["footprint"]}])
    write_json(folder / "alerts/alerts.json", DEMO["alerts"])
    write_json(folder / "alerts/alerts.summary.json", dict(DEMO["alerts_summary"], scene_id=SCENE))
    (folder / "alerts/alert_1.md").write_text(DEMO["draft"])
    (folder / "chips").mkdir()
    Image.new("RGB", (2, 2), "red").save(folder / "chips/ship-000001.png")
    Image.new("RGB", (2, 2), "blue").save(folder / "alerts/chip_1.png")
    pq.write_table(pa.Table.from_pylist(FIXTURE["ais"]), folder / "ais_at_scene.parquet")
    make_radar(folder)
    data.prepare_overlay(tmp_path, SCENE)
    data.prepare_overlay(tmp_path, SCENE, demo=True)
    data.prepare_demo_chip(tmp_path, SCENE)
    return tmp_path, folder


def test_five_cached_steps_and_summary_sources(demo_run):
    root, _ = demo_run
    view = data.load_demo_view(root, SCENE)
    scene, detections, ais, risk, alert = view["steps"]
    assert [step["key"] for step in view["steps"]] == ["scene", "detections", "ais", "risk", "alert"]
    assert all(step["available"] for step in view["steps"])
    assert view["scene_label"] == "Sentinel-1A, 27 Nov 14:00 Sofia, Copernicus"
    assert view["metadata_source"] == "detect.summary.json"
    assert view["footprint"] == {"geometry": DEMO["footprint"], "label": "Scene footprint", "source": "scenes.json"}
    assert scene["ships"]["features"] == []
    assert detections["ship_source"] == "detect.geojson" and detections["radar"]
    assert detections["metrics"] == [{"label": "Radar detections", "value": 31, "source": "detect.summary.json"}]
    assert ais["show_ais"] and ais["ship_source"] == "match.geojson"
    assert ais["metrics"] == [{"label": "matched", "value": 9, "source": "match.summary.json"},
                               {"label": "dark", "value": 7, "source": "match.summary.json"}]
    assert risk["infrastructure"] and risk["ship_source"] == "risk.geojson"
    assert [metric["value"] for metric in risk["metrics"]] == [4, 8, 2]
    assert alert["alert"]["id"] == "ship-000002"
    assert alert["alert"]["text"] == DEMO["draft"]
    assert alert["alert"]["chip"].startswith(b"\x89PNG")
    assert not alert["alert"]["fallback"]
    assert {metric["source"] for metric in alert["metrics"]} == {"risk.summary.json"}


def test_captions_are_editable_and_missing_evidence_is_honest(demo_run):
    root, folder = demo_run
    settings = data.load_settings()
    settings["demo"]["captions"] = {key: f"Judge sentence for {key}." for key, _ in data.DEMO_STEPS}
    view = data.load_demo_view(root, SCENE, settings)
    assert [step["caption"] for step in view["steps"]] == list(settings["demo"]["captions"].values())
    (folder / "detect.summary.json").unlink()
    (folder / "detect.geojson").unlink()
    step = data.load_demo_view(root, SCENE)["steps"][1]
    assert step["metrics"] == [] and step["ships"]["features"] == [] and not step["available"]
    del settings["demo"]["captions"]["risk"]
    with pytest.raises(ValueError, match="demo.captions"):
        data.load_demo_view(root, SCENE, settings)


@pytest.mark.parametrize("empty", [False, True])
def test_missing_or_empty_alerts_fall_back_to_top_risk_reasons(demo_run, empty):
    root, folder = demo_run
    if empty:
        write_json(folder / "alerts/alerts.json", [])
    else:
        (folder / "alerts/alerts.json").unlink()
    alert = data.load_demo_view(root, SCENE)["steps"][4]["alert"]
    assert alert["fallback"] and alert["id"] == "ship-000001"
    assert alert["source"] == "risk.geojson"
    assert alert["text"] == FIXTURE["ships"][0]["properties"]["reasons"]
    assert alert["chip"] == (folder / "chips/ship-000001.png").read_bytes()
    (folder / "risk.geojson").unlink()
    step = data.load_demo_view(root, SCENE)["steps"][4]
    assert step["alert"] is None and not step["available"]


def test_processing_coverage_is_not_mislabelled_as_scene_footprint(demo_run):
    root, folder = demo_run
    (root / "scenes.json").unlink()
    assert "Cached radar coverage" in data.load_demo_view(root, SCENE)["footprint"]["label"]
    write_json(folder / "ais_lookup.summary.json", {"scene_id": SCENE, "scene_source": "explicit_bbox",
                                                  "footprint": DEMO["footprint"]})
    assert data.load_demo_view(root, SCENE)["footprint"]["label"] == "AIS analysis area"
    write_json(folder / "ais_lookup.summary.json", {"scene_id": SCENE, "scene_source": "catalogue",
                                                  "footprint": DEMO["footprint"]})
    assert data.load_demo_view(root, SCENE)["footprint"]["label"] == "Scene footprint"


def test_alert_provenance_and_local_chip_paths(demo_run):
    root, folder = demo_run
    write_json(folder / "alerts/alerts.json", [dict(DEMO["alerts"][0], scene_id=FIXTURE["fallback_scene"])])
    with pytest.raises(ValueError, match="provenance"):
        data.load_demo_view(root, SCENE)
    write_json(folder / "alerts/alerts.json", [dict(DEMO["alerts"][0], chip="../../outside.png")])
    (root / "outside.png").write_bytes(b"not a chip")
    assert data.load_demo_view(root, SCENE)["steps"][4]["alert"]["chip"] is None
    write_json(folder / "alerts/alerts.summary.json", {"scene_id": FIXTURE["fallback_scene"]})
    with pytest.raises(ValueError, match="provenance"):
        data.load_demo_view(root, SCENE)


def test_demo_map_layers_colours_and_offline_assets(demo_run):
    import app
    import folium

    root, _ = demo_run
    view = data.load_demo_view(root, SCENE)
    charts = [app.build_demo_map(view, step) for step in view["steps"][:4]]
    for chart in charts:
        assert all(url.startswith("data:") for _, url in chart.default_js + chart.default_css)
        assert not any(isinstance(child, folium.TileLayer) for child in chart._children.values())
        chart.get_root().render()
    assert any(isinstance(child, folium.GeoJson) for child in charts[0]._children.values())
    assert not any(isinstance(child, folium.CircleMarker) for child in charts[0]._children.values())
    assert any(isinstance(child, folium.raster_layers.ImageOverlay) for child in charts[1]._children.values())
    markers = lambda chart: [child for child in chart._children.values() if isinstance(child, folium.CircleMarker)]
    assert len(markers(charts[1])) == 3
    ais_markers = markers(charts[2])
    assert len(ais_markers) == 5 and ais_markers[-1].options["fill"] is False
    assert [marker.options["color"] for marker in ais_markers[:3]] == ["#a34d2c", "#302d28", "#a8a196"]
    assert {marker.options["color"] for marker in markers(charts[3])} == {"#a34d2c", "#bb815d", "#57534e"}
    rendered = charts[3].get_root().render()
    assert "[approximate]" in rendered
    assert "KAFOS" in rendered and "Kerch Strait Cable" in rendered
    assert "[placeholder]" not in rendered


def test_guided_headless_next_back_and_summary_hovers(demo_run, monkeypatch):
    import sys
    from streamlit.testing.v1 import AppTest

    root, _ = demo_run
    monkeypatch.setenv("MARIS_DATA", str(root))
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo", "--scene", SCENE])
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception and not app.error
    assert app.selectbox[0].value == SCENE
    assert app.subheader[0].value == "1 / 5 · The radar scene"
    assert app.button[0].disabled and not app.button[1].disabled
    assert any('title="detect.summary.json"' in element.value for element in app.markdown)
    for index, title in enumerate(["Radar detections", "Compare with AIS", "Infrastructure and risk", "Draft for review"], 1):
        app.button[1].click().run(timeout=20)
        assert not app.exception and not app.error
        assert app.subheader[0].value == f"{index + 1} / 5 · {title}"
        assert app.caption[0].value == data.load_settings()["demo"]["captions"][data.DEMO_STEPS[index][0]]
        sources = {"detect.summary.json", "match.summary.json", "risk.summary.json", "alerts/alerts.summary.json"}
        assert all(metric.proto.help in sources for metric in app.metric)
        if index == 1:
            assert app.metric[0].value == "31"
        if index == 2:
            assert [(metric.label, metric.value) for metric in app.metric] == [("matched", "9"), ("dark", "7")]
    assert app.button[1].disabled and not app.button[0].disabled
    assert any(DEMO["draft"] in element.value for element in app.markdown)
    assert any('title="alerts/chip_1.png"' in element.value for element in app.markdown)
    app.button[0].click().run(timeout=20)
    assert app.subheader[0].value == "4 / 5 · Infrastructure and risk"


def test_demo_scene_flag_selection_and_scene_change_reset(demo_run, monkeypatch):
    import sys
    from streamlit.testing.v1 import AppTest

    root, _ = demo_run
    fallback = FIXTURE["fallback_scene"]
    write_json(root / "runs" / fallback / "detect.geojson", {"type": "FeatureCollection", "features": []})
    monkeypatch.setenv("MARIS_DATA", str(root))
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo", "--scene", fallback])
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception and not app.error
    assert app.selectbox[0].value == fallback
    app.button[1].click().run(timeout=20)
    assert app.subheader[0].value.startswith("2 / 5")
    app.selectbox[0].select(SCENE).run(timeout=20)
    assert app.subheader[0].value.startswith("1 / 5")
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo", "--scene", "absent"])
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    assert not app.exception
    assert "Requested scene has no cached run" in app.error[0].value


@pytest.mark.parametrize("summaries_available", [True, False])
def test_guided_captions_distinguish_zero_from_unavailable(tmp_path, monkeypatch, summaries_available):
    import sys
    from streamlit.testing.v1 import AppTest

    fixture = json.loads((Path(__file__).parent / "fixtures/app/no_reception.json").read_text())
    folder = tmp_path / "runs" / SCENE
    collection = {"type": "FeatureCollection", "scene_id": SCENE, "features": [fixture["candidate"]]}
    for name in ("detect", "match", "risk"):
        write_json(folder / f"{name}.geojson", collection)
    if summaries_available:
        write_json(folder / "match.summary.json", dict(fixture["match_summary"], scene_id=SCENE))
        write_json(folder / "alerts.summary.json", dict(fixture["alerts_summary"], scene_id=SCENE))
        write_json(folder / "alerts/alerts.json", [])
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo", "--scene", SCENE])
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    for _ in range(2):
        app.button[1].click().run(timeout=20)
    assert not app.exception and not app.error
    assert ("no reports" in app.caption[0].value) is summaries_available
    assert any("No cached AIS positions available" in info.value for info in app.info) is not summaries_available
    if summaries_available:
        assert [(metric.label, metric.value) for metric in app.metric] == [
            ("dark", "0"), ("Unverified (no AIS coverage)", "1")]
    for _ in range(2):
        app.button[1].click().run(timeout=20)
    assert not app.exception and not app.error
    assert app.subheader[0].value == "5 / 5 · Candidate for review"
    assert app.caption[0].value == ("No alert was drafted for this scene." if summaries_available
                                    else "No cached draft is available for this scene.")
    assert any("No AIS reception here at this time" in item.value for item in app.markdown)


def test_scene_option_does_not_change_normal_replay():
    assert not data.demo_options(["--scene", SCENE]).demo
    assert data.demo_options(["--demo"]).scene is None


def test_pitch_toolbar_hides_deploy():
    import streamlit as st

    assert st.get_option("client.toolbarMode") == "viewer"


def make_land(root):
    import numpy as np
    import pyogrio.raw
    from shapely.geometry import shape

    (root / "context").mkdir(exist_ok=True)
    polygon = shape(DEMO["land"])
    pyogrio.raw.write(str(root / "context/land.gpkg"), np.array([polygon.wkb], dtype=object),
                      [], [], driver="GPKG", layer="land", geometry_type="Polygon", crs="EPSG:4326")
    write_json(root / "context/landmask.summary.json", {"attribution": "Fixture land"})


def test_fractional_provenance_across_all_cached_artifacts(demo_run):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import rasterio

    root, folder = demo_run
    stamp = "2026-11-27T12:00:00.202805Z"
    # Same annotation offset as the real GRD summary, on the tiny synthetic pass.
    with rasterio.open(folder / "prep.tif", "r+") as raster:
        raster.update_tags(acquisition_time=stamp)
    (folder / "app.summary.json").unlink()
    (folder / "app.png").unlink()
    data.prepare_overlay(root, SCENE)
    (folder / "demo-radar-focus.summary.json").unlink()
    (folder / "demo-radar-focus.png").unlink()
    data.prepare_overlay(root, SCENE, demo=True)
    make_land(root)
    data.prepare_demo_basemap(root, SCENE, data.load_settings())
    for path in folder.rglob("*"):
        if path.suffix not in {".json", ".geojson"}:
            continue
        document = json.loads(path.read_text())
        records = document if isinstance(document, list) else [document]
        for record in records:
            record["acquisition_time"] = stamp
            for feature in record.get("features", []):
                feature.setdefault("properties", {})["acquisition_time"] = stamp
        write_json(path, document)
    rows = [dict(row, acquisition_time=stamp) for row in FIXTURE["ais"]]
    pq.write_table(pa.Table.from_pylist(rows), folder / "ais_at_scene.parquet")
    # Focus caches now depend on detection/match/AIS inputs as well as the rasters.
    (folder / "demo-radar-focus.summary.json").unlink()
    (folder / "demo-radar-focus.png").unlink()
    data.prepare_overlay(root, SCENE, demo=True)
    for view in (data.load_view(root, SCENE), data.load_demo_view(root, SCENE)):
        assert not view["warnings"]
        assert view["overlay"] and len(view["ais"]) == 2
    assert all(step["available"] for step in view["steps"])
    assert view["land"] and not view["steps"][4]["alert"]["fallback"]


def test_prepare_cli_basemap_cache_and_no_overwrite(demo_run, monkeypatch, capsys):
    root, folder = demo_run
    make_land(root)
    monkeypatch.setenv("MARIS_DATA", str(root))
    data.main(["--prepare", "--scene", SCENE])
    summary = json.loads(capsys.readouterr().out)["basemap"]
    assert summary["count"] == 1
    assert summary["scene_id"] == SCENE
    assert summary["input_files"] == [str(root / "context/land.gpkg")]
    assert summary["thresholds"] == {"land_simplify_degrees": 0.002}
    land = data.load_demo_view(root, SCENE)["land"]
    assert land["attribution"] == "Fixture land"
    # Expected polygon is the hand-drawn fixture rectangle, allowing ring rotation.
    from shapely.geometry import shape
    assert shape(land["collection"]["features"][0]["geometry"]).equals(shape(DEMO["land"]))
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir() if p.is_file()}
    data.main(["--prepare", "--scene", SCENE])
    assert json.loads(capsys.readouterr().out)["basemap"] == summary
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir() if p.is_file()} == before
    (root / "context/land.gpkg").touch()
    with pytest.raises(ValueError, match="stale"):
        data.prepare_demo_basemap(root, SCENE, data.load_settings())
    assert any("stale" in warning for warning in data.load_demo_view(root, SCENE)["warnings"])
    (folder / "demo.summary.json").unlink()
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        data.prepare_demo_basemap(root, SCENE, data.load_settings())


def test_entire_headless_demo_offline_read_only_and_no_remote_assets(demo_run, monkeypatch):
    import base64
    from html.parser import HTMLParser
    import socket
    import sys
    import app as ui
    import pyogrio.raw
    import rasterio
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from maris import landmask

    root, _ = demo_run
    make_land(root)
    data.prepare_demo_basemap(root, SCENE, data.load_settings())
    monkeypatch.setenv("MARIS_DATA", str(root))
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo", "--scene", SCENE])

    def forbidden(*args, **kwargs):
        pytest.fail("Demo must use local precomputed files only")

    for target, name in ((socket, "create_connection"), (socket, "getaddrinfo"),
                         (socket.socket, "connect"), (socket.socket, "connect_ex"),
                         (rasterio, "open"), (pyogrio.raw, "read"), (landmask, "read_land"),
                         (data, "prepare_overlay"), (data, "prepare_demo_basemap"), (data, "prepare_demo_chip")):
        monkeypatch.setattr(target, name, forbidden)
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert st.get_option("browser.gatherUsageStats") is False

    class ActiveAssets(HTMLParser):
        def handle_starttag(self, tag, attrs):
            attributes = dict(attrs)
            if tag in {"script", "img", "iframe", "link"}:
                for attribute in ("src", "href"):
                    if attribute in attributes:
                        assert attributes[attribute].startswith("data:"), (tag, attributes[attribute])

    parser = ActiveAssets()
    view = data.load_demo_view(root, SCENE)
    for step in view["steps"][:4]:
        chart = ui.build_demo_map(view, step)
        parser.feed(chart.get_root().render())
    for _, uri in view["assets"]["css"]:
        css = base64.b64decode(uri.split(",", 1)[1]).decode()
        assert "@import" not in css
        assert not re.search(r"url\(\s*[\"']?(?:https?:)?//", css)
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    for index in range(5):
        assert not app.exception and not app.error
        assert app.subheader[0].value.startswith(f"{index + 1} / 5")
        for element in app.markdown:
            parser.feed(element.value)
        if index < 4:
            app.button[1].click().run(timeout=20)
    assert {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_alert_text_cannot_load_external_images(demo_run, monkeypatch):
    import sys
    from streamlit.testing.v1 import AppTest

    root, folder = demo_run
    (folder / "alerts/alert_1.md").write_text('<img src="https://example.invalid/tracker.png">')
    monkeypatch.setenv("MARIS_DATA", str(root))
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo"])
    app = AppTest.from_file(str(data.ROOT / "app.py")).run(timeout=20)
    for _ in range(4):
        app.button[1].click().run(timeout=20)
    assert not app.exception and not app.error
    assert any("&lt;img" in element.value for element in app.markdown)
    assert not any('<img src="https:' in element.value for element in app.markdown)


def test_demo_radar_masks_excluded_pixels_and_uses_vv_db(demo_run):
    import io
    import numpy as np
    import rasterio
    from PIL import Image

    root, folder = demo_run
    with rasterio.open(folder / "prep.tif") as source:
        profile = dict(source.profile, count=1)
    with rasterio.open(folder / "mask.tif", "w", **profile) as mask:
        mask.write(np.array([[1, 0], [0, 1]], dtype="uint8"), 1)
        mask.update_tags(scene_id=SCENE)
    (folder / "demo-radar-focus.summary.json").unlink()
    (folder / "demo-radar-focus.png").unlink()
    original = (folder / "app.png").read_bytes()
    summary = data.prepare_overlay(root, SCENE, demo=True)
    image = Image.open(io.BytesIO(data.load_overlay(root, SCENE, demo=True)["image"]))
    # Red channel is the fixed-range VV dB channel: white, black, black, white.
    assert list(image.getdata()) == [(255, 255, 255, 255), (0, 0, 0, 0),
                                     (0, 0, 0, 0), (255, 255, 255, 255)]
    assert summary["display_source"] == "prep.tif band 1: VV dB"
    assert summary["thresholds"]["vv_db_range"] == [-25, 0]
    assert (folder / "app.png").read_bytes() == original
    assert data.load_demo_view(root, SCENE)["overlay"]["image"] == (folder / "demo-radar-focus.png").read_bytes()
    (folder / "mask.tif").touch()
    with pytest.raises(ValueError, match="stale"):
        data.load_overlay(root, SCENE, demo=True)


def test_demo_focus_bounds_share_detections_and_observable_ais(demo_run):
    import app
    import folium
    import pyarrow as pa
    import pyarrow.parquet as pq

    root, folder = demo_run
    match = data.read_json(folder / "match.geojson")
    match["features"].append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [40, 46]},
                              "properties": {"mmsi": 999, "category": "not_observable"}})
    write_json(folder / "match.geojson", match)
    pq.write_table(pa.Table.from_pylist(FIXTURE["ais"] + [{"mmsi": 999, "lon": 40, "lat": 46}]),
                   folder / "ais_at_scene.parquet")
    view = data.load_demo_view(root, SCENE)
    # Hand bbox: detections 28.1..28.3 / 43.7..43.9, AIS extends east to 28.31.
    # Five km is ~0.045 deg latitude and ~0.062 deg longitude at 44 N.
    (south, west), (north, east) = view["focus_bounds"]
    assert south == pytest.approx(43.655, abs=.001)
    assert north == pytest.approx(43.945, abs=.001)
    assert west == pytest.approx(28.038, abs=.001)
    assert east == pytest.approx(28.372, abs=.001)
    assert len(view["ais"]) == 2
    for step in view["steps"][1:4]:
        chart = app.build_demo_map(view, step)
        fit = next(child for child in chart._children.values() if isinstance(child, folium.map.FitBounds))
        assert fit.bounds == view["focus_bounds"]
    # No points: use cached radar extent, then the configured AOI.
    assert data.demo_focus_bounds([], [], [[1, 2], [3, 4]], 5000) == [[1, 2], [3, 4]]


@pytest.mark.parametrize("empty", [False, True])
def test_review_step_repeats_risk_counts_even_without_alerts(demo_run, empty):
    root, folder = demo_run
    if empty:
        write_json(folder / "alerts/alerts.json", [])
        write_json(folder / "alerts/alerts.summary.json", {"counts_by_level": {"low": 0, "medium": 0, "high": 0}})
    view = data.load_demo_view(root, SCENE)
    assert view["steps"][4]["metrics"] == view["steps"][3]["metrics"]
    assert {m["source"] for m in view["steps"][4]["metrics"]} == {"risk.summary.json"}


@pytest.mark.parametrize("raw,expected", [
    ("Length 263.879 m +1 = 1, LOW", "Length 264 m +1 = 1, LOW"),
    ("Dark ~99.65 m, 1.456 km from cable", "Dark ~100 m, 1.5 km from cable"),
    ("No AIS within 300 m; another ship within 1000 m offshore", "No AIS within 0.3 km; another ship within 1.0 km offshore"),
    ("Length: 39.2 m; AIS distance 187.8748 m", "Length: 39 m; AIS distance 0.2 km"),
])
def test_display_measurements_round_without_changing_risk(raw, expected):
    assert data.display_measurements(raw) == expected
    assert data.display_measurements([raw]) == [expected]


def test_metric_labels_fit_three_column_rows():
    summary = {"counts": {"suspected_spoofing": 1, "unmatched_radar": 2, "ais_only_small": 3}}
    assert [m["label"] for m in data.demo_metrics(summary, "match.summary.json", "categories")] == [
        "AIS mismatch", "Radar only", "AIS small"]


def test_review_chip_has_nearest_scaling_scale_position_and_time(demo_run):
    import app
    from PIL import Image, PngImagePlugin

    root, folder = demo_run
    write_json(folder / "alerts/alerts.json", [])
    tags = PngImagePlugin.PngInfo()
    tags.add_text("pixel_size_m", "10")
    Image.new("RGB", (64, 64), "gray").save(folder / "chips/ship-000001.png", pnginfo=tags)
    alert = data.load_demo_view(root, SCENE)["steps"][4]["alert"]
    assert alert["position"] == [28.1, 43.9]
    assert alert["position_source"] == "radar"
    assert alert["acquisition_time"] == "2026-11-27T12:00:00+00:00"
    # Native chip: 64 pixels * 10 m = 640 m; 200 m is 31.25% of its width.
    assert alert["chip_display"] == {"scale_bar_m": 200, "scale_fraction": .3125, "embedded_scale": False}
    markup = app.radar_chip_html(alert)
    assert 'width="320"' in markup and 'height="320"' in markup
    assert "image-rendering:pixelated" in markup and "image-rendering:crisp-edges" in markup
    assert "200 m" in markup and "width:31.25%" in markup
    assert "43.90000" in app.alert_position_text(alert)
    assert "28.10000" in app.alert_position_text(alert)
    assert "2026-11-27T12:00:00+00:00" in app.alert_position_text(alert)


def test_demo_palette_has_no_blue_or_cyan_accents(demo_run):
    import app

    root, _ = demo_run
    view = data.load_demo_view(root, SCENE)
    rendered = "".join(app.build_demo_map(view, step).get_root().render() for step in view["steps"][:4])
    for old_colour in ("#167d9a", "#325cbd", "#17becf", "#386078"):
        assert old_colour not in rendered
    assert view["settings"]["demo"]["palette"]["ink"] in rendered


@pytest.mark.parametrize("resolution,expected_long_side", [(25, None), (.01, 12)])
def test_focus_radar_uses_windowed_near_native_reads(demo_run, monkeypatch, resolution, expected_long_side):
    import io
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from PIL import Image

    root, folder = demo_run
    fixture = data.read_json(Path(__file__).parent / "fixtures/app/focus_radar.json")
    settings = data.load_settings()
    settings["demo"].update(focus_padding_m=fixture["padding_m"], radar_resolution_m=resolution,
                             radar_max_px=expected_long_side or 2000)
    feature = {"type": "Feature", "geometry": {"type": "Point", "coordinates": fixture["ship"]},
               "properties": {"id": "test"}}
    for name in ("detect", "match"):
        write_json(folder / f"{name}.geojson", {"type": "FeatureCollection", "features": [feature]})
    (folder / "ais_at_scene.parquet").unlink()
    for name in ("demo-radar-focus.png", "demo-radar-focus.summary.json"):
        (folder / name).unlink()
    (folder / "demo-radar.png").write_bytes(b"old cache image")
    (folder / "demo-radar.summary.json").write_text("{}")
    size = fixture["size_px"]
    profile = dict(driver="GTiff", width=size, height=size, count=3, dtype="uint8", crs="EPSG:4326",
                   transform=from_origin(fixture["west"], fixture["north"], fixture["pixel_degrees"], fixture["pixel_degrees"]))
    with rasterio.open(folder / "prep.tif", "w", **profile) as target:
        target.write(np.full((3, size, size), 128, dtype="uint8"))
    with rasterio.open(folder / "mask.tif", "w", **dict(profile, count=1)) as target:
        sea = np.ones((size, size), dtype="uint8")
        sea[:, :100] = 0
        target.write(sea, 1)
    # A fresh cache must preserve the old scene-wide demo artifacts.
    old = {name: (folder / name).read_bytes() for name in ("demo-radar.png", "demo-radar.summary.json")
           if (folder / name).exists()}
    calls = []
    original_open = rasterio.open

    class Reader:
        def __init__(self, source):
            self.source = source
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self.source.close()
        def __getattr__(self, name):
            if name not in ("read", "dataset_mask"):
                return getattr(self.source, name)
            def read(*args, **kwargs):
                window = kwargs.get("window")
                assert window is not None, "demo reads must use the focus window"
                assert window.width < size / 2 and window.height < size / 2
                calls.append(window)
                return getattr(self.source, name)(*args, **kwargs)
            return read

    monkeypatch.setattr(rasterio, "open", lambda *a, **k: Reader(original_open(*a, **k)))
    summary = data.prepare_overlay(root, SCENE, settings, demo=True)
    assert calls
    assert summary["image"] == "demo-radar-focus.png"
    if expected_long_side:
        assert max(summary["width"], summary["height"]) == expected_long_side
    else:
        assert 7 <= summary["width"] <= 10 and 7 <= summary["height"] <= 10
    (south, west), (north, east) = summary["bounds"]
    assert .0017 < north - south < .0022
    assert .0024 < east - west < .0029
    image = np.asarray(Image.open(io.BytesIO(data.load_overlay(root, SCENE, settings, demo=True)["image"])))
    assert np.all(image[:, :, :3] == 128)
    assert set(np.unique(image[:, :, 3])) == {0, 255}
    assert all((folder / name).read_bytes() == content for name, content in old.items())
    assert data.prepare_overlay(root, SCENE, settings, demo=True) == summary
    settings["demo"]["focus_padding_m"] += 1
    with pytest.raises(ValueError, match="stale"):
        data.load_overlay(root, SCENE, settings, demo=True)


def test_prepared_review_chip_is_320px_nearest_vv_grayscale(demo_run):
    import base64
    import io
    import numpy as np
    from PIL import Image, PngImagePlugin
    import app

    root, folder = demo_run
    write_json(folder / "alerts/alerts.json", [])
    # Native detection chips store VV dB, VH dB, VV-VH as RGB. Only R is VV.
    native = np.zeros((64, 64, 3), dtype="uint8")
    native[:, :, 0] = 51
    native[32, 32] = [204, 80, 255]
    native[:, :, 2] = 255
    tags = PngImagePlugin.PngInfo()
    tags.add_text("pixel_size_m", "10")
    tags.add_text("method", "cfar")
    chip = folder / "chips/ship-000001.png"
    Image.fromarray(native).save(chip, pnginfo=tags)
    before = chip.read_bytes()
    settings = data.load_settings()
    summary = data.prepare_demo_chip(root, SCENE, settings)
    assert summary["width"] == summary["height"] == 320
    assert summary["resampling"] == "nearest"
    alert = data.load_demo_view(root, SCENE)["steps"][4]["alert"]
    markup = app.radar_chip_html(alert)
    encoded = re.search(r'src="data:image/png;base64,([^"]+)"', markup)[1]
    image = np.asarray(Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGB"))
    assert image.shape == (320, 320, 3)
    assert np.all(image[:, :, 0] == image[:, :, 1]) and np.all(image[:, :, 1] == image[:, :, 2])
    assert np.all(image[160:165, 160:165] == 204)  # One native pixel becomes a 5x5 block.
    assert np.all(image[:160] == 51)
    assert "width:31.25%" in markup and "200 m" in markup  # 100 displayed px = 200m.
    assert chip.read_bytes() == before
    assert data.prepare_demo_chip(root, SCENE, settings) == summary
    # A changed source cannot silently display the old prepared chip.
    Image.new("RGB", (64, 64), "black").save(chip, pnginfo=tags)
    changed = data.load_demo_view(root, SCENE)["steps"][4]["alert"]
    assert changed.get("display_chip") is None


def test_alert_embedded_bar_also_has_matching_external_scale():
    import io
    from PIL import Image, PngImagePlugin

    info = PngImagePlugin.PngInfo()
    info.add_text("chip", json.dumps({"scale_bar_m": 200, "chip_size_m": 1000,
                                    "scale_bar_pixels": [50, 450, 150, 450]}))
    content = io.BytesIO()
    Image.new("RGB", (500, 500), "gray").save(content, format="PNG", pnginfo=info)
    assert data.chip_display_metadata(content.getvalue(), 200) == {
        "scale_bar_m": 200, "scale_fraction": .2, "embedded_scale": False}
