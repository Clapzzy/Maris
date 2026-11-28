import json
from pathlib import Path
import zipfile

import pytest
from shapely.geometry import box, mapping

from maris import evaluate
from maris.preprocess import scene_metadata


FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "evaluate" / "hand.json").read_text())
SCENE, OTHER = FIXTURE["scenes"]


def manifest(scene):
    metadata = scene_metadata(scene)
    prefix = f"{scene[:3]}_{scene.split('_')[4]}_a01"
    return dict(metadata, split="test", areas={"a01": dict(bounds=FIXTURE["bounds"], prefix=prefix)})


def ships():
    features = []
    for ship in FIXTURE["ships"]:
        x, y = ship["center"]
        dx, dy = ship["half_size"]
        features.append(dict(type="Feature", geometry=mapping(box(x-dx, y-dy, x+dx, y+dy)),
                             properties={"class": "ship"}))
    return dict(type="FeatureCollection", features=features)


def returned(root, scene=SCENE, zipped=False, embedded=True):
    folder = root / scene
    folder.mkdir(parents=True)
    kit = manifest(scene)
    name = f"{kit['areas']['a01']['prefix']}_ships.geojson"
    if zipped:
        with zipfile.ZipFile(folder / "returned.zip", "w") as archive:
            archive.writestr(f"nested/{name}", json.dumps(ships()))
            if embedded:
                archive.writestr("manifest.json", json.dumps(kit))
    else:
        evaluate.write_json(folder / name, ships())
        if embedded:
            evaluate.write_json(folder / "manifest.json", kit)
    return folder


def test_collect_multiple_scenes_zip_and_originals_untouched(tmp_path):
    incoming = tmp_path / "incoming"
    returned(incoming)
    returned(incoming, OTHER, zipped=True)
    before = {str(p): p.read_bytes() for p in incoming.rglob("*") if p.is_file()}
    result = evaluate.collect_incoming(incoming, tmp_path / "work", tmp_path / "no-kits")
    assert set(result) == {SCENE, OTHER}
    for scene, item in result.items():
        assert item["summary"]["counts_by_class"] == dict(ship=3, platform=0, unsure=0)
        assert item["labels"]["scene_id"] == scene and item["labels"]["split"] == "test"
        assert len(item["labels"]["labelled_areas"]) == 1
        assert all(str(incoming) in p for p in item["input_files"])
    assert before == {str(p): p.read_bytes() for p in incoming.rglob("*") if p.is_file()}


def test_filename_resolves_original_kit_manifest(tmp_path):
    incoming = tmp_path / "incoming"
    returned(incoming, embedded=False)
    kits = tmp_path / "kits"
    evaluate.write_json(kits / SCENE / "manifest.json", manifest(SCENE))
    evaluate.write_json(kits / OTHER / "manifest.json", manifest(OTHER))
    assert list(evaluate.collect_incoming(incoming, tmp_path / "work", kits)) == [SCENE]


def test_rejected_feature_names_source_and_reason(tmp_path):
    incoming = tmp_path / "incoming"
    folder = returned(incoming)
    path = next(folder.glob("*_ships.geojson"))
    collection = ships()
    collection["features"][0]["properties"]["class"] = "boat"
    evaluate.write_json(path, collection)
    with pytest.raises(ValueError, match="class must be ship, platform or unsure") as error:
        evaluate.collect_incoming(incoming, tmp_path / "work", tmp_path / "kits")
    assert str(path) in str(error.value) and '"feature_index": 0' in str(error.value)
    assert not (tmp_path / "work" / "collected" / "labels").exists()


@pytest.mark.parametrize("member", ["../escape.geojson", "/tmp/escape.geojson"])
def test_zip_traversal_refused(tmp_path, member):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    with zipfile.ZipFile(incoming / "bad.zip", "w") as archive:
        archive.writestr(member, "{}")
    with pytest.raises(ValueError, match="unsafe zip"):
        evaluate.collect_incoming(incoming, tmp_path / "work", tmp_path / "kits")


def test_train_returns_refused(tmp_path):
    incoming = tmp_path / "incoming"
    folder = returned(incoming)
    kit = manifest(SCENE)
    kit["split"] = "train"
    evaluate.write_json(folder / "manifest.json", kit)
    with pytest.raises(ValueError, match="held-out test"):
        evaluate.collect_incoming(incoming, tmp_path / "work", tmp_path / "kits")


def detections(data, scene=SCENE, name="detect.geojson", method="cfar", positions=None):
    features = [dict(type="Feature", id=f"d-{i}", geometry=dict(type="Point", coordinates=point),
                     properties=dict(method=method, length_m=None))
                for i, point in enumerate(positions if positions is not None else FIXTURE["cfar"])]
    path = data / "runs" / scene / name
    evaluate.write_json(path, dict(type="FeatureCollection", **scene_metadata(scene), features=features))
    return path


@pytest.fixture
def collected(tmp_path):
    incoming = tmp_path / "incoming"
    returned(incoming)
    work = tmp_path / "work"
    return evaluate.collect_incoming(incoming, work, tmp_path / "kits"), work


def test_scores_saved_variants_hand_counts_and_sizes(tmp_path, collected):
    labels, work = collected
    data = tmp_path / "data"
    paths = [detections(data),
             detections(data, name="detections_xview3.r34-10m-v1.geojson", method="xview3:r34",
                        positions=FIXTURE["xview3"]),
             detections(data, name="detections_yolo.ft-vv.geojson", method="yolo:best",
                        positions=FIXTURE["xview3"])]
    # An unrelated pretrained output must never count as the fine-tuned model.
    detections(data, name="detections_yolo.sea-vv.geojson", method="yolo:pretrained")
    before = {p: p.read_bytes() for p in paths}
    out = tmp_path / "out"
    reports, missing = evaluate.score_scenes(labels, data, evaluate.METHODS, work, out)
    assert [(m["scene_id"], m["method"]) for m in missing] == [(SCENE, "hybrid")]
    by_method = {report["method"]: report for report in reports}
    assert set(by_method) == {"cfar", "xview3.r34-10m-v1", "yolo-ft.ft-vv"}
    for method, expected in [("cfar", "cfar"), ("xview3.r34-10m-v1", "xview3"), ("yolo-ft.ft-vv", "xview3")]:
        report = by_method[method]
        for key, value in FIXTURE["expected"][expected].items():
            assert report["overall"][key] == pytest.approx(value)
        assert report["labels_file"] == str(out / "labels" / f"{SCENE}.geojson")
        assert all(str(work) not in path for path in report["input_files"])
        assert len(set(report["output_files"])) == 3
    cfar = by_method["cfar"]
    assert cfar["excluded_outside_labelled_areas_count"] == 1
    assert cfar["by_size"]["small"]["tp"] == cfar["by_size"]["medium"]["tp"] == 1
    assert cfar["by_size"]["large"]["fn"] == cfar["by_size"]["unknown"]["fp"] == 1
    assert before == {p: p.read_bytes() for p in paths}
    assert not list(data.rglob("accuracy*"))


def test_multiple_variants_remain_separate(tmp_path):
    data = tmp_path / "data"
    for tag in ("r34", "full"):
        detections(data, name=f"detections_xview3.{tag}.geojson", method=f"xview3:{tag}")
    assert {a["variant"] for a in evaluate.detection_artifacts(SCENE, data, "xview3")} == {
        "xview3.r34", "xview3.full"}


def test_standard_hybrid_does_not_masquerade_as_cfar(tmp_path, collected):
    labels, work = collected
    data = tmp_path / "data"
    detections(data, method="hybrid:r34")
    reports, missing = evaluate.score_scenes(labels, data, ("cfar", "hybrid"), work, tmp_path / "out")
    assert [r["method"] for r in reports] == ["hybrid"]
    assert reports[0]["detector_methods"] == ["hybrid:r34"]
    assert [m["method"] for m in missing] == ["cfar"]


@pytest.mark.parametrize("change", ["scene", "feature_scene", "method", "summary_scene"])
def test_original_provenance_checked_before_aliasing(tmp_path, change):
    data = tmp_path / "data"
    path = detections(data, name="detections_xview3.r34.geojson", method="xview3:r34")
    collection = json.loads(path.read_text())
    if change == "scene":
        collection["scene_id"] = OTHER
    elif change == "feature_scene":
        collection["features"][0]["properties"]["scene_id"] = OTHER
    elif change == "method":
        collection["features"][0]["properties"]["method"] = "cfar"
    else:
        evaluate.write_json(path.with_suffix(".summary.json"), dict(scene_metadata(OTHER), method="xview3:r34"))
    evaluate.write_json(path, collection)
    with pytest.raises(ValueError, match="disagrees|conflicting"):
        evaluate.detection_artifacts(SCENE, data, "xview3")


def test_empty_detector_can_be_scored_and_reports_inferred_method(tmp_path, collected):
    labels, work = collected
    data = tmp_path / "data"
    detections(data, name="detections_xview3.r34.geojson", method="xview3:r34", positions=[])
    reports, missing = evaluate.score_scenes(labels, data, ("xview3",), work, tmp_path / "out")
    assert not missing
    assert reports[0]["overall"]["fn"] == 3
    assert reports[0]["overall"]["precision"] is None
    assert reports[0]["method_inferred_from_filename"] is True


def test_full_comparison_micro_counts_area_provenance_and_preservation(tmp_path):
    incoming, data, out = (tmp_path / name for name in ("incoming", "data", "out"))
    returned(incoming)
    folder = returned(incoming, OTHER)
    one_ship = ships()
    one_ship["features"] = one_ship["features"][:1]
    evaluate.write_json(next(folder.glob("*_ships.geojson")), one_ship)
    detections(data)
    detections(data, OTHER, positions=FIXTURE["cfar"][:1])
    detections(data, name="detections_xview3.r34.geojson", method="xview3:r34", positions=FIXTURE["xview3"])
    # Pre-existing shared labels and accuracy outputs are never read or replaced.
    evaluate.write_json(data / "labels" / f"{SCENE}.geojson", {"sentinel": "existing labels"})
    evaluate.write_json(data / "runs" / SCENE / "accuracy.summary.json", {"sentinel": "existing score"})
    before = {str(p): p.read_bytes() for p in data.rglob("*") if p.is_file()}
    report = evaluate.evaluate_incoming(incoming, data, ("cfar", "xview3"), out, kit_root=tmp_path / "kits")
    methods = {m["method"]: m for m in report["methods"]}
    cfar, xview = methods["cfar"], methods["xview3.r34"]
    assert (cfar["overall"]["tp"], cfar["overall"]["fp"], cfar["overall"]["fn"]) == (3, 1, 1)
    assert cfar["overall"]["precision"] == cfar["overall"]["recall"] == cfar["overall"]["f1"] == .75
    assert cfar["scene_count"] == 2 and cfar["labelled_ship_count"] == 4
    assert cfar["labelled_area_km2"] == pytest.approx(7.24, abs=.04)
    assert xview["scene_count"] == 1 and xview["labelled_ship_count"] == 3
    assert xview["labelled_area_km2"] == pytest.approx(3.62, abs=.02)
    assert xview["overall"]["f1"] == .8
    assert report["labelled_ship_count"] == 4
    assert report["missing_outputs"] == [dict(scene_id=OTHER, method="xview3", reason="no saved method output found")]
    assert before == {str(p): p.read_bytes() for p in data.rglob("*") if p.is_file()}
    saved = json.loads((out / "accuracy.json").read_text())
    assert saved == report
    assert len(report["scene_reports"]) == 3
    assert all(Path(path).is_file() for path in report["scene_reports"] + report["test_set_files"])
    assert all(Path(path).is_file() for path in report["input_files"])
    assert ".evaluate-" not in (out / "accuracy.json").read_text()
    table = (out / "accuracy.md").read_text()
    assert "| cfar | Overall | 0.750 | 0.750 | 0.750 | 3 | 1 | 1 | 2 | 4 |" in table
    assert table.count("|---|") == 1 and "Small (<25 m)" in table and "Unknown length" in table
    assert "single-annotator" in table and "only returned labelled areas" in table
    assert "Missing method outputs" in table and OTHER in table
    for scene_report in report["scene_reports"]:
        item = json.loads(Path(scene_report).read_text())
        for name in item["output_files"]:
            assert (Path(scene_report).parent / name).is_file()
    existing = {str(p): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    with pytest.raises(FileExistsError, match="fresh directory"):
        evaluate.evaluate_incoming(incoming, data, ("cfar",), out, kit_root=tmp_path / "kits")
    assert existing == {str(p): p.read_bytes() for p in out.rglob("*") if p.is_file()}


def test_all_missing_produces_unavailable_not_zero_scores(tmp_path):
    incoming, out = tmp_path / "incoming", tmp_path / "out"
    returned(incoming)
    report = evaluate.evaluate_incoming(incoming, tmp_path / "data", output=out, kit_root=tmp_path / "kits")
    assert len(report["missing_outputs"]) == 4
    for method in report["methods"]:
        assert method["available"] is False
        assert method["scene_count"] == 0 and method["labelled_ship_count"] is None
        assert all(value is None for value in method["overall"].values())
    assert "| cfar | Overall | — | — | — | — | — | — | 0 | — | — |" in (out / "accuracy.md").read_text()


@pytest.mark.parametrize("empty", [False, True])
def test_zipped_shapefile_cli(tmp_path, monkeypatch, capsys, empty):
    import numpy as np
    import pyogrio.raw
    import shapely

    incoming = tmp_path / "incoming"
    incoming.mkdir()
    source = tmp_path / "shape"
    source.mkdir()
    prefix = manifest(SCENE)["areas"]["a01"]["prefix"]
    path = source / f"{prefix}_ships.shp"
    if empty:
        evaluate.labelkit.write_shapes(path, [])
    else:
        polygon = ships()["features"][0]["geometry"]
        pyogrio.raw.write(str(path), shapely.to_wkb([shapely.geometry.shape(polygon)]),
                         [np.array(["ship"], dtype=object)], ["class"],
                         driver="ESRI Shapefile", geometry_type="Polygon", crs="EPSG:4326")
    with zipfile.ZipFile(incoming / "returned.zip", "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest(SCENE)))
        for member in source.iterdir():
            archive.write(member, f"nested/{member.name}")
    data, out = tmp_path / "data", tmp_path / "out"
    detections(data, positions=[] if empty else FIXTURE["cfar"][:1])
    monkeypatch.setenv("MARIS_DATA", str(data))
    evaluate.main(["--incoming", str(incoming), "--out", str(out), "--kits", str(tmp_path / "kits")])
    captured = capsys.readouterr()
    assert "Missing:" in captured.err and "xview3" in captured.err
    assert json.loads(captured.out)["labelled_ship_count"] == (0 if empty else 1)
    result = json.loads((out / "accuracy.json").read_text())
    assert result["methods"][0]["overall"]["tp"] == (0 if empty else 1)
    assert result["labelled_area_km2"] == pytest.approx(3.62, abs=.02)


def test_cli_rejections_print_feature_source_reason_and_publish_nothing(tmp_path, monkeypatch, capsys):
    incoming, out = tmp_path / "incoming", tmp_path / "out"
    folder = returned(incoming)
    path = next(folder.glob("*_ships.geojson"))
    collection = ships()
    collection["features"][0]["properties"]["class"] = "invalid"
    evaluate.write_json(path, collection)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path / "data"))
    with pytest.raises(SystemExit) as error:
        evaluate.main(["--incoming", str(incoming), "--methods", "cfar", "--out", str(out),
                       "--kits", str(tmp_path / "kits")])
    assert error.value.code == 1
    stderr = capsys.readouterr().err
    assert str(path) in stderr and '"feature_index": 0' in stderr and "class must be" in stderr
    assert not out.exists()


@pytest.mark.parametrize("methods", ["", "cfar,cfar", "cfar,typo"])
def test_invalid_method_request_refused_before_outputs(tmp_path, methods):
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="comma-separated subset"):
        evaluate.evaluate_incoming(tmp_path / "incoming", tmp_path / "data", tuple(methods.split(",")), out,
                                   kit_root=tmp_path / "kits")
    assert not out.exists()


def test_labelled_area_is_union_not_double_counted():
    area = dict(type="Feature", geometry=mapping(box(*FIXTURE["bounds"])), properties={})
    collection = dict(labelled_areas=[area, area])
    assert evaluate.labelled_area_km2(collection) == pytest.approx(3.62, abs=.02)


def test_different_model_provenance_cannot_be_pooled(tmp_path):
    incoming, data = tmp_path / "incoming", tmp_path / "data"
    returned(incoming)
    returned(incoming, OTHER)
    detections(data, name="detections_xview3.same-tag.geojson", method="xview3:r34")
    detections(data, OTHER, name="detections_xview3.same-tag.geojson", method="xview3:full")
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="different model provenance"):
        evaluate.evaluate_incoming(incoming, data, ("xview3",), out, kit_root=tmp_path / "kits")
    assert not out.exists()


def test_unrelated_train_kit_does_not_block_test_returns(tmp_path):
    incoming, kits = tmp_path / "incoming", tmp_path / "kits"
    returned(incoming)
    unused = manifest(OTHER)
    unused["split"] = "train"
    evaluate.write_json(kits / OTHER / "manifest.json", unused)
    assert list(evaluate.collect_incoming(incoming, tmp_path / "work", kits)) == [SCENE]


def test_module_entrypoint(tmp_path):
    import os
    import subprocess
    import sys

    incoming, out = tmp_path / "incoming", tmp_path / "out"
    returned(incoming, zipped=True)
    completed = subprocess.run([sys.executable, "-B", "-m", "maris.evaluate", "--incoming", str(incoming),
                                "--methods", "cfar", "--out", str(out), "--kits", str(tmp_path / "kits")],
                               capture_output=True, text=True,
                               env=dict(os.environ, MARIS_DATA=str(tmp_path / "data")))
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["scene_count"] == 1
    assert "Missing:" in completed.stderr


@pytest.mark.parametrize("full_filename", [True, False])
def test_official_scene_filename_or_folder_can_identify_return(tmp_path, full_filename):
    incoming, kits = tmp_path / "incoming", tmp_path / "kits"
    incoming.mkdir()
    path = incoming / f"{SCENE}_a01_ships.geojson" if full_filename else incoming / SCENE / "a01_ships.geojson"
    evaluate.write_json(path, ships())
    evaluate.write_json(kits / SCENE / "manifest.json", manifest(SCENE))
    evaluate.write_json(kits / OTHER / "manifest.json", manifest(OTHER))
    result = evaluate.collect_incoming(incoming, tmp_path / "work", kits)
    assert list(result) == [SCENE]
    assert result[SCENE]["summary"]["counts_by_class"]["ship"] == 3
    assert str(path) in result[SCENE]["input_files"]
