from datetime import datetime, timezone
import json

import pytest
import rasterio

from maris import fuse, thermal, thermal_sim
from thermal_helpers import SEA_CK, lonlat, write_product

WHEN = datetime(2026, 11, 8, 11, 46, 5, tzinfo=timezone.utc)


@pytest.fixture
def settings():
    return thermal_sim.load_config()[0]


def point(ship_id, lon, lat, **properties):
    return {"type": "Feature", "id": ship_id, "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"id": ship_id, **properties}}


def test_engine_state_sources(settings):
    assert thermal_sim.engine_state({"engine": "off", "sog": 12}, "a", settings) == ("off", "scenario")
    assert thermal_sim.engine_state({"sog": 12.4}, "a", settings) == ("running", "AIS sog")
    assert thermal_sim.engine_state({"ais": {"sog": 0.2}}, "a", settings) == ("off", "AIS sog")
    always = dict(settings, assumed_running_fraction=1.0)
    never = dict(settings, assumed_running_fraction=0.0)
    assert thermal_sim.engine_state({}, "a", always) == ("running", "assumed (seeded)")
    assert thermal_sim.engine_state({}, "a", never) == ("off", "assumed (seeded)")
    assert thermal_sim.engine_state({}, "x", settings) == thermal_sim.engine_state({}, "x", settings)


def test_peak_heat_by_hand(settings):
    assert thermal_sim.peak_heat("running", 180, settings) == pytest.approx(0.6 + 1.2 * 1.8)   # 2.76 K
    assert thermal_sim.peak_heat("running", 400, settings) == 4.0                              # capped
    assert thermal_sim.peak_heat("off", 180, settings) == 0.1


def test_simulated_pass_end_to_end(tmp_path):
    background = write_product(tmp_path / "Test-Sea_LSTPRECISION_SBA02_20261108T114605")
    ships = [point("running", *lonlat(45, 50), length_m=180, engine="running", cog=90),
             point("idle", *lonlat(20, 58), length_m=100, engine="off"),
             point("outside", 30.0, 43.0),
             point("on-land", *lonlat(30, 3))]
    out, summary = thermal_sim.simulate(background, ships, WHEN, "test", "test.geojson", data_dir=tmp_path / "data")
    assert out.name == "SIMULATED_test_20261108T114605" and summary["simulated"]
    assert summary["ships_injected"] == 2 and summary["running"] == 1
    assert summary["dropped"] == {"outside_footprint": 1, "not_clear_sea": 1}
    with rasterio.open(out / "lst.tiff") as raster:
        lst = raster.read(1)
        assert raster.tags()["SIMULATED"] == "true"
    assert lst[45, 50] == round(SEA_CK + 276)                    # hull peak 2.76 K at the ship's pixel centre
    assert lst[30, 50] == SEA_CK + 60                            # real +2.0 K cue clipped to texture_clip_k
    assert lst[45, 30] == round(SEA_CK - 35 * (1 - 600 / 1500))  # wake 600 m astern on course 090
    assert lst[20, 58] == SEA_CK + 10                            # engine off: idle 0.1 K
    assert lst[62, 62] == 65535 and lst[30, 3] == 28000          # nodata and land untouched
    detected = thermal.analyse(out, data_dir=tmp_path / "data")
    assert detected["simulated"] and detected["cues"] == 1 and detected["wake_hints"] == 1
    # Hull pixels above the 1.0 K floor: d < sigma*sqrt(2 ln 2.76) = 45*1.425 = 64 m -> 13 pixels, minus the
    # one 60 m astern, where the wake (-0.35 x 0.96) takes 2.76 x exp(-3600/4050) = 1.13 K down to 0.80 K.
    cue = json.loads((tmp_path / "data" / "thermal" / out.name / "thermal.geojson").read_text())["features"][0]
    assert cue["properties"]["pixels"] == 12 and cue["properties"]["status"].startswith("SIMULATED")
    result = fuse.fuse(out.name, ships[:2], WHEN, "test.geojson", data_dir=tmp_path / "data", ships_simulated=True)
    assert result["simulated"] and result["counts"]["sar+thermal"] == 1 and result["counts"]["sar_cold"] == 1


def test_scenario_file_is_labelled_and_timed():
    features, when, label, source = thermal_sim.load_scenario(ships=thermal_sim.ROOT / "docs/demo/thermal_scenario.geojson")
    assert when == WHEN and label == "thermal-scenario" and len(features) == 6
    collection = json.loads((thermal_sim.ROOT / "docs/demo/thermal_scenario.geojson").read_text())
    assert collection["simulated"] is True and "ILLUSTRATIVE" in collection["description"]
    assert all(str(f["properties"]["mmsi"]).startswith("999") for f in features if f["properties"]["mmsi"])
    assert sum(f["properties"].get("sar_detected", True) is False for f in features) == 1
