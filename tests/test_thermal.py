from datetime import datetime, timezone
import json

import numpy as np
import pytest
import rasterio

from maris import thermal
from thermal_helpers import TRANSFORM, arrays, lonlat, pixel_xy, write_product

NAME = "Test-Sea_LSTPRECISION_SBA02_20261108T114605"


@pytest.fixture
def settings():
    return thermal.load_config()


def test_config_has_honest_floor(settings):
    # The floor is what keeps sea texture out (see the Shabla probe in the proposal).
    assert settings["min_anomaly_k"] == 1.0 and settings["coast_buffer_m"] == 900


def test_product_files_both_layouts(tmp_path):
    hack = write_product(tmp_path / NAME)
    open_data = write_product(tmp_path / "LSTPRECISION_SBA01_B5Z0Q1H9_20260213T092026Z", layout="open")
    assert thermal.product_files(hack)["lst"].name == "lst.tiff"
    files = thermal.product_files(open_data)
    assert files["lst"].name.endswith("_LST.tiff") and files["mask"].name.endswith("_SCL_MASK_30M.tiff")
    with pytest.raises(ValueError):
        thermal.product_files(tmp_path)


def test_acquisition_time_sources(tmp_path):
    utc = timezone.utc
    assert thermal.acquisition_time(tmp_path / NAME, None) == (datetime(2026, 11, 8, 11, 46, 5, tzinfo=utc), "folder name")
    when, _ = thermal.acquisition_time(tmp_path / "LSTPRECISION_SBA01_B5Z0Q1H9_20260213T092026Z", None)
    assert when == datetime(2026, 2, 13, 9, 20, 26, tzinfo=utc)
    when, source = thermal.acquisition_time(tmp_path / NAME, {"acquisition_datetime": "2026-02-13T09:20:26.425466Z"})
    assert source.startswith("metadata") and when.microsecond == 425466


def test_solar_elevation_against_constellr_metadata_and_geometry():
    # constellr Alaska open-data metadata: view:sun_elevation = -32.62904 at this time and centroid.
    alaska = thermal.solar_elevation(datetime(2026, 2, 13, 9, 20, 26, tzinfo=timezone.utc), 66.143024, -169.887779)
    assert alaska == pytest.approx(-32.63, abs=1.0)
    # Near solar noon at the June solstice: 90 - 43.2 + 23.44 = 70.2 degrees.
    noon = thermal.solar_elevation(datetime(2026, 6, 21, 10, 8, tzinfo=timezone.utc), 43.2, 28.5)
    assert noon == pytest.approx(70.2, abs=1.5)


def test_valid_sea_treats_night_shadow_nodata_as_clear():
    lst, mask = arrays()
    valid = thermal.valid_sea(lst, mask)
    assert valid[30, 30] and not valid[30, 3] and not valid[55, 55] and not valid[62, 62]


def test_find_cues_by_hand(settings):
    lst, mask = arrays()
    kelvin = lst / 100.0
    anomaly, stats, cues = thermal.find_cues(kelvin, thermal.valid_sea(lst, mask), mask[3] == 0,
                                             TRANSFORM, settings)
    # Uniform sea: MAD sigma 0, so the absolute 1.0 K floor is the threshold.
    assert stats["robust_sigma_k"] == 0 and stats["threshold_k"] == 1.0
    # Offshore hot regions: cluster, single pixel, warm patch (coast and cloud pixels excluded).
    assert stats["hot_clusters_before_size_filter"] == 3
    assert stats["rejected"] == {"too_small": 0, "too_large": 1}
    assert [c["pixels"] for c in cues] == [3, 1]
    first, second = cues
    assert first["peak_anomaly_k"] == pytest.approx(2.0) and second["peak_anomaly_k"] == pytest.approx(1.5)
    assert first["row"] == pytest.approx(91 / 3) and first["col"] == pytest.approx(151 / 3)
    assert (second["row"], second["col"]) == (50, 40)
    assert first["coast_distance_m"] == pytest.approx(43 * 30) and second["coast_distance_m"] == pytest.approx(33 * 30)
    assert not first["wake_hint"] and first["lst_c"] == pytest.approx(290.15 - 273.15)
    assert np.isnan(anomaly[55, 55]) and np.isnan(anomaly[30, 3])


def test_wake_hint_from_cold_trail(settings):
    lst, mask = arrays()
    lst[30, 40:46] = 28815 - 40                     # -0.40 K trail 150-300 m west of the cluster
    _, _, cues = thermal.find_cues(lst / 100.0, thermal.valid_sea(lst, mask), mask[3] == 0,
                                   TRANSFORM, settings)
    assert cues[0]["wake_hint"] and cues[0]["coldest_nearby_k"] == pytest.approx(-0.40)


def test_analyse_writes_honest_outputs(tmp_path):
    product = write_product(tmp_path / "in" / NAME)
    summary = thermal.analyse(product, data_dir=tmp_path / "data")
    out = tmp_path / "data" / "thermal" / NAME
    assert sorted(p.name for p in out.iterdir()) == sorted(thermal.OUTPUTS)
    assert summary["cues"] == 2 and summary["simulated"] is False
    assert summary["day_or_night"] == "day" and summary["sun_elevation_source"].startswith("computed")
    assert summary["fractions"]["valid_sea"] == pytest.approx((64 * 56 - 16 - 1) / 64 ** 2)
    collection = json.loads((out / "thermal.geojson").read_text())
    feature = collection["features"][0]
    lon, lat = lonlat(91 / 3, 151 / 3)
    assert feature["geometry"]["coordinates"] == pytest.approx([lon, lat], abs=1e-6)
    assert feature["properties"]["status"] == "thermal cue, unverified"
    assert feature["properties"]["acquisition_time"] == "2026-11-08T11:46:05+00:00"
    with rasterio.open(out / "thermal_anomaly.tif") as raster:
        assert raster.read(1)[30, 50] == pytest.approx(2.0, abs=1e-4)
        x, y = pixel_xy(30, 50)
        assert raster.index(x, y) == (30, 50)
    (south, west), (north, east) = summary["overlay_bounds"]
    assert south < lat < north and west < lon < east


def test_simulated_products_must_keep_prefix(tmp_path):
    product = write_product(tmp_path / NAME)
    (product / "sim.summary.json").write_text(json.dumps({"simulated": True}))
    with pytest.raises(ValueError, match="SIMULATED_"):
        thermal.analyse(product, data_dir=tmp_path / "data")


def test_frozen_sea_is_not_searched(tmp_path):
    # Sea ice: "water" at -30 C with an open lead at -1.8 C would look 28 K hot.
    lst, mask = arrays()
    lst[mask[3] == 1] = round((273.15 - 30) * 100)
    lst[40, 50] = round((273.15 - 1.8) * 100)
    product = write_product(tmp_path / NAME, lst=lst, mask=mask)
    summary = thermal.analyse(product, data_dir=tmp_path / "data")
    assert summary["cues"] == 0 and summary["fractions"]["valid_sea"] == pytest.approx(1 / 64 ** 2)
    assert summary["caveat"].startswith("Mostly frozen sea")
