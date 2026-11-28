import math
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import rasterio
from rasterio.transform import from_bounds
from shapely.geometry import box, mapping

from maris import ais_lookup as ais


FIXTURES = Path(__file__).parent / "fixtures" / "ais_lookup"
TARGET = ais.utc_time("2026-11-27T20:00:00Z")
FOOTPRINT = mapping(box(29.9, -0.1, 30.1, 0.1))
SCENE = "S1A_IW_GRDH_1SDV_20261127T195959_20261127T200001_061234_07ABCD_1234"


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "ais" / "ais.sqlite"
    path.parent.mkdir()
    with sqlite3.connect(path) as db:
        db.executescript((FIXTURES / "tracks.sql").read_text())
    return path


@pytest.fixture
def settings():
    return ais.load_settings(ais.ROOT / "config.yaml")


def test_hand_calculated_tracks_window_buffer_and_static(archive, settings):
    before = archive.read_bytes()
    rows, summary = ais.lookup(archive, TARGET, FOOTPRINT, settings)
    by_id = {row["mmsi"]: row for row in rows}
    assert set(by_id) == {271000001, 271000002, 271000003, 271000005,
                          271000006, 271000011, 271000012}
    east = by_id[271000001]
    assert east == {"mmsi": 271000001, "lon": pytest.approx(30.027728), "lat": 0,
                    "method": "interpolated", "seconds_to_nearest_report": 600,
                    "report_count": 2, "sog": 10, "cog": 90,
                    "name": "EASTBOUND", "ship_type": 80, "length": 100}
    degrees = (10 * 1852 / 3) / 6378137 * 180 / math.pi
    for mmsi, lon in [(271000002, 30 + degrees), (271000003, 30.055456 - degrees)]:
        row = by_id[mmsi]
        assert row["lon"] == pytest.approx(lon, abs=1e-9)
        assert row["lat"] == pytest.approx(0, abs=1e-9)
        assert row["method"] == "projected"
        assert row["seconds_to_nearest_report"] == 1200
        assert row["report_count"] == 1
        assert row["name"] is row["ship_type"] is row["length"] is None
    for mmsi in (271000005, 271000006):
        assert by_id[mmsi]["seconds_to_nearest_report"] == 1800
        assert by_id[mmsi]["lon"] == 30
    assert by_id[271000011]["seconds_to_nearest_report"] == 0
    assert by_id[271000011]["method"] == "interpolated"
    assert summary == {"counts_by_method": {"interpolated": 3, "projected": 4},
                       "ships_dropped_outside_footprint": 2, "ships_dropped_missing_motion": 2,
                       "candidate_ships": 11, "reports_in_window": 12, "output_ships": 7,
                       "window_start_utc": "2026-11-27T19:30:00.000000+00:00",
                       "window_end_utc": "2026-11-27T20:30:00.000000+00:00"}
    assert archive.read_bytes() == before


def test_nearest_bracketing_reports_and_nearest_motion(archive, settings):
    with sqlite3.connect(archive) as db:
        db.execute("INSERT INTO positions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (271000001, "2026-11-27T19:55:00.000000+00:00", 0.02, 30.02,
                    6, 350, None, "PositionReport"))
    rows, _ = ais.lookup(archive, TARGET, FOOTPRINT, settings)
    row = rows[0]
    assert row["lon"] == pytest.approx(30.02 + (30.055456 - 30.02) / 3)
    assert row["lat"] == pytest.approx(0.02 * 2 / 3)
    assert row["report_count"] == 3
    assert row["seconds_to_nearest_report"] == 300
    assert (row["sog"], row["cog"]) == (6, 350)


def test_real_polygon_and_round_buffer_corners(archive, settings):
    triangle = {"type": "Polygon", "coordinates": [[[29.9, -0.1], [30.1, -0.1],
                                                      [29.9, 0.1], [29.9, -0.1]]]}
    # Upper-right corner is in the bounding box but >5km from the triangle.
    with sqlite3.connect(archive) as db:
        db.execute("UPDATE positions SET lon=30.09, lat=0.09 WHERE mmsi=271000011")
    rows, _ = ais.lookup(archive, TARGET, triangle, settings)
    assert 271000011 not in {row["mmsi"] for row in rows}
    # Diagonal 0.04deg beyond each box edge is ~6.3km from the corner.
    with sqlite3.connect(archive) as db:
        db.execute("UPDATE positions SET lon=30.14, lat=0.14 WHERE mmsi=271000011")
    rows, _ = ais.lookup(archive, TARGET, FOOTPRINT, settings)
    assert 271000011 not in {row["mmsi"] for row in rows}


def test_settings_control_window_and_buffer(archive, settings):
    rows, summary = ais.lookup(archive, TARGET, FOOTPRINT,
                               {**settings, "window_minutes": 10, "footprint_buffer_m": 0})
    assert {row["mmsi"] for row in rows} == {271000001, 271000011}
    # MMSI 001 has two rows; 004, 009, 010, 011, 012, 013 have one each.
    assert summary["reports_in_window"] == 8


def test_missing_archive_is_not_created(tmp_path, settings):
    path = tmp_path / "absent.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        ais.lookup(path, TARGET, FOOTPRINT, settings)
    assert not path.exists()


@pytest.mark.parametrize("key,value", [("window_minutes", 0), ("window_minutes", -1),
                                      ("footprint_buffer_m", -1), ("window_minutes", math.nan),
                                      ("footprint_buffer_m", math.inf)])
def test_invalid_settings(tmp_path, settings, key, value):
    path = tmp_path / "config.yaml"
    path.write_text(ais.yaml.safe_dump({"ais_lookup": {**settings, key: value}}))
    with pytest.raises(ValueError, match="ais_lookup"):
        ais.load_settings(path)


def run_cli(data, *args, scene=SCENE):
    return subprocess.run(
        [sys.executable, "-B", "-m", "maris.ais_lookup", "--scene", scene + ".SAFE", *args],
        cwd=ais.ROOT, env={**os.environ, "MARIS_DATA": str(data)},
        capture_output=True, text=True, timeout=15,
    )


def test_catalogue_cli_parquet_summary_and_no_overwrite(archive):
    data = archive.parent.parent
    (data / "scenes.json").write_bytes((FIXTURES / "scenes.json").read_bytes())
    result = run_cli(data)
    assert result.returncode == 0, result.stderr
    assert "ships=7 interpolated=3 projected=4 outside=2" in result.stdout
    directory = data / "runs" / SCENE
    output = directory / "ais_at_scene.parquet"
    table = pq.read_table(output)
    assert table.schema.remove_metadata() == ais.OUTPUT_SCHEMA
    assert table.num_rows == 7
    assert table.schema.metadata[b"scene_id"] == SCENE.encode()
    assert table.schema.metadata[b"acquisition_time_utc"] == b"2026-11-27T20:00:00.000000+00:00"
    rows = table.to_pylist()
    assert all(row["scene_id"] == SCENE and row["acquisition_time_utc"] == TARGET for row in rows)
    assert rows[0]["lon"] == pytest.approx(30.027728)
    assert rows[0]["name"] == "EASTBOUND"
    assert rows[1]["name"] is None
    summary_path = directory / "ais_lookup.summary.json"
    summary = json.loads(summary_path.read_text())
    assert summary["scene_id"] == SCENE
    assert summary["acquisition_time_utc"] == "2026-11-27T20:00:00.000000+00:00"
    assert summary["scene_source"] == "catalogue"
    assert summary["thresholds"] == {"window_minutes": 30, "footprint_buffer_m": 5000}
    assert summary["counts_by_method"] == {"interpolated": 3, "projected": 4}
    assert summary["ships_dropped_outside_footprint"] == 2
    assert summary["ships_dropped_missing_motion"] == 2
    assert summary["candidate_ships"] == summary["output_ships"] + 2 + 2
    assert summary["input_files"] == [str(archive), str(ais.ROOT / "config.yaml"), str(data / "scenes.json")]
    assert summary["output_files"] == [str(output)]
    assert summary["runtime_seconds"] >= 0
    assert sorted(path.name for path in directory.iterdir()) == ["ais_at_scene.parquet", "ais_lookup.summary.json"]
    saved = (output.read_bytes(), summary_path.read_bytes())
    second = run_cli(data)
    assert second.returncode == 2
    assert "refusing to overwrite" in second.stderr
    assert (output.read_bytes(), summary_path.read_bytes()) == saved


@pytest.mark.parametrize("current_exists", [False, True])
def test_archived_catalogue_cli_after_catalogue_refresh(archive, current_exists):
    data = archive.parent.parent
    if current_exists:
        (data / "scenes.json").write_text("[]")
    # Neither catalogue summary is a scene list; both must be ignored.
    (data / "scenes.summary.json").write_text('{"count": 0}')
    (data / "scenes.2026-11-26.summary.json").write_text('{"count": 0}')
    (data / "scenes.2026-11-26.json").write_text("[]")
    old = data / "scenes.2026-11-27.json"
    old.write_bytes((FIXTURES / "scenes.json").read_bytes())
    result = run_cli(data)
    assert result.returncode == 0, result.stderr
    summary = json.loads((data / "runs" / SCENE / "ais_lookup.summary.json").read_text())
    assert summary["scene_source"] == "catalogue"
    assert summary["acquisition_time_utc"] == "2026-11-27T20:00:00.000000+00:00"
    assert summary["output_ships"] == 7
    assert summary["input_files"] == [str(archive), str(ais.ROOT / "config.yaml"), str(old)]
    second = run_cli(data, "--time", "2026-11-28T20:00:00Z",
                     "--bbox", "29", "-1", "31", "1")
    assert second.returncode == 2
    assert "only allowed for unlisted scenes" in second.stderr


def test_current_catalogue_takes_precedence_over_archives(tmp_path):
    current = tmp_path / "scenes.json"
    current.write_bytes((FIXTURES / "scenes.json").read_bytes())
    old = json.loads(current.read_text())
    old[0]["mid_time"] = "2026-11-27T19:59:59Z"
    (tmp_path / "scenes.2026-11-27.json").write_text(json.dumps(old))
    assert ais.resolve_scene(current, SCENE)[0] == TARGET


def raster_fixture(data, name="sigma0.tif", *, crs="EPSG:4326", bounds=None, tags=None):
    fixture = json.loads((FIXTURES / "unlisted_scene.json").read_text())
    path = data / "runs" / fixture["scene"] / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", count=1, dtype="uint8",
                       width=2, height=2, crs=crs,
                       transform=from_bounds(*(bounds or fixture["bbox"]), 2, 2)) as source:
        source.update_tags(**(tags or {"scene_id": fixture["scene"]}))
    return fixture, path


@pytest.mark.parametrize("name", ["sigma0.tif", "prep.tif"])
def test_unlisted_live_product_cli_uses_midpoint_and_raster_bounds(archive, name):
    data = archive.parent.parent
    fixture, raster = raster_fixture(data, name)
    (data / "scenes.json").write_text("[]")
    (data / "scenes.2026-11-27.json").write_text("[]")
    with sqlite3.connect(archive) as db:
        db.execute("DELETE FROM positions")
        db.execute("INSERT INTO positions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (271000001, fixture["midpoint"], 0, 30, 0, None, None, "PositionReport"))
    before = raster.read_bytes()
    result = run_cli(data, scene=fixture["scene"])
    assert result.returncode == 0, result.stderr
    assert "derived" in result.stderr
    assert "product name" in result.stderr
    assert fixture["midpoint"] in result.stderr
    assert str(raster) in result.stderr
    directory = raster.parent
    summary = json.loads((directory / "ais_lookup.summary.json").read_text())
    assert summary["scene_source"] == "product_name_raster_bounds"
    assert summary["acquisition_time_utc"] == fixture["midpoint"]
    assert ais.shape(summary["footprint"]).bounds == pytest.approx(fixture["bbox"])
    assert summary["input_files"] == [str(archive), str(ais.ROOT / "config.yaml"), str(raster)]
    rows = pq.read_table(directory / "ais_at_scene.parquet").to_pylist()
    assert len(rows) == 1
    assert rows[0]["seconds_to_nearest_report"] == 0
    assert rows[0]["acquisition_time_utc"] == ais.utc_time(fixture["midpoint"])
    assert raster.read_bytes() == before


def test_raster_fallback_transforms_bounds_without_reading_pixels(tmp_path, monkeypatch):
    fixture = json.loads((FIXTURES / "unlisted_scene.json").read_text())
    _, raster = raster_fixture(tmp_path, crs="EPSG:3857", bounds=fixture["mercator_bounds"])
    # sigma0 must win even when a different prep bbox is available.
    raster_fixture(tmp_path, "prep.tif")
    real_open = rasterio.open
    opened = []

    class MetadataOnly:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def __getattr__(self, name):
            assert name in {"bounds", "crs", "tags"}, f"non-metadata raster access: {name}"
            return getattr(self.source, name)

    def metadata_open(path, mode="r", **kwargs):
        assert mode == "r"
        opened.append(Path(path))
        proxy = MetadataOnly()
        proxy.source = real_open(path, mode, **kwargs)
        return proxy

    monkeypatch.setattr(rasterio, "open", metadata_open)
    target, footprint, provenance = ais.resolve_scene(tmp_path / "scenes.json", fixture["scene"])
    assert target == ais.utc_time(fixture["midpoint"])
    assert ais.shape(footprint).bounds == pytest.approx(fixture["mercator_bbox"])
    assert provenance == "product_name_raster_bounds"
    assert opened == [raster]


@pytest.mark.parametrize("invalid,expected", [
    ({"crs": None}, "CRS"),
    ({"tags": {"scene_id": SCENE}}, "disagrees"),
])
def test_raster_fallback_rejects_invalid_metadata(tmp_path, invalid, expected):
    fixture, raster = raster_fixture(tmp_path, **invalid)
    result = run_cli(tmp_path, scene=fixture["scene"])
    assert result.returncode == 2
    assert expected in result.stderr
    assert sorted(path.name for path in raster.parent.iterdir()) == [raster.name]


def test_fallback_cli_offset_time_and_custom_settings(archive, tmp_path):
    config = tmp_path / "custom.yaml"
    config.write_text("ais_lookup:\n  window_minutes: 10\n  footprint_buffer_m: 0\n")
    result = run_cli(archive.parent.parent, "--time", "2026-11-27T22:00:00+02:00",
                     "--bbox", "29.9", "-0.1", "30.1", "0.1", "--config", str(config))
    assert result.returncode == 0, result.stderr
    directory = archive.parent.parent / "runs" / SCENE
    summary = json.loads((directory / "ais_lookup.summary.json").read_text())
    assert summary["scene_source"] == "explicit_time_bbox"
    assert summary["acquisition_time_utc"] == "2026-11-27T20:00:00.000000+00:00"
    assert summary["input_files"] == [str(archive), str(config)]
    assert summary["thresholds"] == {"window_minutes": 10, "footprint_buffer_m": 0}
    assert summary["counts_by_method"] == {"interpolated": 2, "projected": 0}
    assert pq.read_table(directory / "ais_at_scene.parquet").num_rows == 2


def test_empty_cli_preserves_types_and_provenance(archive):
    data = archive.parent.parent
    result = run_cli(data, "--time", "2026-11-28T20:00:00Z", "--bbox", "29", "-1", "31", "1")
    assert result.returncode == 0, result.stderr
    directory = data / "runs" / SCENE
    table = pq.read_table(directory / "ais_at_scene.parquet")
    assert table.num_rows == 0
    assert table.schema.remove_metadata() == ais.OUTPUT_SCHEMA
    assert table.schema.field("mmsi").type == pa.int64()
    assert table.schema.metadata[b"acquisition_time_utc"] == b"2026-11-28T20:00:00.000000+00:00"
    summary = json.loads((directory / "ais_lookup.summary.json").read_text())
    assert summary["counts_by_method"] == {"interpolated": 0, "projected": 0}
    assert summary["output_ships"] == summary["candidate_ships"] == summary["reports_in_window"] == 0


@pytest.mark.parametrize("args,expected", [
    ([], "scene is not listed"),
    (["--time", "2026-11-27T20:00:00Z"], "supplied together"),
    (["--bbox", "29", "-1", "31", "1"], "supplied together"),
    (["--time", "2026-11-27T20:00:00", "--bbox", "29", "-1", "31", "1"], "timezone"),
    (["--time", "2026-11-27T20:00:00Z", "--bbox", "31", "-1", "29", "1"], "invalid --bbox"),
    (["--time", "2026-11-27T20:00:00Z", "--bbox", "nan", "-1", "31", "1"], "invalid --bbox"),
])
def test_invalid_cli_does_not_create_outputs(archive, args, expected):
    data = archive.parent.parent
    result = run_cli(data, *args)
    assert result.returncode == 2
    assert expected in result.stderr
    assert not (data / "runs").exists()


def test_missing_cli_archive_does_not_create_database_or_outputs(tmp_path):
    result = run_cli(tmp_path, "--time", "2026-11-27T20:00:00Z", "--bbox", "29", "-1", "31", "1")
    assert result.returncode == 2
    assert "unable to open database" in result.stderr
    assert not (tmp_path / "ais").exists()
    assert not (tmp_path / "runs").exists()


def test_catalogue_utc_midpoint_and_field_spellings(tmp_path):
    path = tmp_path / "scenes.json"
    scene = json.loads((FIXTURES / "scenes.json").read_text())[0]
    scene["product_name"] = scene.pop("name")
    scene["start_time"] = "2026-11-27T21:59:59+02:00"
    scene["stop_time"] = "2026-11-27T20:00:01Z"
    del scene["start"], scene["stop"]
    path.write_text(json.dumps({"scenes": [scene]}))
    target, footprint, provenance = ais.resolve_scene(path, SCENE)
    assert target == TARGET
    assert footprint == json.loads((FIXTURES / "scenes.json").read_text())[0]["footprint"]
    assert provenance == "catalogue"
    scene["mid_time"] = "2026-11-27T20:00:00Z"
    del scene["start_time"], scene["stop_time"]
    path.write_text(json.dumps([scene]))
    assert ais.resolve_scene(path, SCENE)[0] == TARGET


def test_listed_scene_cannot_be_relabelled_and_invalid_catalogue_fails(archive):
    data = archive.parent.parent
    catalogue = data / "scenes.json"
    catalogue.write_bytes((FIXTURES / "scenes.json").read_bytes())
    result = run_cli(data, "--time", "2026-11-28T20:00:00Z", "--bbox", "29", "-1", "31", "1")
    assert result.returncode == 2
    assert "only allowed for unlisted scenes" in result.stderr
    scenes = json.loads(catalogue.read_text())
    scenes[0]["stop"] = "2026-11-27T19:00:00Z"
    catalogue.write_text(json.dumps(scenes))
    with pytest.raises(ValueError, match="precedes"):
        ais.resolve_scene(catalogue, SCENE)
    scenes[0]["stop"] = "2026-11-27T20:00:01Z"
    scenes[0]["footprint"] = {"type": "Point", "coordinates": [30, 0]}
    catalogue.write_text(json.dumps(scenes))
    with pytest.raises(ValueError, match="Polygon"):
        ais.resolve_scene(catalogue, SCENE)
    catalogue.write_text("{")
    result = run_cli(data)
    assert result.returncode == 2
    assert not (data / "runs").exists()


@pytest.mark.parametrize("scene", ["..", "../escape", "/tmp/escape", "a/b"])
def test_scene_cannot_escape_runs_directory(tmp_path, scene):
    with pytest.raises(ValueError, match="product name"):
        ais.resolve_scene(tmp_path / "scenes.json", scene, "2026-11-27T20:00:00Z", [29, -1, 31, 1])
