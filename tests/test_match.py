import json
import math
import os
from pathlib import Path
import subprocess
import sys

from PIL import Image
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import rasterio
from rasterio.transform import from_origin
import yaml

from maris import match
from maris.ais_lookup import OUTPUT_SCHEMA
from maris.preprocess import scene_metadata


FIXTURES = Path(__file__).parent / "fixtures" / "match"
KM_PER_DEGREE = 111.195080233533
SCENE = "S1A_IW_GRDH_1SDV_20261127T195959_20261127T200001_061234_07ABCD_1234"
TARGET = match.utc_time("2026-11-27T20:00:00Z")


@pytest.fixture
def settings():
    return match.load_settings()


def radar(identifier, km):
    return dict(type="Feature", id=identifier,
                properties=dict(id=identifier, length_m=90, chip_path=f"chips/{identifier}.png"),
                geometry=dict(type="Point", coordinates=[km / KM_PER_DEGREE, 0]))


def ais(mmsi, km, length):
    return dict(mmsi=mmsi, lon=km / KM_PER_DEGREE, lat=0, length=length)


def context(km, radius):
    return dict(type="Feature", properties=dict(name="fixture", radius_m=radius),
                geometry=dict(type="Point", coordinates=[km / KM_PER_DEGREE, 0]))


def case(name):
    fixture = json.loads((FIXTURES / "cases.json").read_text())[name]
    return fixture, [radar(*row) for row in fixture["radar"]], [ais(*row) for row in fixture["ais"]]


def write_mask(path):
    fixture = json.loads((FIXTURES / "mask.json").read_text())
    pixels = np.array(fixture["pixels"], dtype="uint8")
    with rasterio.open(path, "w", driver="GTiff", count=1, dtype="uint8",
                       width=pixels.shape[1], height=pixels.shape[0], crs="EPSG:4326",
                       nodata=fixture["nodata"], transform=from_origin(
                           fixture["west"], fixture["north"],
                           fixture["pixel_degrees"], fixture["pixel_degrees"])) as target:
        target.write(pixels, 1)
        target.update_tags(**scene_metadata(SCENE))
    return fixture


def test_mask_membership_uses_only_point_windows(tmp_path, monkeypatch):
    path = tmp_path / "mask.tif"
    fixture = write_mask(path)
    real_open = rasterio.open
    reads = []

    class PointReadsOnly:
        def __init__(self, *args, **kwargs):
            self.source = real_open(*args, **kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def __getattr__(self, name):
            return getattr(self.source, name)

        def read(self, *args, **kwargs):
            window = kwargs["window"]
            assert window.width == window.height == 1
            assert kwargs["masked"] is True
            reads.append(window)
            return self.source.read(*args, **kwargs)

    monkeypatch.setattr(match.rasterio, "open", PointReadsOnly)
    assert match.ais_observability(path, fixture["positions"], scene_metadata(SCENE)) == [
        row["observable"] for row in fixture["positions"]]
    assert len(reads) == 3  # Only in-bounds positions read a pixel.
    assert match.ais_observability(path, [], scene_metadata(SCENE)) == []


def test_mask_reprojects_wgs84_positions(tmp_path):
    path = tmp_path / "mask.tif"
    with rasterio.open(path, "w", driver="GTiff", count=1, dtype="uint8",
                       width=1, height=1, crs="EPSG:3857",
                       transform=from_origin(0, 1000, 1000, 1000)) as target:
        target.write(np.ones((1, 1), dtype="uint8"), 1)
        target.update_tags(**scene_metadata(SCENE))
    # At the equator .005 degrees is about 557 m; 1 degree is outside.
    assert match.ais_observability(path, [dict(lon=.005, lat=.005), dict(lon=1, lat=1)],
                                   scene_metadata(SCENE)) == [True, False]


@pytest.mark.parametrize("observable_present", [False, True])
def test_unobservable_ais_cannot_pair_hide_dark_or_search_spoof_neighbours(
        tmp_path, settings, observable_present, monkeypatch):
    path = tmp_path / "mask.tif"
    fixture = write_mask(path)
    detection = radar("sea", 0)
    detection["geometry"]["coordinates"] = [27.4499, 42.485]
    reports = [dict(mmsi=index + 1, length=length, lon=27.455, lat=42.485)
               for index, length in enumerate([80, 20, None, 30])]
    if observable_present:
        reports.append(dict(mmsi=5, length=80, **{
            key: fixture["positions"][0][key] for key in ("lon", "lat")}))
    original_distance = match.distance_matrix
    searches = []

    def track_distances(first, second):
        searches.append(list(second))
        return original_distance(first, second)

    monkeypatch.setattr(match, "distance_matrix", track_distances)
    result = match.match_features([detection], reports, settings,
                                  ais_observable=match.ais_observability(
                                      path, reports, scene_metadata(SCENE)))
    by_id = {item["id"]: item["properties"] for item in result}
    assert by_id["sea"]["category"] == ("matched" if observable_present else "no_ais_coverage")
    assert by_id["sea"]["mmsi"] == (5 if observable_present else None)
    assert by_id["sea"].get("nearest_ais_mmsi") == (5 if observable_present else None)
    assert all((27.455, 42.485) not in positions for positions in searches)
    for index in range(1, 5):
        props = by_id[f"ais-{index}"]
        assert props["category"] == "not_observable"
        assert props["nearest_unmatched_radar_id"] is None
        assert props["nearest_unmatched_radar_distance_m"] is None
        assert props["distance_m"] is None


@pytest.mark.parametrize("name", ["categories", "competition", "global", "outside_gate"])
def test_hand_placed_categories_and_hungarian_pairing(settings, name):
    fixture, detections, reports = case(name)
    before = json.dumps([detections, reports])
    result = match.match_features(detections, reports, settings,
                                  ports=[context(*row) for row in fixture.get("ports", [])],
                                  ignore=[context(*row) for row in fixture.get("ignore", [])])
    assert {item["id"]: item["properties"]["category"] for item in result} == fixture["expected"]
    assert json.dumps([detections, reports]) == before
    by_id = {item["id"]: item["properties"] for item in result}
    if name == "categories":
        assert by_id["match"]["distance_m"] == pytest.approx(500)
        assert by_id["match"]["mmsi"] == 271000001
        assert by_id["match"]["chip_path"] == "chips/match.png"
        assert by_id["ais-271000002"]["length_unknown"] is False
        assert by_id["ais-271000003"]["length_unknown"] is True
        spoof = by_id["ais-271000004"]
        assert spoof["nearest_unmatched_radar_id"] == "silent"
        assert spoof["nearest_unmatched_radar_distance_m"] == pytest.approx(10000)
    elif name == "competition":
        assert by_id["closer"]["distance_m"] == pytest.approx(100)
        assert by_id["farther"]["nearest_ais_distance_m"] == pytest.approx(900)
        assert by_id["farther"]["mmsi"] is None
    elif name == "global":
        assert [by_id[name]["mmsi"] for name in ("first", "second")] == [271000001, 271000002]
        assert sum(item["distance_m"] for item in by_id.values()) == pytest.approx(1900)


def test_assignment_maximizes_pairs_inside_gate_before_minimizing_distance(settings):
    fixture = json.loads((FIXTURES / "gated_assignment.json").read_text())
    detections = [radar(str(index), east) for index, (east, _) in enumerate(fixture["radar_km"])]
    for detection, (_, north) in zip(detections, fixture["radar_km"]):
        detection["geometry"]["coordinates"][1] = north / KM_PER_DEGREE
    reports = [dict(ais(271000001 + index, east, fixture["ais_length_m"]),
                    lat=north / KM_PER_DEGREE)
               for index, (east, north) in enumerate(fixture["ais_km"])]
    # Raw minimum is 0 + ~2121 m, with only one feasible pair. The crossed
    # assignment has two feasible 1500 m pairs and must win at the 2000 m gate.
    result = match.match_features(detections, reports, settings)
    assert len(result) == 2
    assert [item["properties"]["category"] for item in result] == ["matched", "matched"]
    assert [item["properties"]["mmsi"] for item in result] == fixture["expected_mmsis"]
    assert [item["properties"]["distance_m"] for item in result] == pytest.approx(
        fixture["expected_distances_m"])


def test_distance_at_equator_high_latitude_and_antimeridian():
    # Quarter circumference, and 1 degree east at equator/60 N.
    values = match.distance_matrix([[0, 0], [0, 60], [179.99, 0]],
                                   [[90, 0], [1, 0], [1, 60], [-179.99, 0]])
    assert values[0, 0] == pytest.approx(10007557.221018)
    assert values[0, 1] == pytest.approx(111195.080234)
    assert values[1, 2] == pytest.approx(55597.01, abs=0.01)
    assert values[2, 3] == pytest.approx(2223.901605)


@pytest.mark.parametrize("radars,reports,categories", [
    ([], [], []), ([radar("r", 0)], [], ["no_ais_coverage"]),
    ([], [ais(1, 0, None), ais(2, 1, 100)], ["ais_only_small", "ais_only"]),
])
def test_empty_inputs(settings, radars, reports, categories):
    result = match.match_features(radars, reports, settings)
    assert [item["properties"]["category"] for item in result] == categories


def test_spoofing_requires_unmatched_radar(settings):
    result = match.match_features([radar("r", 0)], [ais(1, 0.1, 80), ais(2, 0.2, 80)], settings)
    assert [item["properties"]["category"] for item in result] == ["matched", "ais_only"]
    assert result[1]["properties"]["nearest_unmatched_radar_id"] is None


def test_context_precedence_multipoint_and_matched_in_port(settings):
    point = context(0, 500)
    multipoint = dict(point, geometry=dict(type="MultiPoint", coordinates=[[0, 0], [30, 0]]))
    result = match.match_features([radar("r", 0)], [], settings, ports=[point], ignore=[multipoint])
    assert result[0]["properties"]["category"] == "ignored"
    result = match.match_features([radar("r", 0)], [ais(1, 0, 80)], settings, ports=[point])
    assert result[0]["properties"]["category"] == "matched"


def test_configurable_distance_length_and_context_thresholds(settings):
    custom = dict(settings, max_distance_m=2200, port_radius_m=400,
                  small_length_m=30, spoof_min_length_m=70, spoof_radius_m=9000)
    _, radars, reports = case("outside_gate")
    assert match.match_features(radars, reports, custom)[0]["properties"]["category"] == "matched"
    result = match.match_features([radar("r", 0)], [ais(1, 10, 60), ais(2, 100, 25)],
                                  custom, ports=[context(.5, None)])
    assert [item["properties"]["category"] for item in result] == ["no_ais_coverage", "ais_only", "ais_only_small"]
    result = match.match_features([radar("r", 0)], [ais(1, 10, 80)], custom)
    assert result[-1]["properties"]["category"] == "ais_only"


@pytest.mark.parametrize("km,expected", [(1.99999, "matched"), (2.00001, "no_ais_coverage")])
def test_pairing_gate_near_boundary(settings, km, expected):
    result = match.match_features([radar("r", 0)], [ais(1, km, 80)], settings)
    assert result[0]["properties"]["category"] == expected


@pytest.mark.parametrize("length,expected", [(24.99, "ais_only_small"), (25, "ais_only"),
                                           (50, "ais_only"), (50.01, "suspected_spoofing")])
def test_strict_length_boundaries_near_unmatched_radar(settings, length, expected):
    result = match.match_features([radar("r", 0)], [ais(1, 10, length)], settings)
    assert result[-1]["properties"]["category"] == expected


@pytest.mark.parametrize("km,expected", [(19.99999, "suspected_spoofing"), (20.00001, "ais_only")])
def test_spoofing_distance_boundary(settings, km, expected):
    result = match.match_features([radar("r", 0)], [ais(1, km, 80)], settings)
    assert result[-1]["properties"]["category"] == expected


@pytest.mark.parametrize("layer,km,expected", [("ports", .99999, "port"),
                                              ("ports", 1.00001, "no_ais_coverage"),
                                              ("ignore", .49999, "ignored"),
                                              ("ignore", .50001, "no_ais_coverage")])
def test_context_distance_boundaries(settings, layer, km, expected):
    result = match.match_features([radar("r", 0)], [], settings, **{layer: [context(km, 500)]})
    assert result[0]["properties"]["category"] == expected


@pytest.mark.parametrize("length", [0, -1, math.nan, math.inf])
def test_invalid_lengths_are_not_silently_small(settings, length):
    with pytest.raises(ValueError, match="length"):
        match.match_features([], [ais(1, 0, length)], settings)


def test_invalid_positions_ids_and_context(settings):
    for point in ([181, 0], [0, 91], [math.nan, 0], [0, 0, 0]):
        with pytest.raises(ValueError):
            match.coordinates(point)
    with pytest.raises(ValueError, match="unique"):
        match.match_features([radar("r", 0)] * 2, [], settings)
    with pytest.raises(ValueError, match="MMSI"):
        match.match_features([], [ais(1, 0, 80)] * 2, settings)
    with pytest.raises(ValueError, match="radius_m"):
        match.match_features([], [], settings, ignore=[context(0, None)])


@pytest.mark.parametrize("key,value", [("max_distance_m", 0), ("port_radius_m", -1),
                                      ("spoof_radius_m", math.inf), ("small_length_m", True),
                                      ("marker_size", math.nan), ("small_length_m", 50),
                                      ("colours", {"dark": "nonsense"})])
def test_invalid_settings(tmp_path, settings, key, value):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({"match": dict(settings, **{key: value})}))
    with pytest.raises(ValueError, match="match"):
        match.load_settings(path)


def write_inputs(data, name="categories", with_context=True):
    fixture, detections, reports = case(name)
    metadata = scene_metadata(SCENE)
    run = data / "runs" / SCENE
    run.mkdir(parents=True)
    for detection in detections:
        detection["properties"].update(metadata)
    (run / "detect.geojson").write_text(json.dumps(dict(
        type="FeatureCollection", **metadata, features=detections)))
    rows = [dict(row, scene_id=SCENE, acquisition_time_utc=TARGET,
                 method="interpolated", seconds_to_nearest_report=0, report_count=1,
                 sog=0, cog=None, name="fixture", ship_type=80) for row in reports]
    table = pa.Table.from_pylist(rows, schema=OUTPUT_SCHEMA).replace_schema_metadata({
        b"scene_id": SCENE.encode(), b"acquisition_time_utc": TARGET.isoformat().encode(),
        b"length_units": b"metres"})
    pq.write_table(table, run / "ais_at_scene.parquet")
    # Existing equatorial fixtures span 0..900 km, entirely observable.
    with rasterio.open(run / "mask.tif", "w", driver="GTiff", count=1, dtype="uint8",
                       width=11, height=2, crs="EPSG:4326",
                       transform=from_origin(-1, 1, 1, 1)) as target:
        target.write(np.ones((2, 11), dtype="uint8"), 1)
        target.update_tags(**metadata)
    if with_context:
        (data / "context").mkdir()
        for layer in ("ports", "ignore"):
            features = [context(*row) for row in fixture.get(layer, [])]
            (data / "context" / f"{layer}.geojson").write_text(json.dumps(
                dict(type="FeatureCollection", source="placeholder", features=features)))
    return run, fixture


@pytest.fixture
def scene_files(tmp_path):
    run, fixture = write_inputs(tmp_path)
    return tmp_path, run, fixture


def run_cli(data, *args):
    return subprocess.run([sys.executable, "-B", "-m", "maris.match", "--scene", SCENE, *args],
                          cwd=match.ROOT, env={**os.environ, "MARIS_DATA": str(data)},
                          capture_output=True, text=True, timeout=20)


def test_cli_real_parquet_geojson_summary_png_and_input_preservation(scene_files, settings):
    data, run, fixture = scene_files
    paths = [run / "detect.geojson", run / "ais_at_scene.parquet", run / "mask.tif",
             data / "context" / "ports.geojson", data / "context" / "ignore.geojson"]
    before = {path: path.read_bytes() for path in paths}
    result = run_cli(data)
    assert result.returncode == 0, result.stderr
    collection = json.loads((run / "match.geojson").read_text())
    summary = json.loads((run / "match.summary.json").read_text())
    assert summary == json.loads(result.stdout)
    assert summary["counts_by_category"] == dict(matched=1, dark=0, no_ais_coverage=1, port=1, ignored=1,
        ais_only_small=2, suspected_spoofing=1, ais_only=4, unmatched_radar=0, not_observable=0)
    assert summary["radar_count"] == 4
    assert summary["ais_count"] == 8
    assert summary["paired_count"] == 1
    assert summary["output_count"] == 11
    assert summary["ais_only_small_unknown_length_count"] == 1
    assert summary["thresholds"] == settings
    assert summary["input_files"] == [str(path) for path in paths]
    assert summary["config_file"] == str(match.ROOT / "config.yaml")
    assert summary["runtime_seconds"] >= 0
    assert all(item["present"] and item["placeholder"] for item in summary["context"].values())
    for item in [collection, summary] + [item["properties"] for item in collection["features"]]:
        assert item["scene_id"] == SCENE
        assert item["acquisition_time"] == "2026-11-27T19:59:59+00:00"
        assert item["acquisition_time_utc"] == TARGET.isoformat()
        assert item["acquisition_end"] == "2026-11-27T20:00:01+00:00"
    assert {item["id"]: item["properties"]["category"] for item in collection["features"]} == fixture["expected"]
    with Image.open(run / "match.png") as image:
        assert image.size == (1000, 600)
        assert image.info["scene_id"] == SCENE
        assert image.info["acquisition_time_utc"] == TARGET.isoformat()
        pixels = set(image.convert("RGB").get_flattened_data())
        # Solid pixels in every plotted marker/legend must use configured colours.
        for category, count in summary["counts_by_category"].items():
            if count:
                colour = settings["colours"][category].lstrip("#")
                assert tuple(bytes.fromhex(colour)) in pixels
    assert {path: path.read_bytes() for path in paths} == before
    assert sorted(path.name for path in run.iterdir()) == sorted([
        "detect.geojson", "ais_at_scene.parquet", "mask.tif", *match.OUTPUTS])
    saved = {path: path.read_bytes() for path in run.iterdir()}
    second = run_cli(data)
    assert second.returncode == 1
    assert "refusing to overwrite" in second.stderr
    assert {path: path.read_bytes() for path in run.iterdir()} == saved


def test_cli_config_and_missing_context(tmp_path, settings):
    run, _ = write_inputs(tmp_path, "outside_gate", with_context=False)
    config = tmp_path / "custom.yaml"
    custom = dict(settings, max_distance_m=2200, quicklook_width_inches=8)
    config.write_text(yaml.safe_dump(dict(match=custom, ais_lookup={"window_minutes": 30})))
    result = run_cli(tmp_path, "--config", str(config))
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["counts_by_category"]["matched"] == 1
    assert summary["counts_by_category"]["no_ais_coverage"] == 0
    assert summary["counts_by_category"]["dark"] == 0
    assert summary["thresholds"] == custom
    assert summary["config_file"] == str(config)
    assert all(not item["present"] for item in summary["context"].values())
    assert len(summary["input_files"]) == 3
    with Image.open(run / "match.png") as image:
        assert image.size == (800, 600)


def test_cli_classifies_mask_exclusions_counts_and_grey_png(tmp_path, settings):
    run, _ = write_inputs(tmp_path, "outside_gate", with_context=False)
    fixture = write_mask(run / "mask.tif")
    detection_path = run / "detect.geojson"
    document = json.loads(detection_path.read_text())
    document["features"][0]["geometry"]["coordinates"] = [27.4499, 42.485]
    detection_path.write_text(json.dumps(document))
    ais_path = run / "ais_at_scene.parquet"
    table = pq.read_table(ais_path)
    template = table.to_pylist()[0]
    rows = [dict(template, mmsi=index + 1, lon=position["lon"], lat=position["lat"])
            for index, position in enumerate(fixture["positions"])]
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), ais_path)
    inputs = [detection_path, ais_path, run / "mask.tif"]
    before = {path: path.read_bytes() for path in inputs}
    result = run_cli(tmp_path)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["counts_by_category"] == {
        key: (1 if key == "matched" else 6 if key == "not_observable" else 0)
        for key in match.CATEGORIES}
    assert summary["ais_count"] == 7
    assert summary["paired_count"] == 1
    assert summary["output_count"] == 7
    assert summary["input_files"] == [str(path) for path in inputs]
    features = json.loads((run / "match.geojson").read_text())["features"]
    assert features[0]["properties"]["mmsi"] == 1
    assert all(item["properties"]["scene_id"] == SCENE for item in features)
    for feature in features[1:]:
        assert feature["properties"]["category"] == "not_observable"
        assert feature["properties"]["nearest_unmatched_radar_id"] is None
        assert feature["properties"]["nearest_unmatched_radar_distance_m"] is None
    colour = tuple(bytes.fromhex(settings["colours"]["not_observable"].lstrip("#")))
    assert colour[0] == colour[1] == colour[2]
    with Image.open(run / "match.png") as image:
        assert colour in set(image.convert("RGB").get_flattened_data())
    assert {path: path.read_bytes() for path in inputs} == before


@pytest.mark.parametrize("failure", ["missing", "corrupt", "no_crs", "two_bands"])
def test_cli_requires_valid_mask_without_publishing(tmp_path, failure):
    run, _ = write_inputs(tmp_path, "outside_gate", with_context=False)
    path = run / "mask.tif"
    path.unlink()
    if failure == "corrupt":
        path.write_text("not a raster")
    elif failure in {"no_crs", "two_bands"}:
        with rasterio.open(path, "w", driver="GTiff", dtype="uint8", width=2, height=2,
                           count=2 if failure == "two_bands" else 1,
                           crs=None if failure == "no_crs" else "EPSG:4326",
                           transform=from_origin(0, 1, 1, 1)) as target:
            target.write(np.ones((target.count, 2, 2), dtype="uint8"))
    result = run_cli(tmp_path)
    assert result.returncode == 1
    assert "mask.tif" in result.stderr
    assert "Traceback" not in result.stderr
    assert all(not (run / name).exists() for name in match.OUTPUTS)


@pytest.mark.parametrize("empty_ais", [False, True])
@pytest.mark.parametrize("failure", list(json.loads(
    (FIXTURES / "mask_provenance.json").read_text())["invalid"]))
def test_cli_rejects_mask_provenance_without_publishing(tmp_path, failure, empty_ais):
    run, _ = write_inputs(tmp_path, "outside_gate", with_context=False)
    if empty_ais:
        path = run / "ais_at_scene.parquet"
        pq.write_table(pq.read_table(path).slice(0, 0), path)
    fixture = json.loads((FIXTURES / "mask_provenance.json").read_text())
    tags = dict(fixture["valid"], **fixture["invalid"][failure])
    path = run / "mask.tif"
    with rasterio.open(path) as source:
        profile, pixels = source.profile, source.read()
    with rasterio.open(path, "w", **profile) as target:
        target.write(pixels)
        target.update_tags(**{key: value for key, value in tags.items() if value is not None})
    before = path.read_bytes()
    result = run_cli(tmp_path)
    assert result.returncode == 1
    assert "mask.tif" in result.stderr
    assert "Traceback" not in result.stderr
    assert all(not (run / name).exists() for name in match.OUTPUTS)
    assert path.read_bytes() == before


@pytest.mark.parametrize("empty", ["radar", "ais", "both"])
def test_empty_scene_keeps_provenance_and_small_png(tmp_path, empty):
    run, _ = write_inputs(tmp_path, "outside_gate", with_context=False)
    if empty in {"radar", "both"}:
        collection = json.loads((run / "detect.geojson").read_text())
        collection["features"] = []
        (run / "detect.geojson").write_text(json.dumps(collection))
    if empty in {"ais", "both"}:
        path = run / "ais_at_scene.parquet"
        table = pq.read_table(path)
        pq.write_table(table.slice(0, 0), path)
    summary = match.match_scene(SCENE, tmp_path)
    assert summary["scene_id"] == SCENE
    assert summary["acquisition_time_utc"] == TARGET.isoformat()
    assert summary["output_count"] == (0 if empty == "both" else 1)
    assert summary["counts_by_category"]["no_ais_coverage"] == (1 if empty == "ais" else 0)
    assert summary["counts_by_category"]["ais_only"] == (1 if empty == "radar" else 0)
    assert (run / "match.png").stat().st_size < 150000


@pytest.mark.parametrize("scope,key,value", [
    ("collection", "scene_id", "other"), ("feature", "scene_id", "other"),
    ("collection", "acquisition_time", "2026-11-28T19:59:59Z"),
    ("feature", "acquisition_end", "2026-11-28T20:00:01Z"),
    ("feature", "acquisition_time", None),
])
def test_detect_provenance_failures_leave_no_outputs(scene_files, scope, key, value):
    data, run, _ = scene_files
    path = run / "detect.geojson"
    collection = json.loads(path.read_text())
    item = collection if scope == "collection" else collection["features"][0]["properties"]
    if value is None:
        del item[key]
    else:
        item[key] = value
    path.write_text(json.dumps(collection))
    with pytest.raises(ValueError, match="detect.geojson"):
        match.match_scene(SCENE, data)
    assert all(not (run / name).exists() for name in match.OUTPUTS)


@pytest.mark.parametrize("scope,key,value", [
    ("metadata", "scene_id", "other"), ("row", "scene_id", "other"),
    ("metadata", "acquisition_time_utc", "2026-11-28T20:00:00Z"),
    ("metadata", "acquisition_time_utc", "2026-11-27T20:00:00"),
    ("metadata", "acquisition_time_utc", None),
    ("row", "acquisition_time_utc", "2026-11-27T20:00:00.5Z"),
    ("row", "acquisition_time_utc", None),
])
def test_ais_provenance_failures_leave_no_outputs(scene_files, scope, key, value):
    data, run, _ = scene_files
    path = run / "ais_at_scene.parquet"
    table = pq.read_table(path)
    if scope == "metadata":
        metadata = dict(table.schema.metadata)
        if value is None:
            del metadata[key.encode()]
        else:
            metadata[key.encode()] = value.encode()
        table = table.replace_schema_metadata(metadata)
    else:
        rows = table.to_pylist()
        rows[0][key] = match.utc_time(value) if key == "acquisition_time_utc" and value else value
        table = pa.Table.from_pylist(rows, schema=table.schema)
    pq.write_table(table, path)
    with pytest.raises(ValueError, match="AIS|acquisition time"):
        match.match_scene(SCENE, data)
    assert all(not (run / name).exists() for name in match.OUTPUTS)


def test_ais_catalogue_subsecond_midpoint_is_preserved(scene_files):
    data, run, _ = scene_files
    path = run / "ais_at_scene.parquet"
    table = pq.read_table(path)
    rows = table.to_pylist()
    target = match.utc_time("2026-11-27T20:00:00.3Z")
    for row in rows:
        row["acquisition_time_utc"] = target
    metadata = dict(table.schema.metadata)
    metadata[b"acquisition_time_utc"] = target.isoformat().encode()
    table = pa.Table.from_pylist(rows, schema=table.schema).replace_schema_metadata(metadata)
    pq.write_table(table, path)
    summary = match.match_scene(SCENE, data)
    assert summary["acquisition_time_utc"] == target.isoformat()


def test_missing_schema_column_and_bad_context_fail_honestly(scene_files):
    data, run, _ = scene_files
    path = run / "ais_at_scene.parquet"
    table = pq.read_table(path)
    pq.write_table(table.drop(["length"]), path)
    with pytest.raises(ValueError, match="task-007 column length"):
        match.match_scene(SCENE, data)
    pq.write_table(table, path)
    context_path = data / "context" / "ignore.geojson"
    context_path.write_text('{"type": "FeatureCollection", "features": []')
    with pytest.raises(ValueError):
        match.match_scene(SCENE, data)
    assert all(not (run / name).exists() for name in match.OUTPUTS)


@pytest.mark.parametrize("name", match.OUTPUTS)
def test_any_existing_output_or_dangling_symlink_is_preserved(scene_files, name):
    data, run, _ = scene_files
    path = run / name
    if name == "match.png":
        path.symlink_to(run / "absent")
    else:
        path.write_bytes(b"preserve")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        match.match_scene(SCENE, data)
    assert path.is_symlink() if name == "match.png" else path.read_bytes() == b"preserve"
    assert all(not (run / other).exists() for other in match.OUTPUTS if other != name)


def test_publish_race_rolls_back_only_own_outputs(scene_files, monkeypatch):
    data, run, _ = scene_files
    original_link = os.link

    def competing_writer(source, destination):
        if destination.name == "match.summary.json":
            destination.write_bytes(b"other writer")
        return original_link(source, destination)

    monkeypatch.setattr(match.os, "link", competing_writer)
    with pytest.raises(FileExistsError):
        match.match_scene(SCENE, data)
    assert (run / "match.summary.json").read_bytes() == b"other writer"
    assert not (run / "match.geojson").exists()
    assert not (run / "match.png").exists()
    assert not list(run.glob(".match-*"))


def test_cli_missing_inputs_environment_and_bad_scene(tmp_path, monkeypatch, capsys):
    result = run_cli(tmp_path)
    assert result.returncode == 1
    assert "detect.geojson" in result.stderr
    assert not (tmp_path / "runs").exists()
    from maris import scene_id
    monkeypatch.delenv("MARIS_DATA", raising=False)
    monkeypatch.setattr(scene_id, "ROOT", tmp_path)
    with pytest.raises(SystemExit) as error:
        match.main(["--scene", SCENE])
    assert error.value.code == 1
    assert "MARIS_DATA=" in capsys.readouterr().err
    with pytest.raises(ValueError, match="official Sentinel-1"):
        match.match_scene("../escape", tmp_path)
