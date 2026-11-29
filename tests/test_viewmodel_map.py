"""Map facts from tiny geometry; equatorial WGS84 distance is independently known."""
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from maris import viewmodel as vm
from maris.app_data import load_settings

FIXTURE = json.loads((Path(__file__).parent / "fixtures/web/map-fields.json").read_text())
SCENE = "S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4"
TIME = "2026-11-28T04:21:15+00:00"


def test_map_facts_and_ais_footprint(tmp_path):
    ships = deepcopy(FIXTURE["ships"])
    polygon = dict(type="Polygon", coordinates=[[[-.1,-.1],[.1,-.1],[.1,.1],[-.1,.1],[-.1,-.1]]])
    context = tmp_path / "context"
    context.mkdir()
    for name, geometry, properties in [
        ("ports", dict(type="Point", coordinates=[0, 0]), {"name": "Fixture port"}),
        ("eez", polygon, {"name": "Fixture waters"}),
    ]:
        (context / f"{name}.geojson").write_text(json.dumps(dict(features=[dict(geometry=geometry, properties=properties)])))
    rows = [dict(scene_id=SCENE, acquisition_time_utc=datetime.fromisoformat(TIME),
                 mmsi=123, lat=0., lon=lon, cog=90., name="Fixture AIS") for lon in [0., 1.]]
    table = pa.Table.from_pylist(rows).replace_schema_metadata(
        {b"scene_id": SCENE.encode(), b"acquisition_time_utc": TIME.encode()})
    pq.write_table(table, tmp_path / "ais_at_scene.parquet")
    inputs = []
    fields = vm.map_fields(ships, tmp_path, tmp_path, SCENE, polygon,
        {"features": [{"properties": {"category": "matched", "mmsi": 123}}]}, load_settings(), inputs)
    assert ships[0]["nearest_ship"]["display_number"] == 2
    assert ships[0]["nearest_ship"]["distance_m"] == pytest.approx(FIXTURE["expected_distance_m"], abs=.000001)
    assert ships[1]["nearest_ship"]["display_number"] == 1
    assert ships[0]["waters"] == "Fixture waters"
    assert ships[2]["waters"] is None
    assert fields["scene_nearest_port"] == "Fixture port"
    assert fields["ais_positions"] == [dict(lat=0., lon=0., course=90., name="Fixture AIS", mmsi=123, matched=True)]
    assert len(fields["close_ship_pairs"]) == 1
    assert fields["close_ship_pairs"][0]["display_numbers"] == [1, 2]
    assert fields["close_ship_pairs"][0]["distance_m"] == pytest.approx(FIXTURE["expected_distance_m"])
    assert fields["scene_coverage_fraction"] is None
    assert fields["viewmodel"] == dict(nearest_ship_distance_m=5000, infrastructure_near_m=2000, high_min=6)
    settings = load_settings()
    settings["viewmodel"]["nearest_ship_distance_m"] = 200000
    wide = vm.map_fields(ships, tmp_path, tmp_path, SCENE, polygon,
                         {"features": []}, settings, [])
    assert [pair["display_numbers"] for pair in wide["close_ship_pairs"]] == [[1, 2], [1, 3], [2, 3]]
    assert str(tmp_path / "ais_at_scene.parquet") in inputs
    (tmp_path / "preprocess.summary.json").write_text(json.dumps(dict(
        scene_id=SCENE, acquisition_time=TIME, aoi_covered_fraction=.25)))
    covered = vm.map_fields(ships, tmp_path, tmp_path, SCENE, polygon,
                           {"features": []}, load_settings(), [])
    assert covered["scene_coverage_fraction"] == .25
    pq.write_table(table.replace_schema_metadata({b"scene_id": b"wrong"}), tmp_path / "ais_at_scene.parquet")
    with pytest.raises(ValueError, match="provenance"):
        vm.map_fields(ships, tmp_path, tmp_path, SCENE, polygon, {"features": []}, load_settings(), [])


def test_single_ship_unknown_context(tmp_path):
    ships = deepcopy(FIXTURE["ships"][:1])
    fields = vm.map_fields(ships, tmp_path, tmp_path, SCENE, None,
                           {"features": []}, load_settings(), [])
    assert ships[0]["nearest_ship"] is None
    assert ships[0]["waters"] is None
    assert ships[0]["nearest_port"] is None
    assert fields["ais_positions"] == []
