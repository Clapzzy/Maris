from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from maris import viewmodel as vm
from maris.app_data import load_settings

FIXTURE = Path(__file__).parent / "fixtures" / "viewmodel"
CASE = json.loads((FIXTURE / "ships.json").read_text())
SCENE = CASE["scene_id"]
GEOMETRY = json.loads((FIXTURE / "geometry.json").read_text())


def collection(rows):
    metadata = {key: CASE[key] for key in ("scene_id", "acquisition_time")}
    features = []
    for original in rows:
        props = deepcopy(original)
        ident, lon, lat = (props.pop(key) for key in ("id", "lon", "lat"))
        props.update(metadata)
        features.append(dict(type="Feature", id=ident,
                             geometry=dict(type="Point", coordinates=[lon, lat]), properties=props))
    return dict(type="FeatureCollection", **metadata, features=features)


def test_ranking_counts_and_ais():
    risk = collection(CASE["ships"])
    matched = collection(CASE["ships"] + CASE["excluded"])
    types = deepcopy(risk)
    types["features"][0]["properties"]["type_label"] = "probable type: cargo (experimental)"
    original = deepcopy((risk, matched, types))
    ships, counts = vm.build_real_ships(risk, matched, types)
    assert [s["id"] for s in ships] == ["a", "b", "e", "c", "d"]
    assert [s["display_number"] for s in ships] == [1, 2, 3, 4, 5]
    assert counts == CASE["expected_counts"]
    assert ships[0]["ais"] == dict(name="TEST SHIP", mmsi=123456789, speed_knots=1.5, course_degrees=90)
    assert ships[0]["total_points"] == 3  # stored award, not config's 1
    assert ships[1]["type_label"] == "probable type: cargo (experimental)"
    assert ships[1]["reasons"] == [{"label": "No AIS broadcast matches this echo", "points": 3}]
    assert ships[3]["reasons"] == []
    assert ships[3]["context"] == [{"label": "No AIS reception here at this time", "points": 0}]
    for ship in ships[1:]:
        assert ship["ais"] == dict.fromkeys(("name", "mmsi", "speed_knots", "course_degrees"))
    assert all(s["example"] is False for s in ships)
    assert (risk, matched, types) == original


@pytest.mark.parametrize("code", load_settings()["risk"]["points"])
def test_every_configured_reason_has_plain_label(code):
    reasons, context = vm.risk_reasons(dict(risk_terms=[dict(rule=code, points=2)], points=2, level="low"))
    assert reasons == [dict(label=vm.REASON_LABELS[code], points=2)]
    assert "_" not in reasons[0]["label"]
    assert context == []


def test_stale_identity_and_bad_terms_rejected():
    risk = collection(CASE["ships"])
    matched = deepcopy(risk)
    matched["features"][0]["geometry"]["coordinates"][0] = 1
    with pytest.raises(ValueError, match="identity disagrees"):
        vm.build_real_ships(risk, matched)
    with pytest.raises(ValueError, match="unknown risk reason"):
        vm.risk_reasons(dict(risk_terms=[dict(rule="new", points=1)], points=1, level="low"))
    with pytest.raises(ValueError, match="stored total"):
        vm.risk_reasons(dict(risk_terms=[], points=1, level="low"))


def write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))


@pytest.fixture
def scene_files(tmp_path):
    import numpy as np
    import rasterio
    from rasterio.transform import Affine

    run = tmp_path / "runs" / SCENE
    risk = collection(CASE["ships"])
    write_json(run / "risk.geojson", risk)
    write_json(run / "match.geojson", collection(CASE["ships"] + CASE["excluded"]))
    typed = deepcopy(risk)
    typed["features"][0]["properties"]["type_label"] = "probable type: cargo (experimental)"
    write_json(run / "shiptype.geojson", typed)
    write_json(tmp_path / "scenes.json", [{"product_name": SCENE + ".SAFE", "footprint": GEOMETRY["footprint"]}])
    for name, field in (("cables", "cable"), ("pipelines", "pipeline")):
        write_json(tmp_path / "context" / f"{name}.geojson", dict(type="FeatureCollection", features=[GEOMETRY[field]]))
    with rasterio.open(run / "mask.tif", "w", driver="GTiff", width=2, height=2, count=1,
                       dtype="uint8", crs="EPSG:4326", transform=Affine(*GEOMETRY["mask_transform"])) as mask:
        mask.write(np.array(GEOMETRY["mask"], dtype="uint8"), 1)
        mask.update_tags(scene_id=SCENE, acquisition_time=CASE["acquisition_time"])
    from PIL import Image
    (run / "chips").mkdir()
    Image.new("RGB", (2, 2)).save(run / "chips" / "b.png")
    return tmp_path, run


def test_cli_complete_document(scene_files):
    data, run = scene_files
    result = subprocess.run([sys.executable, "-m", "maris.viewmodel", "--scene", SCENE],
                            env=dict(os.environ, MARIS_DATA=str(data)), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    document = json.loads((run / "ships.json").read_text())
    assert json.loads((run / "ships.summary.json").read_text()) == summary
    assert summary["counts"] == CASE["expected_counts"]
    assert summary["runtime_seconds"] >= 0
    assert document["scene"]["id"] == SCENE
    assert document["scene"]["satellite"] == "Sentinel-1C"
    assert document["scene"]["acquisition_time_utc"] == "2026-11-28T04:21:15+00:00"
    assert document["scene"]["acquisition_time_sofia"] == "2026-11-28T06:21:15+02:00"
    assert document["scene"]["footprint"] == GEOMETRY["footprint"]
    assert document["scene"]["sea_area_km2"] == pytest.approx(GEOMETRY["mask_area_km2"], abs=0.000001)
    ship = document["ships"][0]
    nearest = ship["nearest_infrastructure"]
    assert nearest["name"] == "Test cable"
    assert nearest["kind"] == "cable"
    assert nearest["placeholder"] is False
    assert nearest["distance_m"] == pytest.approx(GEOMETRY["equatorial_distance_m"], abs=0.001)
    assert nearest["line"][0] == [ship["lon"], ship["lat"]]
    assert nearest["line"][1] == pytest.approx([0, 0], abs=1e-8)
    assert document["ships"][1]["nearest_infrastructure"]["distance_m"] == pytest.approx(0)
    assert document["ships"][1]["chip_image_path"] == "chips/b.png"
    assert ship["chip_image_path"] is None
    assert document["context_lines"][0]["attribution"] == "Fixture author"
    assert document["context_lines"][1]["placeholder"] is True
    assert any(s.get("attribution") == "Fixture author" for s in document["sources"])
    assert str(run / "mask.tif") in summary["input_files"]


@pytest.mark.parametrize("output", vm.OUTPUTS)
def test_refuses_overwrite(scene_files, output):
    data, run = scene_files
    (run / output).write_text("preserve this output")
    with pytest.raises(FileExistsError):
        vm.viewmodel(SCENE, data)
    assert (run / output).read_text() == "preserve this output"


@pytest.mark.parametrize("filename", ["risk.geojson", "match.geojson", "shiptype.geojson"])
def test_bad_provenance_never_publishes(scene_files, filename):
    data, run = scene_files
    document = json.loads((run / filename).read_text())
    document["features"][0]["properties"]["product_name"] = "another scene"
    write_json(run / filename, document)
    with pytest.raises(ValueError, match="provenance"):
        vm.viewmodel(SCENE, data)
    assert not any((run / name).exists() for name in vm.OUTPUTS)


def test_missing_optional_evidence_and_safe_chip_path(scene_files):
    data, run = scene_files
    (data / "scenes.json").unlink()
    (run / "mask.tif").unlink()
    (run / "shiptype.geojson").unlink()
    document = json.loads((run / "risk.geojson").read_text())
    document["features"][0]["properties"]["chip_path"] = "../../../../outside.png"
    write_json(run / "risk.geojson", document)
    summary = vm.viewmodel(SCENE, data)
    output = json.loads((run / "ships.json").read_text())
    assert output["scene"]["footprint"] is None
    assert output["scene"]["sea_area_km2"] is None
    assert all(ship["chip_image_path"] is None for ship in output["ships"])
    assert all(ship["type_label"] is None for ship in output["ships"])
    assert len(summary["warnings"]) == 2


def test_cli_example_flag_survives_false_input_and_counts_stay_real(scene_files):
    data, run = scene_files
    result = subprocess.run([sys.executable, "-m", "maris.viewmodel", "--scene", SCENE,
                             "--examples", str(FIXTURE / "examples.json")],
                            env=dict(os.environ, MARIS_DATA=str(data)), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    document = json.loads((run / "ships.json").read_text())
    summary = json.loads(result.stdout)
    example, *real = document["ships"]
    assert example["id"] == "example-dark-near-cable"
    assert example["example"] is True
    assert example["example_note"] == json.loads((FIXTURE / "examples.json").read_text())[0]["example_note"]
    assert example["display_number"] == 1
    assert all(ship["example"] is False for ship in real)
    assert [ship["display_number"] for ship in document["ships"]] == list(range(1, 7))
    counts = document["counts"]
    assert counts["examples"] == dict(total=1, low=0, medium=0, high=1)
    assert {key: value for key, value in counts.items() if key != "examples"} == {
        key: value for key, value in CASE["expected_counts"].items() if key != "examples"}
    assert summary["counts"] == counts
    assert summary["count"] == 5
    assert summary["example_count"] == 1
    assert summary["total_cards"] == 6


@pytest.mark.parametrize("change", [
    {"example_note": " "}, {"id": "a"}, {"lon": float("nan")}, {"total_points": 5},
    {"scene_id": "wrong-scene"}, {"chip_image_path": "../../outside.png"},
    {"ais": dict(name="Invented", mmsi=None, speed_knots=None, course_degrees=None)},
    {"nearest_infrastructure": dict(name="Bad", kind="road", distance_m=0, placeholder=False)},
    {"reasons": [dict(label="Zero", points=0)]},
])
def test_invalid_example_cannot_publish(scene_files, change):
    data, run = scene_files
    examples = json.loads((FIXTURE / "examples.json").read_text())
    examples[0].update(change)
    path = data / "examples.json"
    write_json(path, examples)
    with pytest.raises(ValueError):
        vm.viewmodel(SCENE, data, examples_file=path)
    assert not any((run / name).exists() for name in vm.OUTPUTS)


def test_wrapper_duplicate_example_ids_and_empty_examples(scene_files):
    data, run = scene_files
    examples = json.loads((FIXTURE / "examples.json").read_text())
    ships, counts = vm.build_real_ships(collection(CASE["ships"]), collection(CASE["ships"] + CASE["excluded"]))
    original = deepcopy((ships, counts))
    path = data / "examples.json"
    write_json(path, dict(scene_id=SCENE, ships=examples))
    merged, result_counts = vm.merge_examples(ships, counts, path, SCENE, run)
    assert merged[0]["example"] is True
    assert result_counts["examples"]["total"] == 1
    assert (ships, counts) == original
    write_json(path, examples + examples)
    with pytest.raises(ValueError, match="collides"):
        vm.merge_examples(ships, counts, path, SCENE, run)
    write_json(path, dict(scene_id="another scene", ships=examples))
    with pytest.raises(ValueError, match="provenance"):
        vm.merge_examples(ships, counts, path, SCENE, run)
    write_json(path, [])
    unchanged, unchanged_counts = vm.merge_examples(ships, counts, path, SCENE, run)
    assert (unchanged, unchanged_counts) == original
    assert merged[0]["example"] is True
    assert result_counts["examples"]["total"] == 1
    assert (ships, counts) == original
    write_json(path, examples * 2)
    with pytest.raises(ValueError, match="collides"):
        vm.merge_examples(ships, counts, path, SCENE, run)
    write_json(path, [])
    assert vm.merge_examples(ships, counts, path, SCENE, run) == original


def test_pipeline_multiline_connector_and_empty_context():
    ships, _ = vm.build_real_ships(collection(CASE["ships"]), collection(CASE["ships"]))
    line = dict(GEOMETRY["pipeline"]["properties"], kind="pipeline", geometry=GEOMETRY["pipeline"]["geometry"])
    vm.connect_infrastructure(ships, [line], 0.01)
    nearest = ships[1]["nearest_infrastructure"]
    assert nearest["kind"] == "pipeline"
    assert nearest["placeholder"] is True
    assert nearest["distance_m"] == pytest.approx(111319.4908, abs=0.01)
    assert nearest["line"][1] == pytest.approx([1, 0], abs=1e-8)
    fresh, _ = vm.build_real_ships(collection(CASE["ships"]), collection(CASE["ships"]))
    vm.connect_infrastructure(fresh, [], 0.01)
    assert all(ship["nearest_infrastructure"] is None for ship in fresh)
