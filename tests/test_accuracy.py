import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
import yaml
from shapely.geometry import box, mapping

from maris import accuracy
from maris.preprocess import scene_metadata


FIXTURES = Path(__file__).parent / "fixtures" / "accuracy"


def feature(lat, length_m=None, box=False):
    geometry = dict(type="Point", coordinates=[29, lat])
    if box:
        geometry = dict(type="Polygon", coordinates=[[
            [28.9999, lat - .0001], [29.0001, lat - .0001],
            [29.0001, lat + .0001], [28.9999, lat + .0001], [28.9999, lat - .0001]]])
    return dict(type="Feature", geometry=geometry, properties=dict(length_m=length_m))


@pytest.fixture
def hand():
    fixture = json.loads((FIXTURES / "hand.json").read_text())
    return fixture, [feature(**item) for item in fixture["detections"]], [
        feature(**item) for item in fixture["labels"]]


def test_hand_counts_sizes_and_length_sources(hand):
    fixture, detections, labels = hand
    report = accuracy.score_features(detections, labels, accuracy.load_settings())
    for category, expected in fixture["expected"].items():
        actual = report["overall"] if category == "overall" else report["by_size"][category]
        for key, value in expected.items():
            assert actual[key] == pytest.approx(value)
        assert actual["misses"] == expected["fn"]
    assert report["length_sources"] == {
        "tp": {"label": 4, "detection": 1, "unknown": 0},
        "fp": {"label": 0, "detection": 3, "unknown": 1},
        "fn": {"label": 2, "detection": 0, "unknown": 1}}
    assert accuracy.centre(labels[1]) == pytest.approx([29, 43.01])
    assert sum(item["tp"] for item in report["by_size"].values()) == 5


@pytest.mark.parametrize("n_detections,n_labels,expected", [
    (0, 0, (0, 0, 0, None, None, None)),
    (1, 0, (0, 1, 0, 0, None, 0)),
    (0, 1, (0, 0, 1, None, 0, 0)),
    (1, 1, (1, 0, 0, 1, 1, 1)),
])
def test_empty_sets_and_perfect_pair(n_detections, n_labels, expected):
    report = accuracy.score_features([feature(43)] * n_detections,
                                     [feature(43)] * n_labels, accuracy.load_settings())
    assert tuple(report["overall"][key] for key in ("tp", "fp", "fn", "precision", "recall", "f1")) == expected


def test_distances_use_metres_and_configured_gate():
    # 0.0004 latitude degrees is about 44.48 m; 0.0005 is about 55.60 m.
    settings = accuracy.load_settings()
    assert accuracy.score_features([feature(43.0004)], [feature(43)], settings)["overall"]["tp"] == 1
    assert accuracy.score_features([feature(43.0005)], [feature(43)], settings)["overall"]["tp"] == 0
    assert accuracy.score_features([feature(43.0004)], [feature(43)],
                                   dict(settings, max_distance_m=40))["overall"]["tp"] == 0


@pytest.fixture
def scene_files(tmp_path, hand):
    fixture, detections, labels = hand
    scene = fixture["scene_id"]
    metadata = scene_metadata(scene)
    run = tmp_path / "runs" / scene
    run.mkdir(parents=True)
    for index, detection in enumerate(detections):
        detection["id"] = f"d-{index}"
        detection["properties"].update(metadata, method="cfar")
    for index, label in enumerate(labels):
        label["id"] = f"l-{index}"
    (run / "detect.geojson").write_text(json.dumps(dict(
        type="FeatureCollection", **metadata, features=detections)))
    (run / "detect.summary.json").write_text(json.dumps(dict(metadata, method="cfar")))
    labels_path = tmp_path / "labels" / f"{scene}.geojson"
    labels_path.parent.mkdir()
    labels_path.write_text(json.dumps(dict(type="FeatureCollection", **metadata, split="test", features=labels)))
    return tmp_path, run, labels_path, scene


def cli(scene, labels_path, data, *extra):
    return subprocess.run([sys.executable, "-B", "-m", "maris.accuracy", "--scene", scene,
                           "--labels", str(labels_path), *extra],
                          env=dict(os.environ, MARIS_DATA=str(data)),
                          capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("method", ["cfar", "yolo"])
def test_cli_reports_and_preserves_inputs(scene_files, hand, method):
    data, run, labels_path, scene = scene_files
    detections = json.loads((run / "detect.geojson").read_text())
    for detection in detections["features"]:
        detection["properties"]["method"] = method
    (run / "detect.geojson").write_text(json.dumps(detections))
    (run / "detect.summary.json").write_text(json.dumps(dict(scene_metadata(scene), method=method)))
    originals = {path: path.read_bytes() for path in [labels_path, *run.iterdir()]}
    result = cli(scene, labels_path, data, "--method", method)
    assert result.returncode == 0, result.stderr
    report = json.loads((run / f"accuracy_{method}.json").read_text())
    assert json.loads(result.stdout) == report
    assert report["overall"]["tp"] == 5
    assert report["overall"]["fp"] == 4
    assert report["overall"]["fn"] == 3
    assert report["method"] == method
    assert report["scene_id"] == scene
    assert report["acquisition_time"] == "2026-11-27T12:00:00+00:00"
    assert report["labels_file"] == str(labels_path)
    assert report["split"] == "test"
    assert report["training_score"] is report["allow_train"] is False
    assert report["thresholds"] == accuracy.load_settings()
    assert report["runtime_seconds"] > 0
    assert report["input_files"] == [str(run / "detect.geojson"), str(labels_path), str(run / "detect.summary.json")]
    small = json.loads((run / "accuracy.summary.json").read_text())
    assert small == {key: value for key, value in report.items() if key != "assignments"}
    assert (run / "accuracy.summary.json").stat().st_size < 10000
    markdown = (run / f"accuracy_{method}.md").read_text()
    assert "| Overall | 5 | 4 | 3 | 0.556 | 0.625 | 0.588 |" in markdown
    assert "| 25–100 m | 2 | 1 | 0 | 0.667 | 1.000 | 0.800 |" in markdown
    assert "| Unknown length | 0 | 1 | 1 | 0.000 | 0.000 | 0.000 |" in markdown
    assert str(labels_path) in markdown and "split: test" in markdown and scene in markdown
    assert "label length_m" in markdown and "detection length_m" in markdown
    assert "TRAIN SPLIT" not in markdown
    assert {path: path.read_bytes() for path in originals} == originals
    assert len([item for item in report["assignments"] if item["outcome"] == "tp"]) == 5
    assert report["assignments"][0]["detection_id"] == "d-0"
    assert report["assignments"][0]["label_id"] == "l-0"


def test_train_requires_opt_in_and_is_printed(scene_files):
    data, run, labels_path, scene = scene_files
    labels = json.loads(labels_path.read_text())
    labels["split"] = "train"
    labels_path.write_text(json.dumps(labels))
    result = cli(scene, labels_path, data, "--split", "train")
    assert result.returncode == 1
    assert "refusing train split" in result.stderr
    assert not list(run.glob("accuracy*"))
    result = cli(scene, labels_path, data, "--split", "train", "--allow-train")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["training_score"] is report["allow_train"] is True
    assert report["split"] == "train"
    assert "TRAIN SPLIT — --allow-train enabled; not a held-out score" in (run / "accuracy_cfar.md").read_text()


def test_feature_split_selection_keeps_original_indices_and_unmatched_detections(scene_files):
    data, run, labels_path, scene = scene_files
    labels = json.loads(labels_path.read_text())
    del labels["split"]
    for index, label in enumerate(labels["features"]):
        label["properties"]["split"] = "test" if index == 1 else "train"
    labels_path.write_text(json.dumps(labels))
    report = accuracy.accuracy_scene(scene, labels_path, data)
    assert report["label_count"] == 1
    assert report["labels_file_count"] == 8
    assert report["label_split_counts"] == {"test": 1, "train": 7}
    assert report["overall"]["tp"] == 1
    assert report["overall"]["fp"] == 4
    assert report["overall"]["fn"] == 0
    assert report["detection_count"] == 5
    assert report["detections_file_count"] == 9
    assert report["excluded_detection_count"] == 4
    pair = next(item for item in report["assignments"] if item["outcome"] == "tp")
    assert pair["label_index"] == 1
    assert pair["label_id"] == "l-1"


@pytest.mark.parametrize("split,label_index,category", [("test", 1, "small"), ("train", 0, "large")])
def test_two_correct_ships_in_test_and_train_score_perfectly(scene_files, split, label_index, category):
    data, run, labels_path, scene = scene_files
    fixture = json.loads((FIXTURES / "mixed_splits.json").read_text())
    labels = json.loads(labels_path.read_text())
    del labels["split"]
    labels["features"] = []
    for index, item in enumerate(fixture["labels"]):
        label = feature(item["lat"], item["length_m"])
        label["id"] = f"l-{index}"
        label["properties"]["split"] = item["split"]
        labels["features"].append(label)
    labels_path.write_text(json.dumps(labels))
    detections_path = run / "detect.geojson"
    detections = json.loads(detections_path.read_text())
    detections["features"] = [feature(**item) for item in fixture["detections"]]
    for index, detection in enumerate(detections["features"]):
        detection["id"] = f"d-{index}"
        detection["properties"]["method"] = "cfar"
    detections_path.write_text(json.dumps(detections))
    result = cli(scene, labels_path, data, "--split", split, "--allow-train")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["overall"] == fixture["expected"]
    assert report["by_size"][category] == fixture["expected"]
    assert report["detection_count"] == report["label_count"] == 1
    assert report["excluded_detection_count"] == 1
    assert report["detections_file_count"] == report["labels_file_count"] == 2
    assert len(report["assignments"]) == 1
    pair = report["assignments"][0]
    assert pair["label_index"] == pair["detection_index"] == label_index
    assert pair["label_id"] == f"l-{label_index}"
    assert pair["detection_id"] == f"d-{label_index}"
    assert report["length_sources"]["tp"]["label"] == 1
    assert "| Overall | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |" in (run / "accuracy_cfar.md").read_text()


def test_split_filtering_follows_global_assignment(scene_files):
    data, run, labels_path, scene = scene_files
    # One detection exactly on the train ship, also ~22 m from the test ship.
    # Global matching assigns train; test is missed. There is no false positive.
    labels = json.loads(labels_path.read_text())
    del labels["split"]
    labels["features"] = [feature(43), feature(43.0002)]
    for label, split in zip(labels["features"], ("train", "test")):
        label["properties"]["split"] = split
    labels_path.write_text(json.dumps(labels))
    detection_path = run / "detect.geojson"
    detections = json.loads(detection_path.read_text())
    detections["features"] = [feature(43)]
    detections["features"][0]["properties"]["method"] = "cfar"
    detection_path.write_text(json.dumps(detections))
    report = accuracy.accuracy_scene(scene, labels_path, data)
    assert report["overall"] == dict(tp=0, fp=0, fn=1, misses=1, precision=None, recall=0, f1=0)
    assert report["assignments"][0]["label_index"] == 1
    assert report["assignments"][0]["label_id"] == "label-1"
    assert report["assignments"][0]["outcome"] == "fn"
    assert len(report["assignments"]) == 1


@pytest.mark.parametrize("change,match", [
    ("missing_split", "explicit split"), ("conflicting_split", "split disagrees"),
    ("train_as_test", "no labels declared"), ("scene", "scene_id disagrees"),
    ("time", "acquisition_time disagrees"), ("feature_scene", "scene_id disagrees"),
    ("method", "method disagrees"),
])
def test_refuses_mislabelled_inputs_before_writing(scene_files, change, match):
    data, run, labels_path, scene = scene_files
    labels = json.loads(labels_path.read_text())
    if change == "missing_split":
        del labels["split"]
    elif change == "conflicting_split":
        labels["features"][0]["properties"]["split"] = "train"
    elif change == "train_as_test":
        labels["split"] = "train"
    elif change == "scene":
        labels["scene_id"] = scene.replace("S1A", "S1B")
    elif change == "time":
        labels["acquisition_time"] = "2026-11-28T12:00:00Z"
    elif change == "feature_scene":
        labels["features"][0]["properties"]["scene_id"] = "wrong"
    elif change == "method":
        detections = json.loads((run / "detect.geojson").read_text())
        detections["features"][0]["properties"]["method"] = "yolo"
        (run / "detect.geojson").write_text(json.dumps(detections))
    labels_path.write_text(json.dumps(labels))
    with pytest.raises(ValueError, match=match):
        accuracy.accuracy_scene(scene, labels_path, data)
    assert not list(run.glob("accuracy*"))


def test_hungarian_gate_preserves_two_valid_pairs():
    fixture = json.loads((FIXTURES / "competition.json").read_text())
    groups = []
    for key in ("detections", "labels"):
        items = []
        for lon, lat in fixture[key]:
            item = feature(lat, 30)
            item["geometry"]["coordinates"][0] = lon
            items.append(item)
        groups.append(items)
    report = accuracy.score_features(*groups, accuracy.load_settings())
    assert report["overall"] == dict(tp=2, fp=0, fn=0, misses=0, precision=1, recall=1, f1=1)
    assert [[item["detection_index"], item["label_index"]] for item in report["assignments"]] == fixture["expected_pairs"]
    assert all(44 < item["distance_m"] < 45 for item in report["assignments"])


def test_gate_is_inclusive_and_minimises_distance_among_valid_pairs(monkeypatch):
    # A hand cost matrix isolates the exact inclusive boundary and second objective.
    monkeypatch.setattr(accuracy, "distance_matrix", lambda *args: np.array([[50., 4.], [5., 0.]]))
    report = accuracy.score_features([feature(43)] * 2, [feature(43)] * 2, accuracy.load_settings())
    assert [(item["detection_index"], item["label_index"]) for item in report["assignments"]] == [(0, 1), (1, 0)]
    monkeypatch.setattr(accuracy, "distance_matrix", lambda *args: np.array([[50.]]))
    assert accuracy.score_features([feature(43)], [feature(43)], accuracy.load_settings())["overall"]["tp"] == 1


@pytest.mark.parametrize("key,value", [
    ("max_distance_m", 0), ("max_distance_m", True), ("max_distance_m", float("inf")),
    ("small_length_m", -1), ("small_length_m", 100), ("large_length_m", 25),
])
def test_invalid_settings(tmp_path, key, value):
    settings = dict(accuracy.load_settings(), **{key: value})
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(dict(accuracy=settings)))
    with pytest.raises(ValueError, match="accuracy"):
        accuracy.load_settings(path)


@pytest.mark.parametrize("length", [-1, 0, True, "25", float("nan"), float("inf")])
def test_invalid_lengths_are_not_silently_bucketed(length):
    with pytest.raises(ValueError, match="length_m"):
        accuracy.score_features([feature(43, length)], [], accuracy.load_settings())


@pytest.mark.parametrize("geometry", [
    dict(type="Point", coordinates=[181, 43]),
    dict(type="Point", coordinates=[29, float("nan")]),
    dict(type="Point", coordinates=[29, 43, 5]),
    dict(type="LineString", coordinates=[[29, 43], [29, 44]]),
    dict(type="Polygon", coordinates=[]),
    dict(type="Polygon", coordinates=[[[29, 43], [30, 44], [29, 44], [30, 43], [29, 43]]]),
])
def test_bad_geometries(geometry):
    item = feature(43)
    item["geometry"] = geometry
    with pytest.raises(ValueError):
        accuracy.score_features([], [item], accuracy.load_settings())


@pytest.mark.parametrize("name", accuracy.output_names("cfar"))
@pytest.mark.parametrize("symlink", [False, True])
def test_output_refusal_preserves_every_file(scene_files, name, symlink):
    data, run, labels_path, scene = scene_files
    if symlink:
        (run / name).symlink_to("missing-output")
    else:
        (run / name).write_bytes(b"existing-output")
    before = {path: path.read_bytes() for path in [labels_path, *run.iterdir()] if not path.is_symlink()}
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        accuracy.accuracy_scene(scene, labels_path, data)
    assert {path: path.read_bytes() for path in before} == before
    assert (run / name).is_symlink() == symlink
    assert len(list(run.iterdir())) == 3


def test_publication_collision_rolls_back_only_own_outputs(scene_files, monkeypatch):
    data, run, labels_path, scene = scene_files
    original_link = accuracy.os.link

    def collision(source, destination):
        if Path(destination).name == "accuracy_cfar.md":
            Path(destination).write_text("another publisher")
        original_link(source, destination)

    monkeypatch.setattr(accuracy.os, "link", collision)
    with pytest.raises(FileExistsError):
        accuracy.accuracy_scene(scene, labels_path, data)
    assert (run / "accuracy_cfar.md").read_text() == "another publisher"
    assert not (run / "accuracy_cfar.json").exists()
    assert not (run / "accuracy.summary.json").exists()
    assert not list(run.glob(".accuracy-*"))


@pytest.mark.parametrize("empty_labels", [False, True])
def test_empty_detection_collection_uses_summary_method(scene_files, empty_labels):
    data, run, labels_path, scene = scene_files
    detections = json.loads((run / "detect.geojson").read_text())
    detections["features"] = []
    (run / "detect.geojson").write_text(json.dumps(detections))
    if empty_labels:
        labels = json.loads(labels_path.read_text())
        labels["features"] = []
        labels_path.write_text(json.dumps(labels))
    report = accuracy.accuracy_scene(scene, labels_path, data)
    assert report["overall"]["tp"] == report["overall"]["fp"] == 0
    assert report["overall"]["fn"] == (0 if empty_labels else 8)
    assert report["overall"]["precision"] is None
    assert "—" in (run / "accuracy_cfar.md").read_text()


def test_cli_requires_data_dir(monkeypatch, capsys, hand):
    monkeypatch.delenv("MARIS_DATA", raising=False)
    with pytest.raises(SystemExit) as error:
        accuracy.main(["--scene", hand[0]["scene_id"], "--labels", "unused.geojson"])
    assert error.value.code == 1
    assert "set MARIS_DATA" in capsys.readouterr().err


@pytest.mark.parametrize("change,match", [
    ("crs", "WGS84"), ("duplicate_ids", "duplicate feature IDs"),
    ("missing_time", "missing acquisition_time"), ("bad_summary", "metadata object"),
    ("summary_method", "summary method"), ("missing_empty_method", "method provenance"),
    ("detection_box", "detector positions must be Point"),
    ("feature_time", "acquisition_time disagrees"), ("naive_time", "timezone"),
    ("feature_properties", "expected Features"),
])
def test_cli_bad_metadata_has_clean_error_and_no_outputs(scene_files, change, match):
    data, run, labels_path, scene = scene_files
    labels = json.loads(labels_path.read_text())
    if change == "crs":
        labels["crs"] = dict(type="name", properties=dict(name="EPSG:3857"))
    elif change == "duplicate_ids":
        labels["features"][1]["id"] = labels["features"][0]["id"]
    elif change == "missing_time":
        del labels["acquisition_time"]
    elif change == "bad_summary":
        (run / "detect.summary.json").write_text("[]")
    elif change == "summary_method":
        summary = dict(scene_metadata(scene), method="yolo")
        (run / "detect.summary.json").write_text(json.dumps(summary))
    elif change in ("missing_empty_method", "detection_box"):
        detections = json.loads((run / "detect.geojson").read_text())
        if change == "missing_empty_method":
            detections["features"] = []
            (run / "detect.summary.json").unlink()
        else:
            detections["features"][0]["geometry"] = feature(43, box=True)["geometry"]
        (run / "detect.geojson").write_text(json.dumps(detections))
    elif change == "feature_time":
        labels["features"][0]["properties"]["acquisition_time"] = "2026-11-28T12:00:00Z"
    elif change == "naive_time":
        labels["acquisition_time"] = "2026-11-27T12:00:00"
    elif change == "feature_properties":
        labels["features"][0]["properties"] = None
    labels_path.write_text(json.dumps(labels))
    result = cli(scene, labels_path, data)
    assert result.returncode == 1
    assert match in result.stderr
    assert "Traceback" not in result.stderr
    assert not list(run.glob("accuracy*"))


def test_labelled_areas_hand_counts_neutral_split_and_original_ids(scene_files):
    data, run, labels_path, scene = scene_files
    fixture = json.loads((FIXTURES.parent / "labelkit" / "scoring.json").read_text())
    labels = dict(type="FeatureCollection", **scene_metadata(scene), features=[],
                  labelled_areas=[mapping(box(*fixture["area_bounds"]))])
    for i, item in enumerate(fixture["labels"]):
        label = feature(item["lat"])
        label["id"] = f"label-{i}"
        label["properties"].update({"class": item["class"], "split": item["split"]})
        labels["features"].append(label)
    labels_path.write_text(json.dumps(labels))
    detections = [feature(lat) for lat in fixture["detections"]]
    for i, detection in enumerate(detections):
        detection["id"] = f"det-{i}"
    (run / "detect.geojson").write_text(json.dumps(dict(
        type="FeatureCollection", **scene_metadata(scene), method="cfar", features=detections)))
    result = cli(scene, labels_path, data)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    for key, expected in fixture["expected"].items():
        assert report["overall"][key] == pytest.approx(expected)
    assert report["excluded_outside_labelled_areas_count"] == fixture["excluded_outside"]
    assert report["excluded_non_ship_detection_count"] == fixture["excluded_non_ship"]
    assert report["excluded_detection_count"] == fixture["excluded_total"]
    assert report["detections_file_count"] == 7 and report["detection_count"] == 3
    assert report["label_count"] == 2
    assert report["assignments"][0]["detection_index"] == 1
    assert report["assignments"][0]["detection_id"] == "det-1"
    assert report["assignments"][0]["label_id"] == "label-0"
    assert {r["detection_index"] for r in report["assignments"]} == {1, 4, 5, None}
    markdown = (run / "accuracy_cfar.md").read_text()
    assert "Excluded outside labelled areas: 1" in markdown
    assert "excluded platform/unsure matches: 2" in markdown
    assert "full evaluated scene" not in markdown
    assert json.loads((run / "accuracy.summary.json").read_text())["excluded_detection_count"] == 4


def test_outside_detection_cannot_steal_a_pair_inside_area():
    areas = [mapping(box(28.9, 43, 29.1, 43.1))]
    report = accuracy.score_features([feature(42.99999), feature(43.0004)],
                                     [feature(43.00001)], accuracy.load_settings(), labelled_areas=areas)
    assert report["overall"]["tp"] == 1 and report["overall"]["fp"] == 0
    assert report["assignments"][0]["detection_index"] == 1
    assert report["excluded_outside_labelled_areas_count"] == 1


def test_disjoint_labelled_areas_do_not_include_the_gap():
    areas = dict(type="FeatureCollection", features=[
        dict(type="Feature", properties={}, geometry=mapping(box(28.9, 43, 29.1, 43.01))),
        dict(type="Feature", properties={}, geometry=mapping(box(28.9, 43.02, 29.1, 43.03)))])
    report = accuracy.score_features([feature(43), feature(43.015), feature(43.025)], [],
                                     accuracy.load_settings(), labelled_areas=areas)
    assert report["overall"]["fp"] == 2
    assert report["excluded_detection_count"] == report["excluded_outside_labelled_areas_count"] == 1


@pytest.mark.parametrize("category", ["platform", "UnSuRe"])
def test_neutral_label_excludes_only_one_detection_and_never_counts_a_miss(category):
    label = feature(43.01)
    label["properties"]["class"] = category
    areas = [mapping(box(28.9, 43, 29.1, 43.1))]
    for detections, fp, excluded in (([], 0, 0), ([feature(43.01), feature(43.0101)], 1, 1)):
        report = accuracy.score_features(detections, [label], accuracy.load_settings(), labelled_areas=areas)
        assert (report["overall"]["tp"], report["overall"]["fp"], report["overall"]["fn"]) == (0, fp, 0)
        assert report["label_count"] == 0
        assert report["excluded_non_ship_detection_count"] == excluded


@pytest.mark.parametrize("areas", [None, [], {}, [dict(type="Point", coordinates=[29, 43])],
                                  [mapping(box(181, 43, 182, 44))]])
def test_invalid_labelled_areas_cli_is_clean(scene_files, areas):
    data, run, labels_path, scene = scene_files
    collection = json.loads(labels_path.read_text())
    collection["labelled_areas"] = areas
    labels_path.write_text(json.dumps(collection))
    result = cli(scene, labels_path, data)
    assert result.returncode == 1
    assert "labelled_areas" in result.stderr and "Traceback" not in result.stderr
    assert not list(run.glob("accuracy*"))


def test_label_outside_declared_survey_fails():
    with pytest.raises(ValueError, match="inside labelled_areas"):
        accuracy.score_features([], [feature(44)], accuracy.load_settings(),
                                labelled_areas=[mapping(box(28.9, 43, 29.1, 43.1))])


def test_no_labelled_areas_preserves_legacy_class_agnostic_scoring(hand):
    _, detections, labels = hand
    expected = accuracy.score_features(detections, labels, accuracy.load_settings())
    for label in labels:
        label["properties"]["class"] = "platform"
    assert accuracy.score_features(detections, labels, accuracy.load_settings()) == expected
