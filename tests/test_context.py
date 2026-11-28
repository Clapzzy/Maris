from copy import deepcopy
import json
from pathlib import Path
import shutil
import zipfile

import pytest

from maris import context


FIXTURES = Path(__file__).parent / "fixtures" / "context"


@pytest.mark.parametrize("suffix", ["geojson", "kml", "kmz", "gpx", "csv"])
def test_five_formats_have_identical_schema(suffix):
    filename = f"cable.{suffix}"
    assert context.load_layer(FIXTURES / filename, "cables") == [{
        "type": "Feature",
        "properties": {"name": "Fixture cable", "owner": "Fixture owner", "source": filename,
                       "input_file": filename, "placeholder": False, "approximate": False},
        "geometry": {"type": "LineString", "coordinates": [[28.0, 43.0], [29.0, 44.0]]},
    }]


def test_ports_csv_and_placeholder_gpx():
    ports = context.load_layer(FIXTURES / "ports.csv", "ports")
    assert [(p["properties"]["name"], p["properties"]["country"], p["geometry"]["coordinates"])
            for p in ports] == [("Varna", "BGR", [27.92, 43.2]), ("Poti", "GEO", [41.67, 42.15])]
    platform, = context.load_layer(FIXTURES / "ignore.gpx", "ignore")
    assert platform["properties"] == {
        "name": "Galata approximation", "kind": "platform", "radius_m": 500,
        "source": "placeholder", "input_file": "ignore.gpx", "placeholder": True,
        "approximate": True,
    }
    assert platform["geometry"]["coordinates"] == [28.27, 43.18]


def test_polygon_kml_preserves_hole():
    zone, = context.load_layer(FIXTURES / "zone.kml", "zones")
    assert zone["properties"]["kind"] == "thin_ais"
    assert zone["geometry"] == {"type": "Polygon", "coordinates": [
        [[28, 43], [30, 43], [30, 45], [28, 45], [28, 43]],
        [[28.5, 43.5], [28.5, 44], [29, 44], [29, 43.5], [28.5, 43.5]],
    ]}


def test_multigeometry_and_gpx_tracks(tmp_path):
    kml = (FIXTURES / "cable.kml").read_text()
    shape = "<LineString><coordinates>28,43 29,44</coordinates></LineString>"
    kml = kml.replace("<LineString><coordinates>28,43,0 29,44,0</coordinates></LineString>",
                      f"<MultiGeometry>{shape}{shape}</MultiGeometry>")
    path = tmp_path / "multi.kml"
    path.write_text(kml)
    assert len(context.load_layer(path, "pipelines")) == 2
    path = tmp_path / "track.gpx"
    path.write_text('<gpx><trk><name>Track</name><trkseg><trkpt lon="28" lat="43"/>'
                    '<trkpt lon="29" lat="44"/></trkseg></trk></gpx>')
    track, = context.load_layer(path, "pipelines")
    assert track["geometry"]["coordinates"] == [[28, 43], [29, 44]]
    assert track["properties"]["owner"] is None


@pytest.mark.parametrize("properties,layer,shape", [
    ({"name": "Zone", "kind": "war_affected"}, "zones",
     {"type": "Polygon", "coordinates": [[[28, 43], [29, 43], [29, 44], [28, 43]]]}),
    ({"name": "Bulgaria", "country": "BGR"}, "eez",
     {"type": "MultiPolygon", "coordinates": [[[[28, 43], [29, 43], [29, 44], [28, 43]]]]}),
    ({"name": "Buoy", "kind": "buoy", "radius_m": 20}, "ignore",
     {"type": "Point", "coordinates": [28, 43]}),
])
def test_layer_fields(properties, layer, shape):
    feature = context.normalise({"properties": properties, "geometry": shape}, layer, "research.geojson")
    assert feature["properties"] == dict(properties, source="research.geojson",
                                         input_file="research.geojson", placeholder=False,
                                         approximate=False)


@pytest.mark.parametrize("change", [
    {"properties": {}},
    {"geometry": {"type": "Point", "coordinates": [28, 43]}},
    {"geometry": {"type": "LineString", "coordinates": [[181, 43], [29, 44]]}},
    {"geometry": {"type": "LineString", "coordinates": [[28, float("nan")], [29, 44]]}},
    {"geometry": {"type": "LineString", "coordinates": [[28, 43]]}},
])
def test_bad_input_names_file(tmp_path, change):
    document = json.loads((FIXTURES / "cable.geojson").read_text())
    document["features"][0].update(deepcopy(change))
    path = tmp_path / "bad.geojson"
    path.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="bad.geojson"):
        context.load_layer(path, "cables")


@pytest.mark.parametrize("properties,layer", [
    ({"name": "Port", "country": "BG"}, "ports"),
    ({"name": "Buoy", "kind": "ship", "radius_m": 10}, "ignore"),
    ({"name": "Buoy", "kind": "buoy", "radius_m": -1}, "ignore"),
    ({"name": "Buoy", "kind": "buoy", "radius_m": "nan"}, "ignore"),
    ({"name": "Buoy", "kind": "buoy"}, "ignore"),
])
def test_invalid_layer_values(properties, layer):
    with pytest.raises(ValueError):
        context.normalise({"properties": properties,
                           "geometry": {"type": "Point", "coordinates": [28, 43]}}, layer, "bad")


def test_empty_kmz_and_unclosed_polygon_rejected(tmp_path):
    path = tmp_path / "empty.kmz"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("readme.txt", "No KML here")
    with pytest.raises(ValueError, match="no KML"):
        context.load_layer(path, "cables")
    with pytest.raises(ValueError, match="closed"):
        context.geometry({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]})


@pytest.fixture
def config():
    return context.load_config(context.ROOT / "config.yaml")


def test_build_cli_placeholders_summary_and_map(tmp_path, config, monkeypatch):
    from PIL import Image

    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["context", "--build"])
    context.main()
    output = tmp_path / "context"
    summary = json.loads((output / "context.summary.json").read_text())
    expected = {"cables": 1, "pipelines": 2, "eez": 6, "ports": 8, "zones": 0, "ignore": 1}
    assert {layer: item["feature_count"] for layer, item in summary["layers"].items()} == expected
    for layer, count in expected.items():
        data = json.loads((output / f"{layer}.geojson").read_text())
        assert data["type"] == "FeatureCollection"
        assert len(data["features"]) == count
        if layer == "eez":
            assert {f["properties"]["country"] for f in data["features"]} == {
                "BGR", "ROU", "UKR", "RUS", "GEO", "TUR"}
            assert all(f["properties"]["name"] and not f["properties"]["placeholder"]
                       and f["properties"]["licence"] == "CC BY 4.0"
                       and "Flanders Marine Institute" in f["properties"]["attribution"]
                       for f in data["features"])
            assert summary["layers"][layer]["placeholder_count"] == 0
            assert summary["layers"][layer]["sources"] == ["eez.geojson"]
            assert summary["layers"][layer]["input_mode"] == "bundled"
        else:
            assert all(f["properties"]["source"] == "placeholder" for f in data["features"])
            assert summary["layers"][layer]["placeholder_count"] == count
            assert summary["layers"][layer]["sources"] == (["placeholder"] if count else [])
    ports = json.loads((output / "ports.geojson").read_text())["features"]
    assert {f["properties"]["name"] for f in ports} == {
        "Varna", "Burgas", "Constanta", "Istanbul", "Odesa", "Novorossiysk", "Batumi", "Poti"}
    platform, = json.loads((output / "ignore.geojson").read_text())["features"]
    assert platform["geometry"]["coordinates"] == [28.27, 43.18]
    assert platform["properties"]["approximate"] is True
    assert summary["thresholds"] == {"bbox": [27.4, 40.9, 41.8, 46.7]}
    assert summary["context_type"] == "static"
    assert summary["runtime_seconds"] >= 0
    assert len(summary["input_files"]) == 6
    with Image.open(output / "context.png") as png:
        assert png.size == (1200, 600)
        assert "placeholder" in png.info["Description"]
        png.verify()


def test_incoming_replaces_only_its_layer_and_bad_build_preserves_outputs(tmp_path, config):
    incoming = tmp_path / "context" / "incoming" / "cables"
    incoming.mkdir(parents=True)
    shutil.copyfile(FIXTURES / "cable.kmz", incoming / "research.kmz")
    summary = context.build(tmp_path, config)
    cables = json.loads((tmp_path / "context" / "cables.geojson").read_text())["features"]
    assert len(cables) == 1
    assert cables[0]["properties"]["name"] == "Fixture cable"
    assert cables[0]["properties"]["source"] == "research.kmz"
    assert summary["layers"]["cables"]["input_mode"] == "incoming"
    assert summary["layers"]["cables"]["placeholder_count"] == 0
    assert summary["layers"]["ports"]["placeholder_count"] == 8
    before = {p.name: p.read_bytes() for p in (tmp_path / "context").iterdir() if p.is_file()}
    (incoming / "broken.geojson").write_text('{"type":"FeatureCollection","features":[{}]}')
    with pytest.raises(ValueError, match="broken.geojson"):
        context.build(tmp_path, config)
    after = {p.name: p.read_bytes() for p in (tmp_path / "context").iterdir() if p.is_file()}
    assert after == before


def test_explicit_empty_layer_and_no_maris_data(tmp_path, config, monkeypatch):
    incoming = tmp_path / "context" / "incoming" / "ignore"
    incoming.mkdir(parents=True)
    (incoming / "empty.geojson").write_text('{"type":"FeatureCollection","features":[]}')
    summary = context.build(tmp_path, config)
    assert summary["layers"]["ignore"]["feature_count"] == 0
    assert summary["layers"]["ignore"]["input_mode"] == "incoming"
    from maris import scene_id
    monkeypatch.delenv("MARIS_DATA", raising=False)
    monkeypatch.setattr(scene_id, "ROOT", tmp_path)
    calls = []
    monkeypatch.setattr(context, "build", lambda *args: calls.append(args) or {"layers": {}})
    monkeypatch.setattr("sys.argv", ["context", "--build"])
    context.main()
    assert calls[0][0] == tmp_path / "data"


@pytest.fixture
def eez_config(config):
    config["aoi"]["bbox"] = [0, 0, 2, 2]
    config["context"]["eez_countries"] = ["BGR", "ROU"]
    return config


def test_eez_fixture_clips_simplifies_and_preserves_source_claims(eez_config, tmp_path):
    from shapely.geometry import Polygon, box, shape

    raw = (FIXTURES / "eez-wfs.geojson").read_bytes()
    result = context.prepare_eez(raw, eez_config, "https://geo.vliz.be/fixture")
    bulgaria, romania = result["features"]
    # Hand calculation: clipped 1 x 2 rectangle minus 0.5 x 0.5 hole = 1.75.
    expected = Polygon([(0, 0), (1, 0), (1, 2), (0, 2)], holes=[
        [(0.25, 0.25), (0.25, 0.75), (0.75, 0.75), (0.75, 0.25)]])
    assert shape(bulgaria["geometry"]).equals(expected)
    assert shape(bulgaria["geometry"]).area == 1.75
    assert shape(romania["geometry"]).equals(box(1, 0, 2, 2))
    assert len(romania["geometry"]["coordinates"][0]) == 5  # redundant vertex removed
    props = bulgaria["properties"]
    assert props["name"] == "Fixture overlapping claim"
    assert props["sovereign_claims"] == ["BGR", "ROU"]
    assert props["boundary_type"] == "Overlapping claim"
    assert props["source_url"] == "https://geo.vliz.be/fixture"
    assert props["licence"] == "CC BY 4.0"
    assert props["approximate"] is True and props["placeholder"] is False
    path = tmp_path / "eez.geojson"
    path.write_bytes(context.eez_bytes(result, eez_config))
    loaded = context.load_layer(path, "eez")
    for before, after in zip(result["features"], loaded):
        for key in before["properties"].keys() - {"source"}:
            assert after["properties"][key] == before["properties"][key]
        assert after["properties"]["source"] == "eez.geojson"


def test_download_eez_one_request_cache_and_no_overwrite(tmp_path, eez_config, monkeypatch):
    from io import BytesIO
    from urllib.parse import parse_qs, urlsplit

    raw = (FIXTURES / "eez-wfs.geojson").read_bytes()
    calls = []

    def fetch(url, timeout):
        calls.append((url, timeout))
        return BytesIO(raw)

    monkeypatch.setattr(context, "urlopen", fetch)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr(context, "load_config", lambda path: eez_config)
    monkeypatch.setattr("sys.argv", ["context", "--download-eez", "--build"])
    context.main()
    path = tmp_path / "context" / "incoming" / "eez" / "marine_regions.geojson"
    assert context.download_eez(tmp_path, eez_config) == path
    assert len(calls) == 1
    params = parse_qs(urlsplit(calls[0][0]).query)
    assert params["typeName"] == ["MarineRegions:eez"]
    assert params["srsName"] == ["EPSG:4326"]
    assert params["CQL_FILTER"] == [
        "BBOX(the_geom,0,0,2,2,'EPSG:4326') AND iso_ter1 IN ('BGR','ROU')"]
    assert next((tmp_path / "raw" / "context").glob("*/response.geojson")).read_bytes() == raw
    output = json.loads((tmp_path / "context" / "eez.geojson").read_text())
    assert [f["properties"]["country"] for f in output["features"]] == ["BGR", "ROU"]
    path.write_text("curated researcher input")
    with pytest.raises(ValueError, match="refusing to overwrite"):
        context.download_eez(tmp_path, eez_config)
    assert path.read_text() == "curated researcher input"
    assert len(calls) == 1


def test_incomplete_or_oversized_eez_is_rejected(eez_config):
    document = json.loads((FIXTURES / "eez-wfs.geojson").read_bytes())
    document["totalFeatures"] = 3
    with pytest.raises(ValueError, match="incomplete"):
        context.prepare_eez(json.dumps(document).encode(), eez_config, "fixture")
    document["totalFeatures"] = 2
    eez_config["context"]["eez_countries"].append("UKR")
    with pytest.raises(ValueError, match="every configured country"):
        context.prepare_eez(json.dumps(document).encode(), eez_config, "fixture")
    eez_config["context"]["eez_max_bytes"] = 10
    with pytest.raises(ValueError, match="byte limit"):
        context.eez_bytes(document, eez_config)


def test_bundled_eez_is_real_valid_clipped_and_under_one_mb(config):
    from shapely.geometry import box, shape

    source = context.ROOT / "data_sources" / "eez.geojson"
    assert sum(p.stat().st_size for p in source.parent.iterdir() if p.is_file()) < 1_000_000
    features = json.loads(source.read_bytes())["features"]
    assert {f["properties"]["country"] for f in features} == {"BGR", "ROU", "UKR", "RUS", "GEO", "TUR"}
    extent = box(*config["aoi"]["bbox"])
    for feature in features:
        geom = shape(feature["geometry"])
        props = feature["properties"]
        assert geom.is_valid and geom.area > 0 and extent.covers(geom)
        assert props["source"] != "placeholder" and props["placeholder"] is False
        assert props["source_url"].startswith("https://geo.vliz.be/geoserver/MarineRegions/wfs?")
        assert props["licence"] == "CC BY 4.0"
        assert "Flanders Marine Institute" in props["attribution"]
    ukraine, = [f for f in features if f["properties"]["country"] == "UKR"]
    assert ukraine["properties"]["sovereign_claims"] == ["RUS", "UKR"]
