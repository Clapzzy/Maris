from datetime import datetime, timedelta, timezone
import json

import pytest

from maris import fuse, thermal
from thermal_helpers import lonlat, write_product

NAME = "Test-Sea_LSTPRECISION_SBA02_20261108T114605"
THERMAL_TIME = datetime(2026, 11, 8, 11, 46, 5, tzinfo=timezone.utc)


def point(ship_id, lon, lat, **properties):
    return {"type": "Feature", "id": ship_id, "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"id": ship_id, **properties}}


@pytest.fixture
def product(tmp_path):
    thermal.analyse(write_product(tmp_path / "in" / NAME), data_dir=tmp_path / "data")
    return tmp_path / "data"


def ships():
    return [
        point("hot", *lonlat(91 / 3, 151 / 3, east_m=100), category="dark"),   # 100 m from the 2.0 K cue
        point("cold", *lonlat(45, 60), category="matched"),                    # no heat within 300 m
        point("away", 30.0, 43.0, category="dark"),                            # outside the thermal raster
    ]


def test_coincident_pass_reads_every_ship(product):
    summary = fuse.fuse(NAME, ships(), THERMAL_TIME, "test", data_dir=product)
    assert summary["coincident"] and summary["match_radius_m"] == 300
    assert summary["counts"] == {"sar+thermal": 1, "sar_cold": 1, "sar_unobserved": 1,
                                 "thermal_only": 1, "not_coincident": 0}
    features = {f["id"]: f["properties"]["fusion"] for f in
                json.loads((product / "thermal" / NAME / "fuse.geojson").read_text())["features"]}
    assert features["hot"]["cue_id"] == "thermal-000001"
    assert features["hot"]["distance_m"] == pytest.approx(100, abs=1)
    assert features["cold"]["thermal_anomaly_k"] == pytest.approx(0.0)
    assert features["away"]["thermal_anomaly_k"] is None
    assert features["thermal-000002"]["category"] == "thermal_only"


def test_passes_hours_apart_are_not_paired(product):
    summary = fuse.fuse(NAME, ships(), THERMAL_TIME + timedelta(hours=3), "test", data_dir=product)
    assert not summary["coincident"] and summary["time_gap_minutes"] == -180
    assert summary["counts"]["not_coincident"] == 3 and summary["counts"]["thermal_only"] == 0
    # 25 kn x 3 h = 75 nm = 138.9 km.
    assert "3 h 00 min" in summary["caveat"] and "139 km" in summary["caveat"]


def test_small_gap_widens_radius(product):
    summary = fuse.fuse(NAME, ships(), THERMAL_TIME - timedelta(minutes=10), "test", data_dir=product)
    # 300 m + 25 kn x 1852/3600 m/s x 600 s = 300 + 7716.7 m.
    assert summary["coincident"] and summary["match_radius_m"] == pytest.approx(8016.7)


def test_ships_file_filters_ais_only_and_radar_misses(tmp_path):
    path = tmp_path / "ships.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "acquisition_time": "2026-11-08T11:46:05Z",
                                "features": [point("radar", 28.4, 43.2), point("ais-row", 28.4, 43.2, source="ais"),
                                             point("missed", 28.4, 43.2, sar_detected=False)]}))
    features, when, source, simulated = fuse.load_ships(ships=path)
    assert [f["id"] for f in features] == ["radar"] and when == THERMAL_TIME and not simulated
    with pytest.raises(ValueError):
        fuse.parse_time("2026-11-08T11:46:05")
