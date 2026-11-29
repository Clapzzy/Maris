from copy import deepcopy
import json
from pathlib import Path
import shutil
import zipfile

import pytest

from maris import context


FIXTURES = Path(__file__).parent / "fixtures" / "context"


def route_fixture(config):
    config["aoi"]["bbox"] = [0, 0, 2, 2]
    return ({"cables": (FIXTURES / "routes-emodnet.geojson").read_bytes(),
             "pipelines": b'{"type":"FeatureCollection","features":[]}'},
            (FIXTURES / "routes-osm.json").read_bytes(),
            {"cables": "https://ows.emodnet-humanactivities.eu/cables",
             "pipelines": "https://ows.emodnet-humanactivities.eu/pipelines",
             "osm": "https://overpass.kumi.systems/api/interpreter"})


def telegeography_fixture(config):
    config["aoi"]["bbox"] = [0, 0, 2, 2]
    config["context"]["routes_expected_names"]["cables"] = [
        "Crossing cable", "Disconnected cable", "Mixed cable"]
    return (FIXTURES / "telegeography.geojson").read_bytes()


def test_telegeography_clips_segments_and_preserves_schematic_provenance(config, tmp_path):
    import hashlib
    from shapely.geometry import shape, box

    raw = telegeography_fixture(config)
    doc = context.prepare_telegeography(raw, config, "2026-11-29T08:30:00+00:00")
    assert doc["coverage"] == {
        "names": ["Crossing cable", "Disconnected cable", "Mixed cable"],
        "counts_by_source": {"TeleGeography Submarine Cable Map": 3},
        "missing_expected_names": [], "placeholder_names": []}
    crossing, disconnected, mixed = (shape(f["geometry"]) for f in doc["features"])
    for actual, expected in zip(crossing.coords, [(0, 1), (2, 1)], strict=True):
        assert actual == pytest.approx(expected)
    assert disconnected.geom_type == "MultiLineString"
    for actual, expected in zip(disconnected.geoms, [((0.5, 0.5), (1, 0.5)), ((1, 1.5), (1.5, 1.5))], strict=True):
        for point, expected_point in zip(actual.coords, expected, strict=True):
            assert point == pytest.approx(expected_point)
    for actual, expected in zip(mixed.coords, [(0.5, 0.25), (1.5, 0.25)], strict=True):
        assert actual == pytest.approx(expected)
    for feature in doc["features"]:
        props = feature["properties"]
        assert box(0, 0, 2, 2).covers(shape(feature["geometry"]))
        assert props["source"] == "TeleGeography Submarine Cable Map"
        assert props["licence"] == "CC BY-NC-SA 3.0"
        assert props["approximate"] is True and props["placeholder"] is False
        assert props["route_kind"] == "schematic"
        assert props["raw_sha256"] == hashlib.sha256(raw).hexdigest()
        assert props["source_url"] == config["context"]["cables_telegeography_url"]
        assert props["fetched_at"] == doc["fetched_at"]
    path = tmp_path / "cables.geojson"
    path.write_bytes(context.routes_bytes({"cables": doc}, config)["cables"])
    for original, loaded in zip(doc["features"], context.load_layer(path, "cables"), strict=True):
        assert original["properties"].items() <= loaded["properties"].items()


def test_refresh_cables_cli_archives_bundle_and_replays_cache_offline(config, tmp_path, monkeypatch):
    from io import BytesIO
    import hashlib

    raw = telegeography_fixture(config)
    bundle = tmp_path / "bundled"
    shutil.copytree(context.ROOT / "data_sources", bundle)
    previous = (bundle / "cables.geojson").read_bytes()
    pipeline = (bundle / "pipelines.geojson").read_bytes()
    config["context"]["placeholder_dir"] = str(bundle)
    calls = []

    def fetch(request, timeout):
        calls.append(request.full_url)
        assert timeout == config["context"]["routes_timeout_seconds"]
        return BytesIO(raw)

    monkeypatch.setattr(context, "urlopen", fetch)
    monkeypatch.setattr(context, "load_config", lambda path: config)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["context", "--refresh-cables", "--build"])
    context.main()
    archive = bundle / f"cables-before-telegeography-{hashlib.sha256(previous).hexdigest()}.geojson"
    assert archive.read_bytes() == previous
    assert (bundle / "pipelines.geojson").read_bytes() == pipeline
    assert calls == [config["context"]["cables_telegeography_url"]]
    cache, = (tmp_path / "raw/context/telegeography").iterdir()
    assert (cache / "response.geojson").read_bytes() == raw
    metadata = json.loads((cache / "fetch.json").read_text())
    assert metadata["sha256"] == hashlib.sha256(raw).hexdigest()
    prepared = (bundle / "cables.geojson").read_bytes()
    assert json.loads(prepared)["fetched_at"] == metadata["fetched_at"]
    monkeypatch.setattr(context, "urlopen", lambda *a, **kw: pytest.fail("offline network"))
    context.main()
    assert (bundle / "cables.geojson").read_bytes() == prepared
    summary = json.loads((tmp_path / "context/context.summary.json").read_text())
    assert summary["layers"]["cables"]["names"] == ["Crossing cable", "Disconnected cable", "Mixed cable"]
    assert summary["layers"]["cables"]["placeholder_count"] == 0
    assert summary["layers"]["cables"]["missing_expected_names"] == []


def test_telegeography_reviewed_exclusion_retains_reason_geometry_and_summary(config, tmp_path):
    raw = telegeography_fixture(config)
    config["context"]["cables_telegeography_exclusions"] = {"mixed": "Fixture: outside selected sea"}
    config["context"]["routes_expected_names"]["cables"] = ["Crossing cable", "Disconnected cable"]
    doc = context.prepare_telegeography(raw, config, "fixture-time")
    assert doc["coverage"]["names"] == ["Crossing cable", "Disconnected cable"]
    excluded, = doc["excluded_routes"]
    assert {k: v for k, v in excluded.items() if k != "clipped_geometry"} == {
        "source_id": "mixed", "name": "Mixed cable", "reason": "Fixture: outside selected sea"}
    from shapely.geometry import shape
    for actual, expected in zip(shape(excluded["clipped_geometry"]).coords,
                                [(0.5, 0.25), (1.5, 0.25)], strict=True):
        assert actual == pytest.approx(expected)
    incoming = tmp_path / "context/incoming/cables"
    incoming.mkdir(parents=True)
    (incoming / "selected.geojson").write_bytes(context.routes_bytes({"cables": doc}, config)["cables"])
    summary = context.build(tmp_path, config)["layers"]["cables"]
    assert summary["excluded_routes"] == json.loads(json.dumps([excluded]))
    assert summary["source_provenance"] == [{"input_file": str(incoming / "selected.geojson"),
        "fetched_at": "fixture-time", "raw_sha256": doc["raw_sha256"],
        "source_requests": doc["source_requests"]}]
    assert summary["missing_expected_names"] == []
    assert summary["placeholder_count"] == 0


@pytest.mark.parametrize("exclusions", [[], {"mixed": " "}, {"mixed": None}])
def test_telegeography_exclusions_require_explicit_reasons(config, exclusions):
    raw = telegeography_fixture(config)
    config["context"]["cables_telegeography_exclusions"] = exclusions
    with pytest.raises(ValueError, match="nonempty reasons"):
        context.prepare_telegeography(raw, config, "fixture-time")


def test_telegeography_credit_in_displayed_fixture_web_and_docs(config):
    from app import route_credits

    doc = context.prepare_telegeography(telegeography_fixture(config), config, "fixture-time")
    credit = "Cable routes © TeleGeography Submarine Cable Map (CC BY-NC-SA 3.0), schematic"
    assert route_credits({"cables": doc, "pipelines": {"features": []}}) == [f"Cables · {credit}"]
    assert credit in (context.ROOT / "web/index.html").read_text().split("<footer>")[1].split("</footer>")[0]
    docs = (context.ROOT / "docs/data-sources.md").read_text()
    assert credit in docs
    assert "A commercial product needs a licence from TeleGeography" in docs


def test_bundled_telegeography_six_systems_provenance_and_archived_placeholder(config):
    import hashlib
    from shapely.geometry import box, shape

    root = context.ROOT / config["context"]["placeholder_dir"]
    doc = json.loads((root / "cables.geojson").read_bytes())
    names = {"KAFOS", "Caucasus Cable System", "Georgia-Russia", "Kardesa",
             "Energy Bridge Cable", "Kerch Strait Cable"}
    assert set(config["context"]["routes_expected_names"]["cables"]) == names
    assert {f["properties"]["name"] for f in doc["features"]} == names
    assert doc["coverage"]["placeholder_names"] == doc["coverage"]["missing_expected_names"] == []
    digest = "f965c26f9e015dc27aed01df2116ada937663e979b71abdfea24fd735d22bd64"
    assert doc["raw_sha256"] == {"telegeography": digest}
    assert doc["fetched_at"] == "2026-11-29T08:29:49.203539+00:00"
    assert doc["source_requests"]["telegeography"]["url"] == config["context"]["cables_telegeography_url"]
    for feature in doc["features"]:
        props = feature["properties"]
        assert props["source"] == "TeleGeography Submarine Cable Map"
        assert props["source_id"] and props["raw_sha256"] == digest
        assert props["source_url"] == doc["source_requests"]["telegeography"]["url"]
        assert props["fetched_at"] == doc["fetched_at"]
        assert props["approximate"] is True and props["placeholder"] is False
        assert props["licence"] == "CC BY-NC-SA 3.0" and props["route_kind"] == "schematic"
        assert box(*config["aoi"]["bbox"]).covers(shape(feature["geometry"]))
    excluded, = doc["excluded_routes"]
    assert excluded["name"] == "MedNautilus Submarine System"
    assert excluded["source_id"] == "mednautilus-submarine-system"
    assert "Sea of Marmara" in excluded["reason"]
    assert shape(excluded["clipped_geometry"]).bounds == pytest.approx(
        (28.65358222363096, 40.9, 28.988233700403136, 41.04061756347714))
    old_digest = "9771395dfb6f68287fc36c740b64f07a689ea247ddac1543a8a5c1c4cc4e0973"
    old = (root / f"cables-before-telegeography-{old_digest}.geojson").read_bytes()
    assert hashlib.sha256(old).hexdigest() == old_digest
    assert json.loads(old)["features"][0]["properties"]["placeholder"] is True


def test_replacing_placeholder_changes_proximity_risk_without_changing_ships(config):
    from datetime import datetime, timezone
    from maris import risk, alerts, viewmodel

    raw = telegeography_fixture(config)
    ships = json.loads((FIXTURES / "cable-risk-ships.geojson").read_text())["features"]
    original = deepcopy(ships)
    old_routes = json.loads((FIXTURES.parent / "risk/cables.geojson").read_text())["features"]
    new_routes = context.prepare_telegeography(raw, config, "fixture-time")["features"]
    acquisition = datetime(2026, 11, 29, tzinfo=timezone.utc)

    def score(routes):
        return risk.score_ships(ships, {"cables": routes, "pipelines": [], "zones": []},
                                config["risk"], acquisition)

    before, after = score(old_routes), score(new_routes)
    # Old cable is at longitude 0, over 100 km away. The new source crosses
    # latitude 1: two ships lie on it; the third is over 20 km from any route.
    # Hand sums: matched 0 -> near 3; dark 3 -> dark 3 + near 3; far matched 0.
    assert [(f["properties"]["points"], f["properties"]["level"]) for f in before] == [
        (0, "low"), (3, "medium"), (0, "low")]
    assert [(f["properties"]["points"], f["properties"]["level"]) for f in after] == [
        (3, "medium"), (6, "high"), (0, "low")]
    for feature in after[:2]:
        props = feature["properties"]
        assert props["nearest_infrastructure_name"] == "Crossing cable"
        assert props["nearest_infrastructure_kind"] == "cable"
        assert props["nearest_infrastructure_distance_m"] == pytest.approx(0, abs=0.01)
        assert props["nearest_infrastructure_placeholder"] is False
    assert ships == original
    scene = "S1D_IW_GRDH_1SDV_20261129T041321_20261129T041346_005677_00AE69_5C77"
    for feature in after:
        feature["properties"].update(scene_id=scene, acquisition_time="2026-11-29T04:13:21+00:00")
    document = dict(type="FeatureCollection", scene_id=scene,
                    acquisition_time="2026-11-29T04:13:21+00:00", features=after)
    records = alerts.build_records(document, scene, "MEDIUM", config["match"]["max_distance_m"])
    assert [(r["id"], r["level"], r["nearest_infrastructure_name"]) for r in records] == [
        ("dark-on-route", "high", "Crossing cable"), ("matched-on-route", "medium", "Crossing cable")]
    cards, _ = viewmodel.build_real_ships(document, {"features": original}, None)
    assert {s["id"]: (s["total_points"], s["risk_level"]) for s in cards} == {
        "matched-on-route": (3, "medium"), "dark-on-route": (6, "high"), "matched-far": (0, "low")}


@pytest.mark.parametrize("failure", ["response_limit", "prepared_limit", "missing", "researcher", "tampered"])
def test_refresh_cables_failure_preserves_inputs(config, tmp_path, monkeypatch, failure):
    from io import BytesIO

    raw = telegeography_fixture(config)
    bundle = tmp_path / "bundled"
    bundle.mkdir()
    output = bundle / "cables.geojson"
    output.write_text("previous bundle")
    config["context"]["placeholder_dir"] = str(bundle)
    if failure == "response_limit":
        config["context"]["routes_max_response_bytes"] = 20
    elif failure == "prepared_limit":
        config["context"]["routes_max_bytes"] = 20
    elif failure == "missing":
        config["context"]["routes_expected_names"]["cables"].append("Absent cable")
    elif failure == "researcher":
        incoming = tmp_path / "context/incoming/cables/research.geojson"
        incoming.parent.mkdir(parents=True)
        incoming.write_text("researcher input")
    monkeypatch.setattr(context, "urlopen", lambda *a, **kw: BytesIO(raw))
    if failure == "tampered":
        context.refresh_cables(tmp_path, config)
        output.write_text("previous bundle")
        cache, = (tmp_path / "raw/context/telegeography").iterdir()
        (cache / "response.geojson").write_bytes(raw + b" ")
    with pytest.raises(ValueError):
        context.refresh_cables(tmp_path, config)
    assert output.read_text() == "previous bundle"
    if failure == "researcher":
        assert incoming.read_text() == "researcher input"


def test_route_sources_fixture_metadata_clipping_preference_and_fallback(config, tmp_path):
    from shapely.geometry import shape, box

    emodnet, osm, urls = route_fixture(config)
    # Hand-defined fallback lines; Turkish Stream aliases TurkStream, Blue Stream absent.
    fallbacks = {"pipelines": [{"type": "Feature", "geometry": {
        "type": "LineString", "coordinates": [[0, 0.2], [2, 0.2]]},
        "properties": {"name": name, "source": "placeholder", "placeholder": True}}
        for name in ("TurkStream", "Blue Stream")]}
    docs = context.prepare_routes(emodnet, osm, config, "2026-11-28T00:00:00Z", urls, fallbacks)
    cables = docs["cables"]["features"]
    emodnet_feature, = [f for f in cables if f["properties"]["source"] == "EMODnet Human Activities"]
    osm_feature, = [f for f in cables if f["properties"]["source_id"] == "way/1"]
    # Source EMODnet ends at x=1. OSM fills x>1 without duplicating x<1.
    assert shape(emodnet_feature["geometry"]).bounds == pytest.approx([0, 1, 1, 1])
    assert shape(osm_feature["geometry"]).bounds[0] > 1
    assert shape(osm_feature["geometry"]).bounds[2] == pytest.approx(2)
    for feature in cables:
        assert box(0, 0, 2, 2).covers(shape(feature["geometry"]))
    props = emodnet_feature["properties"]
    assert props["owner"] == "Fixture owner" and props["rfs_year"] == 2008
    assert props["licence"] == "CC BY 4.0" and not props["placeholder"]
    assert {f["properties"]["name"] for f in cables} == {"Fixture cable", "Power cable"}
    assert docs["cables"]["excluded_source_ids"] == ["way/5"]
    pipes = docs["pipelines"]["features"]
    assert {f["properties"]["name"] for f in pipes} == {"Turkish Stream", "Blue Stream"}
    fallback, = [f for f in pipes if f["properties"]["placeholder"]]
    assert fallback["properties"]["name"] == "Blue Stream"
    assert "complete" in fallback["properties"]["fallback_reason"]
    real, = [f for f in pipes if not f["properties"]["placeholder"]]
    assert real["properties"]["osm_ids"] == ["way/2"]
    assert real["properties"]["operator"] == "Fixture operator"
    assert real["properties"]["licence"] == "ODbL 1.0"
    path = tmp_path / "cables.geojson"
    path.write_text(json.dumps(docs["cables"]))
    loaded = context.load_layer(path, "cables")
    assert loaded[0]["properties"]["source"] == "EMODnet Human Activities"
    assert loaded[0]["properties"]["raw_sha256"] == props["raw_sha256"]
    assert loaded[0]["properties"]["source_tags"] == props["source_tags"]
    report = context.routes_report(pipes, "pipelines", config)
    assert report["missing_expected_names"] == ["Blue Stream"]
    assert report["placeholder_names"] == ["Blue Stream"]


@pytest.mark.parametrize("failure", ["truncated", "limit", "remark", "missing_geometry"])
def test_route_rejects_incomplete_sources(config, failure):
    emodnet, osm, urls = route_fixture(config)
    if failure == "truncated":
        doc = json.loads(emodnet["cables"])
        doc["totalFeatures"] = 2
        emodnet["cables"] = json.dumps(doc).encode()
    elif failure == "limit":
        config["context"]["routes_max_features"] = 1
    elif failure == "remark":
        osm = b'{"elements":[],"remark":"runtime error: timeout"}'
    else:
        doc = json.loads(osm)
        del doc["elements"][0]["geometry"]
        osm = json.dumps(doc).encode()
    with pytest.raises((ValueError, KeyError)):
        context.prepare_routes(emodnet, osm, config, "now", urls)


def test_route_relations_keep_disconnected_lines_without_duplicate_members(config):
    from shapely.geometry import shape

    emodnet, osm, urls = route_fixture(config)
    member = json.loads(osm)["elements"][0]
    doc = {"elements": [member, {"type": "relation", "id": 10,
        "tags": member["tags"], "members": [
            {"type": "way", "ref": 1, "geometry": member["geometry"]},
            {"type": "way", "ref": 20, "geometry": [{"lon": 0, "lat": 0.2}, {"lon": 2, "lat": 0.2}]}]}]}
    emodnet["cables"] = b'{"type":"FeatureCollection","features":[]}'
    result = context.prepare_routes(emodnet, json.dumps(doc).encode(), config, "now", urls)
    cable, = result["cables"]["features"]
    assert cable["properties"]["osm_ids"] == ["relation/10"]
    assert shape(cable["geometry"]).geom_type == "MultiLineString"
    assert len(shape(cable["geometry"]).geoms) == 2


@pytest.mark.parametrize('members', [None, [], [{'type': 'way', 'ref': 101}]])
def test_route_memberless_relation_skipped_without_losing_valid_way(config, members):
    from shapely.geometry import shape

    emodnet, _, urls = route_fixture(config)
    doc = json.loads((FIXTURES / 'routes-memberless-osm.json').read_bytes())
    if members is not None:
        doc['elements'][1]['members'] = members
    if members:
        # A populated relation missing member geometry remains an incomplete response.
        with pytest.raises(ValueError, match='missing OSM relation member geometry'):
            context.prepare_routes(emodnet, json.dumps(doc).encode(), config, 'now', urls)
        return
    result = context.prepare_routes(emodnet, json.dumps(doc).encode(), config, 'now', urls)
    pipeline, = result['pipelines']['features']
    assert pipeline['properties']['source_id'] == 'way/101'
    assert not pipeline['properties']['placeholder']
    coords = list(shape(pipeline['geometry']).coords)
    assert len(coords) == 3
    for actual, expected in zip(coords, [(0, 0.5), (1, 1), (2, 0.5)]):
        assert actual == pytest.approx(expected)
    assert result['pipelines']['skipped_source_ids'] == ['relation/8214463']
    assert result['cables']['skipped_source_ids'] == []


def test_route_metric_simplification_keeps_large_bend(config):
    from shapely.geometry import shape

    config["aoi"]["bbox"] = [0, 0, 2, 2]
    geom = context.route_geometry({"type": "LineString", "coordinates": [
        [0.2, 1], [0.4, 1.0001], [0.6, 1], [1, 1.01], [1.8, 1]]}, config)
    # 0.0001 degrees latitude is ~11 m; 0.01 degrees is ~1.1 km.
    coords = list(shape(geom).coords)
    assert len(coords) == 4
    assert coords[2] == pytest.approx([1, 1.01])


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


def test_build_cli_bundled_ignore_placeholders_summary_and_map(tmp_path, config, monkeypatch):
    from PIL import Image

    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr(context, "urlopen", lambda *a, **kw: pytest.fail("offline build used network"))
    monkeypatch.setattr("sys.argv", ["context", "--build"])
    context.main()
    output = tmp_path / "context"
    summary = json.loads((output / "context.summary.json").read_text())
    expected = {"cables": 6, "pipelines": 15, "eez": 6, "ports": 8, "zones": 0, "ignore": 23}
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
        elif layer == "cables":
            assert {f["properties"]["name"] for f in data["features"]} == {
                "KAFOS", "Caucasus Cable System", "Georgia-Russia", "Kardesa",
                "Energy Bridge Cable", "Kerch Strait Cable"}
            assert summary["layers"][layer]["placeholder_count"] == 0
            assert summary["layers"][layer]["missing_expected_names"] == []
            assert summary["layers"][layer]["input_mode"] == "bundled"
            assert summary["layers"][layer]["excluded_routes"][0]["name"] == "MedNautilus Submarine System"
            assert summary["layers"][layer]["source_provenance"][0]["raw_sha256"] == {
                "telegeography": "f965c26f9e015dc27aed01df2116ada937663e979b71abdfea24fd735d22bd64"}
        elif layer == "pipelines":
            assert all(f['properties']['source'] == 'OpenStreetMap'
                       and not f['properties']['placeholder'] for f in data['features'])
            assert summary['layers'][layer]['placeholder_count'] == 0
            assert summary['layers'][layer]['missing_expected_names'] == []
            assert summary['layers'][layer]['counts_by_source'] == {'OpenStreetMap': 15}
        elif layer == "ignore":
            assert all(not f["properties"]["placeholder"] and f["properties"]["source_id"]
                       and f["properties"]["fetched_at"] for f in data["features"])
            assert summary["layers"][layer]["placeholder_count"] == 0
            assert summary["layers"][layer]["input_mode"] == "bundled"
            assert summary["layers"][layer]["counts_by_kind"] == {"platform": 23}
            assert summary["layers"][layer]["missing_expected_names"] == [
                "Galata", "Kavarna", "Lebada", "Midia"]
        else:
            assert all(f["properties"]["source"] == "placeholder" for f in data["features"])
            assert summary["layers"][layer]["placeholder_count"] == count
            assert summary["layers"][layer]["sources"] == (["placeholder"] if count else [])
    ports = json.loads((output / "ports.geojson").read_text())["features"]
    assert {f["properties"]["name"] for f in ports} == {
        "Varna", "Burgas", "Constanta", "Istanbul", "Odesa", "Novorossiysk", "Batumi", "Poti"}
    platforms = json.loads((output / "ignore.geojson").read_text())["features"]
    platform, = [f for f in platforms if f["properties"]["source_id"] == "platforms.1"]
    # Direct EMODnet GetFeature record BG01; deliberately retain its generic name.
    assert platform["geometry"]["coordinates"] == [28.19325, 43.04461]
    assert platform["properties"]["name"] == "GAS PLATFORM"
    assert platform["properties"]["approximate"] is False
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


def ignore_fixture(config, emodnet=None, osm=None):
    return context.prepare_ignore(
        emodnet or (FIXTURES / "ignore-emodnet.geojson").read_bytes(),
        osm or (FIXTURES / "ignore-osm.json").read_bytes(), config,
        "2026-11-28T00:00:00+00:00", {"emodnet": "https://fixture/wfs", "osm": "https://fixture/overpass"})


def test_refresh_ignore_cli_requests_cache_report_and_offline_rebuild(tmp_path, config, monkeypatch, capsys):
    from io import BytesIO
    from urllib.parse import parse_qs, urlsplit

    calls = []

    def fetch(request, timeout):
        calls.append((request, timeout))
        filename = "ignore-emodnet.geojson" if request.data is None else "ignore-osm.json"
        return BytesIO((FIXTURES / filename).read_bytes())

    monkeypatch.setattr(context, "urlopen", fetch)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["context", "--refresh-ignore", "--build"])
    context.main()
    assert len(calls) == 2
    wfs, overpass = [item[0] for item in calls]
    params = parse_qs(urlsplit(wfs.full_url).query)
    assert params["bbox"] == ["27.4,40.9,41.8,46.7,EPSG:4326"]
    assert params["typeName"] == ["emodnet:platforms"]
    assert params["maxFeatures"] == ["1000"]
    query = parse_qs(overpass.data.decode())["data"][0]
    assert "(40.9,27.4,46.7,41.8)" in query
    assert 'nwr["seamark:type"~"^buoy_"]' in query
    assert "out center tags" in query
    assert all(timeout == 45 for _, timeout in calls)
    caches = list((tmp_path / "raw" / "context" / "ignore").iterdir())
    assert len(caches) == 1
    assert (caches[0] / "osm.json").read_bytes() == (FIXTURES / "ignore-osm.json").read_bytes()
    assert (caches[0] / "emodnet.json").read_bytes() == (FIXTURES / "ignore-emodnet.geojson").read_bytes()
    staged = tmp_path / "context" / "incoming" / "ignore" / "sources.geojson"
    assert staged.read_bytes() == (caches[0] / "prepared.geojson").read_bytes()
    output = json.loads((tmp_path / "context" / "ignore.geojson").read_text())
    assert len(output["features"]) == 7
    summary = json.loads((tmp_path / "context" / "context.summary.json").read_text())["layers"]["ignore"]
    assert summary["counts_by_kind"] == {"platform": 4, "buoy": 1, "lighthouse": 1, "light_vessel": 1}
    assert summary["missing_expected_names"] == ["Galata", "Kavarna", "Lebada", "Midia"]
    assert "Fixture platform" in capsys.readouterr().out
    assert summary["input_mode"] == "incoming"
    monkeypatch.setattr(context, "urlopen", lambda *a, **kw: pytest.fail("offline build used network"))
    context.build(tmp_path, config)
    assert json.loads((tmp_path / "context" / "ignore.geojson").read_text()) == output


def test_refresh_ignore_failure_and_existing_input_are_preserved(tmp_path, config, monkeypatch):
    from io import BytesIO

    staged = tmp_path / "context" / "incoming" / "ignore" / "sources.geojson"
    staged.parent.mkdir(parents=True)
    staged.write_text("curated data")
    calls = []

    def fetch(request, timeout):
        calls.append(request)
        if request.data is not None:
            return BytesIO(b'{"elements": [], "remark": "timeout"}')
        return BytesIO((FIXTURES / "ignore-emodnet.geojson").read_bytes())

    monkeypatch.setattr(context, "urlopen", fetch)
    with pytest.raises(ValueError, match="incomplete Overpass"):
        context.refresh_ignore(tmp_path, config)
    assert len(calls) == 2  # no retries
    assert staged.read_text() == "curated data"
    monkeypatch.setattr(context, "urlopen", lambda request, timeout: BytesIO((FIXTURES / (
        "ignore-emodnet.geojson" if request.data is None else "ignore-osm.json")).read_bytes()))
    with pytest.raises(ValueError, match="refusing to overwrite"):
        context.refresh_ignore(tmp_path, config)
    assert staged.read_text() == "curated data"
    assert len(list((tmp_path / "raw" / "context" / "ignore").iterdir())) == 2


def test_ignore_offline_build_clips_multipoints_and_reports_names(tmp_path, config, monkeypatch):
    incoming = tmp_path / "context" / "incoming" / "ignore"
    incoming.mkdir(parents=True)
    document = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {
        "name": "Lebăda", "kind": "platform", "radius_m": 500}, "geometry": {
        "type": "MultiPoint", "coordinates": [[28, 43], [26, 43]]}}]}
    (incoming / "points.geojson").write_text(json.dumps(document))
    monkeypatch.setattr(context, "urlopen", lambda *a, **kw: pytest.fail("offline build used network"))
    summary = context.build(tmp_path, config)
    assert summary["layers"]["ignore"]["missing_expected_names"] == ["Galata", "Kavarna", "Midia"]
    output = json.loads((tmp_path / "context" / "ignore.geojson").read_text())
    assert output["features"][0]["geometry"]["coordinates"] == [[28, 43]]


def test_ignore_invalid_settings_and_byte_limit(config):
    document = ignore_fixture(config)
    config["context"]["ignore_max_bytes"] = 10
    with pytest.raises(ValueError, match="byte limit"):
        context.ignore_bytes(document, config)
    config["context"]["ignore_radius_m"] = float("nan")
    with pytest.raises(ValueError, match="ignore_radius_m"):
        ignore_fixture(config)


def test_ignore_fixture_mobile_units_are_excluded_across_sources(config):
    document = ignore_fixture(config)
    assert len(document["features"]) == 7
    assert {(item["source"], item["source_id"]) for item in document["excluded_mobile"]} == {
        ("EMODnet Human Activities", "platforms.mobile"),
        ("OpenStreetMap", "node/13"), ("OpenStreetMap", "node/14"), ("OpenStreetMap", "node/15")}


def test_bundled_ignore_real_schema_aoi_dedup_and_provenance(config):
    from datetime import datetime
    from itertools import combinations
    from pyproj import Geod

    path = context.ROOT / "data_sources" / "ignore.geojson"
    document = json.loads(path.read_text())
    assert path.stat().st_size < 1_000_000
    assert datetime.fromisoformat(document["fetched_at"]).tzinfo is not None
    features = context.load_layer(path, "ignore")
    assert len(features) == 23
    west, south, east, north = config["aoi"]["bbox"]
    seen_sources = set()
    for feature in features:
        props = feature["properties"]
        lon, lat = feature["geometry"]["coordinates"]
        assert west <= lon <= east and south <= lat <= north
        assert props["kind"] == "platform"
        assert props["placeholder"] is False
        assert props["source_id"] and props["name"]
        assert "operator" in props and props["radius_m"] == 500
        assert props["fetched_at"] == document["fetched_at"]
        assert props["source_records"]
        assert any(record["coordinates"] == [lon, lat]
                   and record["source_id"] == props["source_id"] for record in props["source_records"])
        for record in props["source_records"]:
            seen_sources.add(record["source"])
            assert record["licence"] in {"ODbL 1.0", "CC BY 4.0"}
            assert record["attribution"] and record["source_url"].startswith("https://")
    assert seen_sources == {"OpenStreetMap", "EMODnet Human Activities"}
    geod = Geod(ellps="WGS84")
    assert all(geod.inv(*a["geometry"]["coordinates"], *b["geometry"]["coordinates"])[2] > 200
               for a, b in combinations(features, 2))


def test_ignore_fixture_dedup_clip_schema_and_source_identity(config, tmp_path):
    document = ignore_fixture(config)
    features = document["features"]
    assert len(features) == 7
    assert {f["properties"]["name"] for f in features} == {
        "Fixture platform", "Separate platform", "AOI boundary", "Way platform",
        "Offshore light", "Light vessel", "Large buoy"}
    platform, = [f for f in features if f["properties"]["name"] == "Fixture platform"]
    # At 43 N, 0.001 degree longitude is about 82 m; 0.003 is about 245 m.
    assert platform["geometry"]["coordinates"] == [28.001, 43]
    assert platform["properties"]["operator"] == "Fixture operator"
    assert platform["properties"]["aliases"] == ["Fixture EMODnet", "Fixture platform"]
    assert {r["source_id"] for r in platform["properties"]["source_records"]} == {
        "node/1", "platforms.fixture"}
    assert document["dedup_m"] == 200
    assert document["fetched_at"] == "2026-11-28T00:00:00+00:00"
    path = tmp_path / "ignore.geojson"
    path.write_text(json.dumps(document))
    loaded = context.load_layer(path, "ignore")
    for before, after in zip(features, loaded):
        assert after["properties"] == dict(before["properties"], input_file="ignore.geojson")
        assert after["properties"]["radius_m"] == 500
        assert after["properties"]["placeholder"] is False
    way, = [f for f in loaded if f["properties"]["name"] == "Way platform"]
    assert way["properties"]["approximate"] is True
    assert way["properties"]["position_method"] == "bbox_center"


def test_ignore_dedup_threshold_is_configured(config):
    config["context"]["ignore_dedup_m"] = 50
    assert len(ignore_fixture(config)["features"]) == 8


@pytest.mark.parametrize("change", ["truncated", "limit", "remark", "missing_position"])
def test_ignore_rejects_incomplete_source(config, change):
    emodnet = json.loads((FIXTURES / "ignore-emodnet.geojson").read_text())
    osm = json.loads((FIXTURES / "ignore-osm.json").read_text())
    if change == "truncated":
        emodnet["numberMatched"] = 20
    elif change == "limit":
        config["context"]["ignore_max_features"] = 4
    elif change == "remark":
        osm["remark"] = "runtime error: Query timed out"
    else:
        del osm["elements"][0]["lon"]
    with pytest.raises(ValueError):
        ignore_fixture(config, json.dumps(emodnet), json.dumps(osm))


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


@pytest.mark.parametrize('failure', [None, 'refused', 'http', 'timeout', 'exhausted'])
def test_refresh_routes_ordered_endpoints_and_answered_provenance(tmp_path, config, monkeypatch, failure):
    from io import BytesIO
    from urllib.error import HTTPError, URLError

    emodnet, osm, _ = route_fixture(config)
    primary = 'https://overpass-api.de/api/interpreter'
    mirror = 'https://maps.mail.ru/osm/tools/overpass/api/interpreter'
    config['context']['routes_overpass_url'] = [primary, mirror]
    calls = []

    def fetch(request, timeout):
        calls.append(request.full_url)
        if request.data:
            if failure == 'exhausted' or (failure and request.full_url == primary):
                if failure == 'http':
                    raise HTTPError(primary, 502, 'Bad Gateway', {}, None)
                if failure == 'timeout':
                    raise TimeoutError('timed out')
                raise URLError('connection refused')
            return BytesIO(osm)
        return BytesIO(emodnet['pipelines' if 'pipelines' in request.full_url else 'cables'])

    monkeypatch.setattr(context, 'urlopen', fetch)
    if failure == 'exhausted':
        with pytest.raises(URLError):
            context.refresh_routes(tmp_path, config)
        assert not (tmp_path / 'context' / 'incoming').exists()
    else:
        outputs = context.refresh_routes(tmp_path, config)
        answered = mirror if failure else primary
        for output in outputs.values():
            doc = json.loads(output.read_bytes())
            assert doc['source_requests']['osm']['url'] == answered
            assert all(f['properties']['source_url'] == answered for f in doc['features']
                       if f['properties']['source'] == 'OpenStreetMap')
    assert calls[2:] == ([primary, mirror] if failure else [primary])
    cache, = (tmp_path / 'raw' / 'context' / 'routes').iterdir()
    if failure:
        assert (cache / 'osm.0.request.txt').read_text().startswith(primary + '\n')
        assert (cache / 'osm.0.error.txt').read_text()
    if failure != 'exhausted':
        assert (cache / 'osm.request.txt').read_text().startswith(answered + '\n')


def test_refresh_routes_archives_three_requests_and_builds_offline(tmp_path, config, monkeypatch):
    from io import BytesIO
    from urllib.parse import parse_qs, urlsplit
    from shapely.geometry import shape, box

    emodnet, osm, urls = route_fixture(config)
    calls = []

    def fetch(request, timeout):
        calls.append(request)
        assert timeout == config['context']['routes_timeout_seconds']
        if request.data:
            query = parse_qs(request.data.decode())['data'][0]
            assert 'wr' in query and 'out tags geom' in query
            assert '(0,0,2,2)' in query
            assert 'submarine=yes' in query
            return BytesIO(osm)
        params = parse_qs(urlsplit(request.full_url).query)
        assert params['bbox'] == ['0,0,2,2,EPSG:4326']
        assert params['srsName'] == ['EPSG:4326']
        return BytesIO(emodnet['pipelines' if 'pipelines' in params['typeName'][0] else 'cables'])

    monkeypatch.setattr(context, 'urlopen', fetch)
    outputs = context.refresh_routes(tmp_path, config)
    assert len(calls) == 3
    cache, = (tmp_path / 'raw' / 'context' / 'routes').iterdir()
    assert (cache / 'cables.json').read_bytes() == emodnet['cables']
    assert (cache / 'osm.json').read_bytes() == osm
    prepared = json.loads(outputs['cables'].read_bytes())
    assert len(prepared['source_requests']) == 3
    assert prepared['raw_sha256']['osm']
    assert prepared['coverage']['missing_expected_names'] == [
        'KAFOS', 'Caucasus Cable System', 'Georgia-Russia', 'Kardesa',
        'Energy Bridge Cable', 'Kerch Strait Cable']
    monkeypatch.setattr(context, 'urlopen', lambda *a, **kw: pytest.fail('offline network'))
    summary = context.build(tmp_path, config)
    assert summary['layers']['cables']['input_mode'] == 'incoming'
    assert summary['layers']['cables']['feature_count'] == 3
    assert summary['layers']['cables']['counts_by_source'] == {
        'EMODnet Human Activities': 1, 'OpenStreetMap': 2}
    assert summary['layers']['pipelines']['missing_expected_names'] == ['Blue Stream']
    for layer in ('cables', 'pipelines'):
        for f in json.loads((tmp_path / 'context' / (layer + '.geojson')).read_bytes())['features']:
            assert box(0, 0, 2, 2).covers(shape(f['geometry']))
            assert f['properties']['source'] in {'EMODnet Human Activities', 'OpenStreetMap'}


@pytest.mark.parametrize('failure', ['existing', 'researcher', 'remark', 'byte_limit', 'response_limit'])
def test_refresh_routes_failure_does_not_publish_either_layer(tmp_path, config, monkeypatch, failure):
    from io import BytesIO

    emodnet, osm, urls = route_fixture(config)
    if failure == 'remark':
        osm = b'{"elements":[],"remark":"timeout"}'
    if failure == 'byte_limit':
        config['context']['routes_max_bytes'] = 20
    if failure == 'response_limit':
        config['context']['routes_max_response_bytes'] = 20
    output = tmp_path / 'context' / 'incoming' / 'pipelines'
    if failure in {'existing', 'researcher'}:
        output.mkdir(parents=True)
        (output / ('sources.geojson' if failure == 'existing' else 'research.geojson')).write_text('curated')
    responses = iter([emodnet['cables'], emodnet['pipelines'], osm])
    monkeypatch.setattr(context, 'urlopen', lambda *a, **kw: BytesIO(next(responses)))
    with pytest.raises(ValueError):
        context.refresh_routes(tmp_path, config)
    assert not (tmp_path / 'context' / 'incoming' / 'cables' / 'sources.geojson').exists()
    if failure in {'existing', 'researcher'}:
        path, = output.iterdir()
        assert path.read_text() == 'curated'
    else:
        assert not output.exists()
    cache, = (tmp_path / 'raw' / 'context' / 'routes').iterdir()
    assert (cache / 'cables.request.txt').exists()


def test_refresh_routes_cli_and_bundled_coverage_reports(tmp_path, config, monkeypatch, capsys):
    monkeypatch.setenv('MARIS_DATA', str(tmp_path))
    calls = []
    monkeypatch.setattr(context, 'refresh_routes', lambda data, cfg: calls.append(data) or {})
    monkeypatch.setattr('sys.argv', ['context', '--refresh-routes', '--build'])
    context.main()
    assert calls == [tmp_path]
    summary = json.loads((tmp_path / 'context' / 'context.summary.json').read_bytes())
    assert summary['layers']['cables']['placeholder_names'] == []
    assert summary['layers']['cables']['missing_expected_names'] == []
    assert summary['layers']['pipelines']['missing_expected_names'] == []
    assert summary['layers']['pipelines']['placeholder_count'] == 0
    assert 'Blue Stream' in capsys.readouterr().out
    # A routes refresh that stages nothing keeps the real bundled cables active.
    cables = json.loads((tmp_path / 'context' / 'cables.geojson').read_bytes())
    assert all(not f['properties']['placeholder'] and f['properties']['route_kind'] == 'schematic'
               for f in cables['features'])


def test_bundled_pipeline_routes_cached_source_geometry_and_provenance(config):
    from shapely.geometry import box, shape

    root = context.ROOT / config['context']['placeholder_dir']
    doc = json.loads((root / 'pipelines.geojson').read_bytes())
    # IDs and endpoints read directly from command center's complete raw OSM reply.
    expected_ids = {174153770, 174153771, 650756465, 653266283, 802869198, 802869199,
                    802869200, 853859602, 853882120, 853882121, 853882122, 853882123,
                    853882124, 853942519, 853942520}
    by_id = {f['properties'].get('source_id'): f for f in doc['features']}
    assert set(by_id) == {f'way/{value}' for value in expected_ids}
    assert doc['skipped_source_ids'] == ['relation/8214463']
    assert doc['raw_sha256']['osm'] == '4fc3d113763d28fff429a64ff3f829eb1a0fe32396df7d5ce5bc7a532c8b1db8'
    assert doc['source_requests']['osm']['url'] == 'https://maps.mail.ru/osm/tools/overpass/api/interpreter'
    assert doc['coverage']['missing_expected_names'] == []
    assert doc['coverage']['placeholder_names'] == []
    for feature in doc['features']:
        props = feature['properties']
        assert props['source'] == 'OpenStreetMap' and props['placeholder'] is False
        assert props['source_url'] == doc['source_requests']['osm']['url']
        assert props['raw_sha256'] == doc['raw_sha256']['osm']
        assert props['licence'] == 'ODbL 1.0' and props['fetched_at'].startswith('2026-11-28T')
        assert props['source_tags']['substance'] in {'oil', 'gas'}
        assert box(*config['aoi']['bbox']).covers(shape(feature['geometry']))
    blue = by_id['way/174153770']
    coords = list(shape(blue['geometry']).coords)
    assert len(coords) > 3  # The source's curved alignment replaces a two-point placeholder.
    assert coords[0] == pytest.approx((38.6025019, 44.3520513))
    assert coords[-1] == pytest.approx((36.7106367, 41.3605113))
    assert blue['properties']['operator'] == 'Gazprom'
    assert sum(p.stat().st_size for p in root.glob('cables*.geojson')) + sum(
        p.stat().st_size for p in root.glob('pipelines*.geojson')) < 2_000_000


def test_route_cached_preparation_without_telecom_cables_retains_named_fallbacks(config):
    config['aoi']['bbox'] = [0, 0, 2, 2]
    empty = b'{"type":"FeatureCollection","features":[]}'
    # Tiny cached-response equivalent: one curved way plus one member-less relation.
    osm = (FIXTURES / 'routes-memberless-osm.json').read_bytes()
    fallback = {'type': 'Feature', 'geometry': {'type': 'LineString',
                'coordinates': [[0, 0.2], [2, 0.2]]},
                'properties': {'name': 'Balchik–Poti', 'placeholder': True}}
    result = context.prepare_routes({'cables': empty, 'pipelines': empty}, osm, config,
                                    'cached-time', {'osm': 'https://fixture/answered'}, {'cables': [fallback]})
    cable, = result['cables']['features']
    assert cable['properties']['source'] == 'placeholder'
    assert cable['properties']['name'] == 'Balchik–Poti'
    assert 'No named route' in cable['properties']['fallback_reason']
    pipe, = result['pipelines']['features']
    assert pipe['properties']['source_id'] == 'way/101'
    assert pipe['properties']['fetched_at'] == 'cached-time'


def test_offline_mixed_route_bundle_reports_real_and_placeholder_counts(tmp_path, config, monkeypatch):
    emodnet, osm, urls = route_fixture(config)
    fallback = {'type': 'Feature', 'geometry': {'type': 'LineString',
                'coordinates': [[0, 0.1], [2, 0.1]]},
                'properties': {'name': 'Missing cable', 'placeholder': True}}
    documents = context.prepare_routes(emodnet, osm, config, 'now', urls, {'cables': [fallback]})
    bundles = tmp_path / 'bundles'
    shutil.copytree(config['context']['placeholder_dir'], bundles)
    (bundles / 'cables.geojson').write_bytes(context.routes_bytes(documents, config)['cables'])
    config['context']['placeholder_dir'] = str(bundles)
    monkeypatch.setattr(context, 'urlopen', lambda *a, **kw: pytest.fail('offline build used network'))
    summary = context.build(tmp_path / 'data', config)['layers']['cables']
    assert summary['input_mode'] == 'bundled'
    assert summary['feature_count'] == 4
    assert summary['placeholder_count'] == 1
    assert summary['placeholder_names'] == ['Missing cable']
    assert summary['counts_by_source'] == {'EMODnet Human Activities': 1, 'OpenStreetMap': 2}
