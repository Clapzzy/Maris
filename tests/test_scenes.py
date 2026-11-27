from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from maris import scenes
from maris.ais_logger import Archive


FIXTURES = Path(__file__).parent / "fixtures" / "scenes"


@pytest.fixture
def config():
    return scenes.load_config(scenes.ROOT / "config.yaml")


@pytest.fixture
def pages():
    return [json.loads((FIXTURES / f"page{i}.json").read_text()) for i in (1, 2)]


def test_hotspots(config):
    assert config["hotspots"] == {
        "bosphorus": [28.8, 41.0, 29.8, 41.6],
        "bg_ro_coast": [27.6, 42.0, 29.9, 45.2],
        "poti": [40.6, 41.7, 41.8, 42.5],
    }


def test_query(config):
    url = scenes.query_url(config, scenes.utc("2026-11-20T00:00:00Z"),
                           scenes.utc("2026-11-30T00:00:00Z"))
    assert urlsplit(url).hostname == "catalogue.dataspace.copernicus.eu"
    query = parse_qs(urlsplit(url).query)
    assert query["$filter"] == [
        "Collection/Name eq 'SENTINEL-1' and "
        "Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'productType' "
        "and att/OData.CSC.StringAttribute/Value eq 'IW_GRDH_1S') and "
        "ContentDate/Start ge 2026-11-20T00:00:00Z and "
        "ContentDate/Start lt 2026-11-30T00:00:00Z and "
        "OData.CSC.Intersects(area=geography'SRID=4326;"
        "POLYGON((27.4 40.9,41.8 40.9,41.8 46.7,27.4 46.7,27.4 40.9))')"]
    assert query["$expand"] == ["Attributes"]
    assert query["$orderby"] == ["ContentDate/Start asc"]
    assert query["$top"] == ["100"]


def test_recorded_fields(pages, config):
    first = scenes.normalize(pages[0]["value"][0], config["hotspots"])
    assert first == {
        "product_name": "S1A_IW_GRDH_1SDV_20241120T041316_20241120T041341_056633_06F272_9023.SAFE",
        "id": "aec9f83c-cd56-4218-a85a-44da2b73bbd3",
        "start_time": "2024-11-20T04:13:16.548807Z",
        "stop_time": "2024-11-20T04:13:41.548590Z",
        "footprint": {"type": "Polygon", "coordinates": [[
            [30.61141, 45.696148], [31.041473, 47.193745],
            [27.648151, 47.595356], [27.310339, 46.097389], [30.61141, 45.696148]]]},
        "orbit_direction": "DESCENDING", "relative_orbit": 36,
        "s3_path": "/eodata/Sentinel-1/SAR/IW_GRDH_1S/2024/11/20/"
                   "S1A_IW_GRDH_1SDV_20241120T041316_20241120T041341_056633_06F272_9023.SAFE",
        "hotspots": [],
    }
    second = scenes.normalize(pages[1]["value"][0], config["hotspots"])
    assert second["id"] == "924ba317-6e07-4500-b754-b70526134b76"
    assert second["start_time"] == "2024-11-20T04:13:41.550088Z"
    assert second["stop_time"] == "2024-11-20T04:14:06.548374Z"
    assert second["hotspots"] == ["bg_ro_coast"]


def test_optional_metadata(pages, config):
    product = deepcopy(pages[0]["value"][0])
    del product["Attributes"]
    del product["S3Path"]
    result = scenes.normalize(product, config["hotspots"])
    assert result["orbit_direction"] is None
    assert result["relative_orbit"] is None
    assert result["s3_path"] is None


def test_paging_and_pacing(pages, config):
    now, calls, delays = [0.0], [], []
    pages[1].pop("@odata.nextLink")

    def fetch(url, timeout):
        calls.append((url, timeout, now[0]))
        return pages[len(calls) - 1]

    def sleep(delay):
        delays.append(delay)
        now[0] += delay

    client = scenes.Catalogue(config["scenes"], fetch, lambda: now[0], sleep)
    result = list(client.products(scenes.ENDPOINT))
    assert [p["Id"] for p in result] == ["aec9f83c-cd56-4218-a85a-44da2b73bbd3",
                                              "924ba317-6e07-4500-b754-b70526134b76"]
    assert calls == [(scenes.ENDPOINT, 30, 0), (pages[0]["@odata.nextLink"], 30, 1)]
    assert delays == [1]
    assert client.requests == 2


@pytest.mark.parametrize("next_url,limit,reason", [
    (scenes.ENDPOINT + "?$skip=1", 1, "budget exhausted"),
    (scenes.ENDPOINT, 100, "paging loop"),
    ("https://example.invalid/data", 100, "allowed endpoint"),
    ("http://catalogue.dataspace.copernicus.eu/odata/v1/Products", 100, "allowed endpoint"),
])
def test_paging_guardrails(config, next_url, limit, reason):
    config["scenes"]["max_requests"] = limit
    calls = []

    def fetch(url, timeout):
        calls.append(url)
        return {"value": [], "@odata.nextLink": next_url}

    client = scenes.Catalogue(config["scenes"], fetch)
    with pytest.raises(ValueError, match=reason):
        list(client.products(scenes.ENDPOINT))
    assert calls == [scenes.ENDPOINT]


@pytest.mark.parametrize("shape,box,expected", [
    ("triangle", [3, 3, 4, 4], False),  # bbox overlaps; x+y > 4
    ("triangle", [1, 1, 1.5, 1.5], True),  # box enclosed
    ("triangle", [-1, -1, 5, 5], True),  # footprint enclosed
    ("triangle", [4, 0, 5, 1], True),  # single shared vertex
    ("triangle", [1, -1, 2, 5], True),  # crossing edges
    ("with_hole", [3, 3, 4, 4], False),
    ("with_hole", [1, 3, 3, 4], True),
    ("islands", [2, 2, 2.5, 2.5], False),
    ("islands", [3.2, 3.2, 3.8, 3.8], True),
])
def test_actual_polygon_intersection(shape, box, expected):
    geometry = json.loads((FIXTURES / "geometry.json").read_text())
    assert scenes.intersects(geometry[shape], box) is expected


@pytest.mark.parametrize("key,value", [("max_requests", 101), ("max_requests", 0),
                                        ("request_interval_seconds", 0.5),
                                        ("timeout_seconds", float("inf"))])
def test_invalid_settings(config, tmp_path, key, value):
    config["scenes"][key] = value
    path = tmp_path / "config.yaml"
    path.write_text(scenes.yaml.safe_dump(config))
    with pytest.raises(ValueError):
        scenes.load_config(path)


def make_archive(data_dir, empty=False):
    path = data_dir / "ais" / "ais.sqlite"
    archive = Archive(path)
    try:
        if not empty:
            rows = json.loads((FIXTURES / "ais.json").read_text())
            archive.db.executemany("INSERT INTO positions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows["positions"])
            archive.db.executemany("INSERT INTO static_data VALUES (?, ?, ?, ?, ?, ?)", rows["static_data"])
    finally:
        archive.close()
    return path


def test_archive_bounds_are_read_only(tmp_path):
    path = make_archive(tmp_path)
    before = path.read_bytes()
    assert scenes.ais_bounds(path) == {
        "status": "available", "min_time": "2024-11-20T03:43:16.548807Z",
        "max_time": "2024-11-20T04:43:41.548590Z",
    }
    assert path.read_bytes() == before


@pytest.mark.parametrize("empty", [True, False])
def test_missing_and_empty_archive(tmp_path, empty):
    path = tmp_path / "ais" / "ais.sqlite"
    if empty:
        make_archive(tmp_path, empty=True)
    assert scenes.ais_bounds(path) == {
        "status": "empty" if empty else "missing", "min_time": None, "max_time": None,
    }
    assert path.exists() is empty


@pytest.mark.parametrize("shift_start,shift_stop,expected", [
    (0, 0, True), (1, 0, False), (0, -1, False), (-1, 1, True),
])
def test_padded_boundaries_are_inclusive(tmp_path, pages, config, shift_start, shift_stop, expected):
    path = make_archive(tmp_path)
    bounds = scenes.ais_bounds(path)
    bounds["min_time"] = scenes.iso(scenes.utc(bounds["min_time"]) + timedelta(microseconds=shift_start))
    bounds["max_time"] = scenes.iso(scenes.utc(bounds["max_time"]) + timedelta(microseconds=shift_stop))
    first = scenes.normalize(pages[0]["value"][0], config["hotspots"])
    second = scenes.normalize(pages[1]["value"][0], config["hotspots"])
    assert scenes.covered(first, bounds, 30) is expected
    assert scenes.covered(second, bounds, 30) is False


def test_timestamp_normalization():
    assert scenes.iso(scenes.utc("2024-11-20T06:13:16.548807+02:00")) == "2024-11-20T04:13:16.548807Z"
    with pytest.raises(ValueError, match="timezone"):
        scenes.utc("2024-11-20T04:13:16")


def test_cli_outputs_and_offline_listing(tmp_path, monkeypatch, pages, capsys):
    make_archive(tmp_path)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    calls = []

    def fetch(url, timeout):
        calls.append((url, timeout))
        # Reverse catalogue order to prove chronological persistence/listing.
        return {"value": pages[1]["value"] + pages[0]["value"]}

    monkeypatch.setattr(scenes, "fetch_json", fetch)
    scenes.main(["--start", "2024-11-20", "--end", "2024-11-30"])
    catalogue = json.loads((tmp_path / "scenes.json").read_text())
    summary = json.loads((tmp_path / "scenes.summary.json").read_text())
    assert [scene["id"] for scene in catalogue] == [
        "aec9f83c-cd56-4218-a85a-44da2b73bbd3", "924ba317-6e07-4500-b754-b70526134b76"]
    assert [scene["in_ais_window"] for scene in catalogue] == [True, False]
    assert summary["scene_count"] == 2
    assert summary["in_ais_window_count"] == 1
    assert summary["hotspot_counts"] == {"bosphorus": 0, "bg_ro_coast": 1, "poti": 0}
    assert summary["start_inclusive"] == "2024-11-20T00:00:00Z"
    assert summary["end_exclusive"] == "2024-11-30T00:00:00Z"
    assert summary["thresholds"]["ais_padding_minutes"] == 30
    assert summary["ais_archive"]["status"] == "available"
    assert summary["inputs"]["ais"] == str(tmp_path / "ais" / "ais.sqlite")
    assert summary["requests"] == 1
    assert summary["runtime_seconds"] >= 0
    assert calls == [(summary["query_url"], 30)]
    assert "Scenes=2 AIS-covered=1" in capsys.readouterr().out

    def forbidden(*args, **kwargs):
        pytest.fail("--list must not access the network or AIS database")

    monkeypatch.setattr(scenes, "fetch_json", forbidden)
    monkeypatch.setattr(scenes, "ais_bounds", forbidden)
    scenes.main(["--list"])
    assert capsys.readouterr().out.splitlines() == [
        "2024-11-20T06:13:16+02:00 S1A hotspots=- AIS=yes",
        "2024-11-20T06:13:41+02:00 S1A hotspots=bg_ro_coast AIS=no",
    ]


@pytest.mark.parametrize("has_product", [True, False])
def test_cli_without_ais_and_empty_catalogue(tmp_path, monkeypatch, pages, has_product):
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr(scenes, "fetch_json", lambda *args: {"value": pages[0]["value"] if has_product else []})
    scenes.main(["--start", "2024-11-20", "--end", "2024-11-30"])
    catalogue = json.loads((tmp_path / "scenes.json").read_text())
    summary = json.loads((tmp_path / "scenes.summary.json").read_text())
    assert len(catalogue) == int(has_product)
    assert all(scene["in_ais_window"] is False for scene in catalogue)
    assert summary["ais_archive"] == {"status": "missing", "min_time": None, "max_time": None}
    assert summary["scene_count"] == int(has_product)
    assert not (tmp_path / "ais").exists()


def test_budget_failure_does_not_publish(tmp_path, monkeypatch, pages, config, capsys):
    config["scenes"]["max_requests"] = 1
    config_path = tmp_path / "config.yaml"
    config_path.write_text(scenes.yaml.safe_dump(config))
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr(scenes, "fetch_json", lambda *args: pages[0])
    with pytest.raises(SystemExit) as error:
        scenes.main(["--config", str(config_path), "--start", "2024-11-20", "--end", "2024-11-30"])
    assert error.value.code == 2
    assert "budget exhausted" in capsys.readouterr().err
    assert not (tmp_path / "scenes.json").exists()
    assert not (tmp_path / "scenes.summary.json").exists()


@pytest.mark.parametrize("existing_name", ["scenes.json", "scenes.summary.json"])
def test_existing_output_is_preserved_before_fetch(tmp_path, monkeypatch, existing_name, capsys):
    path = tmp_path / existing_name
    path.write_text("preserve this fixture\n")
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))

    def forbidden(*args, **kwargs):
        pytest.fail("existing data must be checked before network requests")

    monkeypatch.setattr(scenes, "fetch_json", forbidden)
    with pytest.raises(SystemExit) as error:
        scenes.main(["--start", "2024-11-20", "--end", "2024-11-30"])
    assert error.value.code == 2
    assert "refusing to overwrite" in capsys.readouterr().err
    assert path.read_text() == "preserve this fixture\n"


@pytest.mark.parametrize("args", [[], ["--start", "2024-11-20"],
                                   ["--start", "invalid", "--end", "2024-11-30"],
                                   ["--start", "2024-11-30", "--end", "2024-11-20"],
                                   ["--start", "2024-11-20", "--end", "2024-11-20"],
                                   ["--list", "--start", "2024-11-20"]])
def test_cli_invalid_dates_never_fetch(tmp_path, monkeypatch, args):
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))

    def forbidden(*args, **kwargs):
        pytest.fail("invalid arguments must not reach the network")

    monkeypatch.setattr(scenes, "fetch_json", forbidden)
    with pytest.raises(SystemExit) as error:
        scenes.main(args)
    assert error.value.code == 2
    assert not (tmp_path / "scenes.json").exists()


def test_sofia_summer_time(capsys):
    scenes.list_scenes([{
        "id": "summer", "start_time": "2024-07-01T20:00:00Z", "product_name": "S1B_FIXTURE",
        "hotspots": ["poti"], "in_ais_window": False,
    }], "Europe/Sofia")
    assert capsys.readouterr().out == "2024-07-01T23:00:00+03:00 S1B hotspots=poti AIS=no\n"
