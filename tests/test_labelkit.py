import json
from pathlib import Path
import sqlite3
import struct
import zipfile

import numpy as np
import pyogrio.raw
from pyproj import Geod, Transformer
import pytest
import rasterio
from rasterio.transform import from_origin
import shapely
from shapely.affinity import rotate
from shapely.geometry import box, mapping
from shapely.ops import transform
import yaml

from maris import accuracy, labelkit
from maris.preprocess import scene_metadata


SCENE = "S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7"
FIXTURES = Path(__file__).parent / "fixtures" / "labelkit"
SPLIT_DECLARATIONS = json.loads((FIXTURES / "split_declarations.json").read_text())


@pytest.fixture
def kit_data(tmp_path):
    run = tmp_path / "runs" / SCENE
    run.mkdir(parents=True)
    with rasterio.open(run / "sigma0.tif", "w", driver="GTiff", width=160, height=100,
                       count=2, dtype="float32", crs="EPSG:4326", nodata=np.nan,
                       transform=from_origin(29, 43.1, .001, .001)) as output:
        output.write(np.full((2, 100, 160), .01, dtype="float32"))
        output.update_tags(**scene_metadata(SCENE))
    context = tmp_path / "context"
    context.mkdir()
    pyogrio.raw.write(str(context / "land.gpkg"), shapely.to_wkb([box(29, 43, 29.02, 43.1)]),
                     [], [], driver="GPKG", geometry_type="Polygon", crs="EPSG:4326")
    config = yaml.safe_load((labelkit.ROOT / "config.yaml").read_text())
    config["labelkit"]["block_size_px"] = 16
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    return tmp_path, path


def test_fixed_stretch_hand_values():
    assert labelkit.stretch(np.array([.001, .01, 1, 0, -1, np.nan]), [-25, 0]).tolist() == [1, 52, 255, 0, 0, 0]
    assert labelkit.stretch(np.array([10**-3.2, .01, 10**-.8]), [-32, -8]).tolist() == [1, 128, 255]


@pytest.fixture
def spatial_crop_data(kit_data):
    data, config = kit_data
    fixture = json.loads((FIXTURES / "crop_patches.json").read_text())
    with rasterio.open(data / "runs" / SCENE / "sigma0.tif", "r+") as source:
        for patch in fixture["patches"]:
            row, bottom = patch["source_rows"]
            col, right = patch["source_cols"]
            for band, power in enumerate(patch["powers"], 1):
                source.write(np.full((bottom-row, right-col), power, dtype="float32"), band,
                             window=rasterio.windows.Window(col, row, right-col, bottom-row))
    return data, config, fixture


@pytest.mark.parametrize("band,name", [(1, "vv"), (2, "vh")])
def test_crop_known_source_patches_across_block_boundaries(spatial_crop_data, band, name):
    data, config, fixture = spatial_crop_data
    output = data / f"spatial_{name}.tif"
    settings = labelkit.settings_at(config)
    assert settings["block_size_px"] == 16
    # Independent pixel arithmetic: (43.1-43.06)/.001 = row 40;
    # (29.02-29)/.001 = column 20. Crop row/col = source row/col minus these.
    expected = np.full(fixture["shape"], fixture["background_stretched"][band-1], dtype="uint8")
    origin_row, origin_col = fixture["source_origin_row_col"]
    for patch in fixture["patches"]:
        assert patch["crop_rows"] == [row-origin_row for row in patch["source_rows"]]
        assert patch["crop_cols"] == [col-origin_col for col in patch["source_cols"]]
        expected[slice(*patch["crop_rows"]), slice(*patch["crop_cols"])] = patch["stretched"][band-1]
    with rasterio.open(data / "runs" / SCENE / "sigma0.tif") as source:
        labelkit.crop_band(source, output, fixture["bounds"], band, settings[f"{name}_db_range"],
                          scene_metadata(SCENE), settings)
    with rasterio.open(output) as crop:
        assert crop.shape == (40, 40)
        assert crop.bounds == pytest.approx(fixture["bounds"])
        np.testing.assert_array_equal(crop.read(1), expected)


def test_make_bounds_window_reads_schema_overviews_and_zip(kit_data, monkeypatch):
    data, config = kit_data
    out = data / "kit"
    real_open = labelkit.rasterio.open
    reads = []

    class WindowOnly:
        def __init__(self, source):
            self.source = source

        def __getattr__(self, name):
            return getattr(self.source, name)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def read(self, *args, **kwargs):
            assert kwargs.get("window") is not None
            reads.append(kwargs)
            return self.source.read(*args, **kwargs)

    def guarded(path, *args, **kwargs):
        source = real_open(path, *args, **kwargs)
        return WindowOnly(source) if Path(path).name == "sigma0.tif" else source

    monkeypatch.setattr(labelkit.rasterio, "open", guarded)
    manifest = labelkit.make_kit(SCENE, data, out, 2, 5, config_path=config)
    assert reads
    assert manifest["scene_id"] == SCENE and manifest["split"] == "test"
    areas = [box(*a["bounds"]) for a in manifest["areas"].values()]
    assert areas[0].intersection(areas[1]).area == 0
    assert all(area.bounds[0] > 29.02 for area in areas)
    geod = Geod(ellps="WGS84")
    for area_id, area in manifest["areas"].items():
        west, south, east, north = area["bounds"]
        assert geod.inv(west, south, west, north)[2] == pytest.approx(5000, rel=1e-4)
        assert geod.inv(west, (south+north)/2, east, (south+north)/2)[2] == pytest.approx(5000, rel=1e-4)
        folder = out / area_id
        prefix = area["prefix"]
        for band, expected in (("vv", 52), ("vh", 128)):
            with real_open(folder / f"{prefix}_{band}.tif") as crop:
                assert crop.bounds == pytest.approx(area["bounds"])
                assert crop.crs.to_epsg() == 4326 and crop.nodata == 0
                assert crop.dtypes == ("uint8",) and crop.overviews(1)
                assert np.all(crop.read(1) == expected)
                assert crop.tags()["scene_id"] == SCENE
        dbf = (folder / f"{prefix}_ships.dbf").read_bytes()
        assert dbf[32:43].rstrip(b"\0") == b"class"
        assert dbf[43:44] == b"C" and dbf[48] == 10
        assert struct.unpack_from("<I", dbf, 4)[0] == 0
        info, _, shapes, fields = pyogrio.raw.read(str(folder / f"{prefix}_ships.shp"))
        assert info["crs"] == "EPSG:4326" and len(shapes) == 0
        assert info["fields"].tolist() == ["class"]
        assert "sweep in rows" in (folder / "README_ARCGIS.md").read_text()
        with zipfile.ZipFile(out / f"{prefix}.zip") as archive:
            assert f"{prefix}_ships.prj" in archive.namelist()
            assert f"{prefix}_vv.tif" in archive.namelist()
    with pytest.raises(FileExistsError, match="overwrite"):
        labelkit.make_kit(SCENE, data, out, 1, config_path=config)


def test_selection_nodata_and_not_enough_sea(kit_data):
    data, config = kit_data
    with rasterio.open(data / "runs" / SCENE / "sigma0.tif", "r+") as source:
        source.write(np.full((2, 100, 160), np.nan, dtype="float32"))
    with pytest.raises(ValueError, match="only 0 eligible"):
        labelkit.make_kit(SCENE, data, data / "kit", 1, 5, config_path=config)
    assert not (data / "kit").exists()


def test_ais_preference_is_local_to_scene_window(kit_data):
    data, config = kit_data
    directory = data / "ais"
    directory.mkdir()
    with sqlite3.connect(directory / "positions.sqlite") as db:
        db.execute("CREATE TABLE positions (lon REAL, lat REAL, timestamp_utc TEXT)")
        db.executemany("INSERT INTO positions VALUES (?, ?, ?)", [
            (29.1, 43.07, "2026-11-24T04:04:37+00:00"),
            (29.1, 43.02, "2026-11-28T04:04:37+00:00")])
    manifest = labelkit.make_kit(SCENE, data, data / "kit", 1, 5, config_path=config)
    area = manifest["areas"]["a01"]
    assert area["ais_positions"] == 1
    assert area["bounds"][1] > 43.04


@pytest.fixture
def returns(tmp_path):
    directory = tmp_path / "returned"
    directory.mkdir()
    manifest = dict(**scene_metadata(SCENE), split="test", areas={
        "a01": dict(bounds=[29, 43, 29.1, 43.1], prefix="S1D_20261124T040437_a01"),
        "a02": dict(bounds=[29.1, 43, 29.2, 43.1], prefix="S1D_20261124T040437_a02")})
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return tmp_path, directory, manifest


def ship(polygon=None, category="ship"):
    return dict(type="Feature", geometry=mapping(polygon if polygon is not None else box(29.02, 43.02, 29.021, 43.0202)),
                properties={"class": category})


def write_geojson(path, features, **extra):
    path.write_text(json.dumps(dict(type="FeatureCollection", features=features, **extra)))


@pytest.mark.parametrize("level", ["collection", "feature", "empty_collection"])
@pytest.mark.parametrize("declared", SPLIT_DECLARATIONS["conflicting"])
def test_collect_rejects_split_disagreement_without_publication(returns, level, declared):
    data, directory, manifest = returns
    assert manifest["split"] == SPLIT_DECLARATIONS["manifest_split"]
    item, extra = ship(), {}
    if level == "feature":
        item["properties"]["split"] = declared
    else:
        extra["split"] = declared
    write_geojson(directory / "a01_ships.geojson", [] if level == "empty_collection" else [item], **extra)
    with pytest.raises(ValueError, match="split disagrees with manifest") as error:
        labelkit.collect_labels(SCENE, data, directory)
    assert "a01_ships.geojson" in str(error.value)
    assert not (data / "labels").exists()


def test_collect_preserves_matching_split_declarations(returns):
    data, directory, _ = returns
    item = ship()
    item["properties"]["split"] = SPLIT_DECLARATIONS["matching"]
    write_geojson(directory / "a01_ships.geojson", [item], split=SPLIT_DECLARATIONS["matching"])
    assert labelkit.collect_labels(SCENE, data, directory)["label_count"] == 1
    collection = json.loads((data / "labels" / f"{SCENE}.geojson").read_text())
    assert collection["split"] == collection["features"][0]["properties"]["split"] == "test"


def test_collect_rejects_shapefile_split_disagreement(returns):
    data, directory, _ = returns
    pyogrio.raw.write(str(directory / "a01_ships.shp"), shapely.to_wkb([box(29.02, 43.02, 29.021, 43.0202)]),
                     [np.array(["ship"], dtype=object), np.array(["train"], dtype=object)],
                     ["class", "split"], driver="ESRI Shapefile", geometry_type="Polygon", crs="EPSG:4326")
    with pytest.raises(ValueError, match="split disagrees with manifest"):
        labelkit.collect_labels(SCENE, data, directory)
    assert not (data / "labels").exists()


def test_collect_geojson_overlap_case_and_only_returned_area(returns):
    data, directory, manifest = returns
    write_geojson(directory / "renamed.geojson", [ship(category="SHIP"),
                 ship(box(29.03, 43.03, 29.031, 43.031), "Platform"),
                 ship(box(29.04, 43.04, 29.041, 43.041), " unsure ")])
    summary = labelkit.collect_labels(SCENE, data, directory)
    assert summary["counts_by_area"] == {"a01": dict(ship=1, platform=1, unsure=1)}
    assert summary["rejected_features"] == []
    collection = json.loads((data / "labels" / f"{SCENE}.geojson").read_text())
    assert collection["scene_id"] == SCENE and collection["split"] == "test"
    assert len(collection["labelled_areas"]) == 1
    assert collection["labelled_areas"][0]["id"] == "a01"
    assert labelkit.shape(collection["labelled_areas"][0]["geometry"]).equals(box(29, 43, 29.1, 43.1))
    assert {item["properties"]["class"] for item in collection["features"]} == {"ship", "platform", "unsure"}
    original = (data / "labels" / f"{SCENE}.geojson").read_bytes()
    with pytest.raises(FileExistsError, match="overwrite"):
        labelkit.collect_labels(SCENE, data, directory)
    assert (data / "labels" / f"{SCENE}.geojson").read_bytes() == original


@pytest.mark.parametrize("zipped", [False, True])
def test_collect_shapefile_reprojects_and_zips(returns, zipped):
    data, directory, manifest = returns
    polygon = box(29.02, 43.02, 29.021, 43.0202)
    projected = transform(Transformer.from_crs(4326, 32635, always_xy=True).transform, polygon)
    path = directory / "S1D_20261124T040437_a01_ships.shp"
    pyogrio.raw.write(str(path), shapely.to_wkb([projected]), [np.array(["ship"], dtype=object)],
                     ["class"], driver="ESRI Shapefile", geometry_type="Polygon", crs="EPSG:32635")
    if zipped:
        with zipfile.ZipFile(directory / "returned.zip", "w") as archive:
            for member in directory.glob("*_ships.*"):
                archive.write(member, f"nested/{member.name}")
        for member in directory.glob("*_ships.*"):
            member.unlink()
    report = labelkit.collect_labels(SCENE, data, directory)
    assert report["counts_by_class"] == dict(ship=1, platform=0, unsure=0)
    collection = json.loads((data / "labels" / f"{SCENE}.geojson").read_text())
    assert labelkit.shape(collection["features"][0]["geometry"]).hausdorff_distance(polygon) < 1e-10
    assert collection["features"][0]["properties"]["length_m"] == pytest.approx(81.5, abs=.2)


@pytest.mark.parametrize("zipped", [False, True])
def test_collect_rejects_projected_and_wgs84_duplicate_returns(returns, zipped):
    data, directory, _ = returns
    polygon = box(29.02, 43.02, 29.021, 43.0202)
    projected = transform(Transformer.from_crs(4326, 32635, always_xy=True).transform, polygon)
    path = directory / "a01_ships.shp"
    pyogrio.raw.write(str(path), shapely.to_wkb([projected]), [np.array(["ship"], dtype=object)],
                     ["class"], driver="ESRI Shapefile", geometry_type="Polygon", crs="EPSG:32635")
    if zipped:
        with zipfile.ZipFile(directory / "returned.zip", "w") as archive:
            for member in directory.glob("a01_ships.*"):
                archive.write(member, member.name)
        for member in directory.glob("a01_ships.*"):
            member.unlink()
    write_geojson(directory / "copy_a01_ships.geojson", [ship(polygon)])
    with pytest.raises(ValueError, match="duplicate polygon") as error:
        labelkit.collect_labels(SCENE, data, directory)
    assert "feature_index" in str(error.value)
    assert not (data / "labels").exists()


@pytest.mark.parametrize("case", json.loads((FIXTURES / "duplicate_rectangles.json").read_text())["cases"],
                         ids=lambda case: case["name"])
def test_collect_geodesic_distance_and_overlap_duplicate_rule(returns, case):
    data, directory, _ = returns
    fixture = json.loads((FIXTURES / "duplicate_rectangles.json").read_text())
    lon, lat = fixture["origin_lon_lat"]
    inverse = Transformer.from_crs(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m",
                                   4326, always_xy=True).transform
    polygons = [transform(inverse, box(*bounds))
                for bounds in (fixture["base_bounds_m"], case["bounds_m"])]
    # Separate files from one area may contain distinct ships and must remain valid.
    write_geojson(directory / "first_a01_ships.geojson", [ship(polygons[0])])
    write_geojson(directory / "second_a01_ships.geojson", [ship(polygons[1], case.get("class", "ship"))])
    if case["duplicate"]:
        with pytest.raises(ValueError, match="duplicate polygon"):
            labelkit.collect_labels(SCENE, data, directory)
        assert not (data / "labels").exists()
    else:
        report = labelkit.collect_labels(SCENE, data, directory)
        assert report["label_count"] == 2 and report["rejected_features"] == []


def test_metric_rotated_rectangle_length():
    forward = Transformer.from_crs(4326, "+proj=aeqd +lat_0=43 +lon_0=29 +datum=WGS84 +units=m", always_xy=True)
    polygon = transform(Transformer.from_crs(forward.target_crs, 4326, always_xy=True).transform,
                        rotate(box(-60, -10, 60, 10), 37, origin=(0, 0)))
    assert labelkit.rectangle_length(polygon) == pytest.approx(120, abs=.001)


@pytest.mark.parametrize("change,reason", [
    ("point", "Polygon"), ("class", "class must"), ("outside", "outside its area"),
    ("invalid", "valid nonempty"), ("provenance", "scene_id disagrees"),
    ("duplicate", "duplicate polygon"), ("unknown_area", "unknown area")])
def test_rejection_reasons_prevent_partial_test_set(returns, change, reason):
    data, directory, manifest = returns
    item = ship()
    if change == "point":
        item["geometry"] = dict(type="Point", coordinates=[29.02, 43.02])
    elif change == "class":
        item["properties"]["class"] = "boat"
    elif change == "outside":
        item = ship(box(29.099, 43.02, 29.101, 43.03))
    elif change == "invalid":
        item["geometry"] = dict(type="Polygon", coordinates=[[[29,43], [29.1,43.1], [29,43.1], [29.1,43], [29,43]]])
    elif change == "provenance":
        item["properties"]["scene_id"] = "different scene"
    filename = "a99_ships.geojson" if change == "unknown_area" else "a01_ships.geojson"
    write_geojson(directory / filename, [item, item] if change == "duplicate" else [item])
    with pytest.raises(ValueError, match=reason) as error:
        labelkit.collect_labels(SCENE, data, directory)
    assert "rejected" in str(error.value)
    assert not (data / "labels").exists()


def test_empty_returned_area_and_ignore_area_outline(returns):
    data, directory, manifest = returns
    labelkit.write_shapes(directory / "a01_ships.shp", [])
    labelkit.write_shapes(directory / "a02_area.shp", [box(29.1, 43, 29.2, 43.1)])
    summary = labelkit.collect_labels(SCENE, data, directory)
    assert summary["counts_by_area"] == {"a01": dict(ship=0, platform=0, unsure=0)}
    result = json.loads((data / "labels" / f"{SCENE}.geojson").read_text())
    assert result["features"] == [] and len(result["labelled_areas"]) == 1


def test_geojson_projected_and_collect_cli(returns, monkeypatch, capsys):
    data, directory, _ = returns
    item = ship()
    polygon = transform(Transformer.from_crs(4326, 3857, always_xy=True).transform,
                        labelkit.shape(item["geometry"]))
    item["geometry"] = mapping(polygon)
    write_geojson(directory / "a01_ships.geojson", [item],
                  crs=dict(type="name", properties=dict(name="EPSG:3857")))
    monkeypatch.setenv("MARIS_DATA", str(data))
    labelkit.main(["collect", "--scene", SCENE, "--in", str(directory)])
    assert json.loads(capsys.readouterr().out)["counts_by_class"]["ship"] == 1


def test_zip_traversal_refused(returns):
    data, directory, _ = returns
    with zipfile.ZipFile(directory / "bad.zip", "w") as archive:
        archive.writestr("../escape.geojson", "{}")
    with pytest.raises(ValueError, match="unsafe zip"):
        labelkit.collect_labels(SCENE, data, directory)
    assert not (data / "escape.geojson").exists()


def test_synthetic_make_collect_accuracy_roundtrip(kit_data, monkeypatch, capsys):
    data, config = kit_data
    out = data / "kit"
    monkeypatch.setenv("MARIS_DATA", str(data))
    labelkit.main(["make", "--scene", SCENE, "--areas", "1", "--size-km", "5",
                   "--out", str(out), "--config", str(config)])
    manifest = json.loads(capsys.readouterr().out)
    area = manifest["areas"]["a01"]
    centre = box(*area["bounds"]).centroid
    polygon = box(centre.x-.0001, centre.y-.0001, centre.x+.0001, centre.y+.0001)
    path = out / "a01" / f"{area['prefix']}_ships.shp"
    pyogrio.raw.write(str(path), shapely.to_wkb([polygon]), [np.array(["ship"], dtype=object)],
                     ["class"], driver="ESRI Shapefile", geometry_type="Polygon", crs="EPSG:4326", append=True)
    # The returned directory has only the edited set, not a second copy in the send zip.
    summary = labelkit.collect_labels(SCENE, data, out / "a01")
    assert summary["counts_by_class"]["ship"] == 1
    detections = [dict(type="Feature", id="inside", geometry=mapping(centre),
                       properties=dict(method="cfar")),
                  dict(type="Feature", id="outside", geometry=mapping(box(29,43,29.001,43.001).centroid),
                       properties=dict(method="cfar"))]
    run = data / "runs" / SCENE
    write_geojson(run / "detect.geojson", detections, **scene_metadata(SCENE), method="cfar")
    report = accuracy.accuracy_scene(SCENE, data / "labels" / f"{SCENE}.geojson", data)
    assert (report["overall"]["tp"], report["overall"]["fp"], report["overall"]["fn"]) == (1, 0, 0)
    assert report["overall"]["precision"] == report["overall"]["recall"] == 1
    assert report["excluded_outside_labelled_areas_count"] == 1


def test_ais_window_endpoints_follow_logger_timestamp_format(kit_data):
    data, config = kit_data
    directory = data / "ais"
    directory.mkdir()
    with sqlite3.connect(directory / "ais.sqlite") as db:
        db.execute("CREATE TABLE positions (lon REAL, lat REAL, timestamp_utc TEXT)")
        db.executemany("INSERT INTO positions VALUES (?, ?, ?)", [
            (29.1, 43.07, "2026-11-24T03:49:37.000000+00:00"),
            (29.1, 43.07, "2026-11-24T04:19:37.000000+00:00"),
            (29.1, 43.07, "2026-11-24T04:19:37.000001+00:00")])
    points, inputs = labelkit.ais_positions(data, scene_metadata(SCENE), labelkit.settings_at(config))
    assert len(points) == 2 and inputs == [str(directory / "ais.sqlite")]


@pytest.mark.parametrize("content", ["[]", "{", '{"type":"FeatureCollection","features":[],"crs":42}'])
def test_malformed_return_is_a_rejection_without_partial_output(returns, content):
    data, directory, _ = returns
    (directory / "a01_ships.geojson").write_text(content)
    with pytest.raises(ValueError, match="rejected features"):
        labelkit.collect_labels(SCENE, data, directory)
    assert not (data / "labels").exists()


def test_missing_shapefile_projection_rejected(returns):
    data, directory, _ = returns
    path = directory / "a01_ships.shp"
    labelkit.write_shapes(path, [])
    path.with_suffix(".prj").unlink()
    with pytest.raises(ValueError, match="needs a CRS"):
        labelkit.collect_labels(SCENE, data, directory)
    assert not (data / "labels").exists()
