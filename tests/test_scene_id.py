import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError
import base64

import numpy as np
import pyogrio
import pytest
import rasterio
from rasterio.transform import from_bounds
from shapely import to_wkb
from shapely.geometry import box
import yaml

from maris import detect, preprocess, scene_id
from maris import fetch_s1 as fetch


FIXTURES = Path(__file__).parent / "fixtures" / "scene_id"
RECIPE = json.loads((FIXTURES / "scene.json").read_text())
PRODUCT = RECIPE["product_name"]


@pytest.mark.parametrize("spelling", [PRODUCT, PRODUCT + ".SAFE", " \t" + PRODUCT + ".SAFE\n"])
def test_canonical_and_run_dir(spelling, monkeypatch, tmp_path):
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    assert scene_id.canonical(spelling) == PRODUCT
    assert scene_id.run_dir(spelling) == tmp_path / "runs" / PRODUCT
    assert scene_id.run_dir(spelling, tmp_path / "explicit") == tmp_path / "explicit" / "runs" / PRODUCT


@pytest.mark.parametrize("name", [None, "", "../other", PRODUCT + ".SAFE.SAFE", PRODUCT + "/other",
    PRODUCT.replace("20261124", "20261324"), PRODUCT.replace("040502", "040437")])
def test_invalid_identity(name):
    with pytest.raises(ValueError):
        scene_id.canonical(name)


def test_data_root_fallback(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("MARIS_DATA", raising=False)
    monkeypatch.setattr(scene_id, "ROOT", tmp_path)
    assert scene_id.run_dir(PRODUCT) == tmp_path / "data" / "runs" / PRODUCT
    assert f"MARIS_DATA={tmp_path / 'data'}" in capsys.readouterr().err


@pytest.mark.parametrize("alias", [False, True])
def test_migration_preserves_files_and_replaces_alias(tmp_path, alias, monkeypatch, capsys):
    source = tmp_path / "runs" / (PRODUCT + ".SAFE")
    source.mkdir(parents=True)
    (source / "sigma0.tif").write_bytes(b"immutable fixture data")
    (source / "chips").mkdir()
    (source / "chips" / "one.png").write_bytes(b"chip data")
    target = source.with_name(PRODUCT)
    if alias:
        target.symlink_to(source.name, target_is_directory=True)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    scene_id.main(["--migrate"])
    assert "Moved" in capsys.readouterr().out
    assert not source.exists() and not target.is_symlink()
    assert (target / "sigma0.tif").read_bytes() == b"immutable fixture data"
    assert (target / "chips" / "one.png").read_bytes() == b"chip data"
    assert scene_id.migrate(tmp_path) == []


def test_migration_merges_disjoint_files(tmp_path):
    source = tmp_path / "runs" / (PRODUCT + ".SAFE")
    target = source.with_name(PRODUCT)
    for directory in (source, target):
        (directory / "chips").mkdir(parents=True)
    (source / "chips" / "one").write_bytes(b"one")
    (target / "chips" / "two").write_bytes(b"two")
    assert scene_id.migrate(tmp_path)
    assert sorted(p.name for p in (target / "chips").iterdir()) == ["one", "two"]
    assert not source.exists()


@pytest.mark.parametrize("conflict", ["file", "symlink", "other-alias"])
def test_migration_preflights_collisions_before_any_move(tmp_path, conflict):
    # Earlier sorted product must also remain unchanged when a later one conflicts.
    earlier = PRODUCT.replace("S1D", "S1A") + ".SAFE"
    for name in (earlier, PRODUCT + ".SAFE", PRODUCT):
        (tmp_path / "runs" / name).mkdir(parents=True)
    source = tmp_path / "runs" / (PRODUCT + ".SAFE")
    target = source.with_name(PRODUCT)
    (source / "sigma0.tif").write_bytes(b"source")
    if conflict == "file":
        (target / "sigma0.tif").write_bytes(b"destination")
    elif conflict == "symlink":
        (target / "sigma0.tif").symlink_to("missing")
    else:
        target.rmdir()
        target.symlink_to("elsewhere", target_is_directory=True)
    with pytest.raises(FileExistsError):
        scene_id.migrate(tmp_path)
    assert (source / "sigma0.tif").read_bytes() == b"source"
    assert (tmp_path / "runs" / earlier).is_dir()
    if conflict == "file":
        assert (target / "sigma0.tif").read_bytes() == b"destination"


@pytest.mark.parametrize("time", [RECIPE["annotation_time"], RECIPE["midpoint_time"],
    "2026-11-24T04:04:37Z", "2026-11-24T04:05:02Z", "2026-11-24T06:04:37.406696+02:00"])
def test_acquisition_interval(time):
    assert scene_id.acquisition_in_interval(time, PRODUCT + ".SAFE")


@pytest.mark.parametrize("time", ["2026-11-24T04:04:36.999999Z", "2026-11-24T04:05:02.000001Z"])
def test_acquisition_outside_interval(time):
    assert not scene_id.acquisition_in_interval(time, PRODUCT)
    with pytest.raises(ValueError, match="acquisition_time disagrees"):
        preprocess.validate_tags({"acquisition_time": time}, preprocess.scene_metadata(PRODUCT), "sigma0.tif")


def test_naive_acquisition_refused():
    with pytest.raises(ValueError, match="timezone"):
        scene_id.acquisition_in_interval("2026-11-24T04:04:37", PRODUCT)


@pytest.mark.parametrize("writer", ["grd", "fetch_s1"])
def test_fractional_time_and_safe_tags_through_preprocess_detect(tmp_path, monkeypatch, writer):
    run = tmp_path / "runs" / PRODUCT
    run.mkdir(parents=True)
    height, width = RECIPE["shape"]
    power = np.empty((2, height, width), dtype="float32")
    power[:] = np.array(RECIPE["background_power"])[:, None, None]
    for column in RECIPE["ship_columns"]:
        power[:, RECIPE["ship_row"], column] = RECIPE["ship_power"]
    with rasterio.open(run / "sigma0.tif", "w", driver="GTiff", height=height, width=width,
                       count=2, dtype="float32", crs="EPSG:4326", nodata=float("nan"),
                       transform=from_bounds(*RECIPE["bbox"], width, height)) as image:
        image.write(power)
        if writer == "grd":
            image.update_tags(product_name=PRODUCT + ".SAFE", acquisition_time=RECIPE["annotation_time"])
        else:
            image.update_tags(product_name=PRODUCT + ".SAFE", scene_id=PRODUCT + ".SAFE",
                              acquisition_time_utc=RECIPE["midpoint_time"])
    (tmp_path / "context").mkdir()
    pyogrio.raw.write(str(tmp_path / "context" / "land.gpkg"),
                     np.array([to_wkb(box(30, 45, 30.1, 45.1))]), [], [],
                     driver="GPKG", layer="land", crs="EPSG:4326", geometry_type="Polygon")
    config = yaml.safe_load((preprocess.ROOT / "config.yaml").read_text())
    config["preprocess"].update(coast_buffer_m=0, tile_size_px=64, tile_overlap_px=0)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    preprocess.main(["--scene", PRODUCT + ".SAFE", "--config", str(config_path)])
    detect.main(["--scene", PRODUCT, "--config", str(config_path)])
    prepared = json.loads((run / "preprocess.summary.json").read_text())
    features = json.loads((run / "detect.geojson").read_text())["features"]
    assert prepared["scene_id"] == PRODUCT
    assert prepared["counts"]["sea_pixels"] == RECIPE["expected_sea_pixels"]
    assert len(features) == RECIPE["expected_ships"]
    assert features[0]["properties"]["pixel_col"] == RECIPE["expected_ship_column"]
    assert features[0]["properties"]["length_m"] == RECIPE["expected_ship_length_m"]
    assert not (tmp_path / "runs" / (PRODUCT + ".SAFE")).exists()


COVERAGE = json.loads((FIXTURES / "coverage.json").read_text())


@pytest.fixture
def fetch_settings():
    return fetch.load_config(fetch.ROOT / "config.yaml")["sentinelhub"]


@pytest.mark.parametrize("case", COVERAGE["cases"])
def test_coverage_by_hand(case, fetch_settings, capsys):
    scene = {"footprint": COVERAGE["footprint"]}
    if case["accepted"]:
        assert fetch.check_coverage(scene, case["bbox"], fetch_settings) == pytest.approx(case["fraction"])
    else:
        with pytest.raises(ValueError, match=f"bbox covers {case['fraction']:.2%}"):
            fetch.check_coverage(scene, case["bbox"], fetch_settings)
    assert f"Scene footprint coverage: {case['fraction']:.2%}" in capsys.readouterr().out


@pytest.mark.parametrize("footprint", [None, COVERAGE["footprint"]])
@pytest.mark.parametrize("force", [False, True])
def test_footprint_refusal_before_authentication_or_writes(tmp_path, monkeypatch, fetch_settings, footprint, force):
    row = {"product_name": PRODUCT + ".SAFE", "start_time": "2026-11-24T04:04:37Z",
           "stop_time": "2026-11-24T04:05:02Z", "footprint": footprint}
    (tmp_path / "scenes.json").write_text(json.dumps([row]))
    auth = Mock(side_effect=AssertionError("unexpected authentication"))
    opener = Mock(side_effect=AssertionError("unexpected request"))
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", auth)
    monkeypatch.setattr(fetch, "build_opener", opener)
    with pytest.raises(ValueError, match="footprint"):
        fetch.fetch_scene(tmp_path, PRODUCT, [28, 42, 28.05, 43], fetch_settings,
                          fetch.ROOT / "config.yaml", force=force)
    auth.assert_not_called()
    opener.assert_not_called()
    assert not (tmp_path / "raw").exists() and not (tmp_path / "runs").exists()


class FakeProcessServer:
    """In-memory HTTP boundary: 429s followed by a recorded tiny TIFF response."""

    def __init__(self, failures, retry_after=None, code=429):
        self.failures, self.retry_after, self.code = failures, retry_after, code
        self.bodies = []
        self.record = json.loads((FIXTURES.parent / "fetch_s1" / "response.json").read_text())

    def open(self, request, timeout):
        assert timeout == 120
        self.bodies.append(json.loads(request.data))
        if len(self.bodies) <= self.failures:
            headers = {} if self.retry_after is None else {"retry-after": self.retry_after}
            raise HTTPError(request.full_url, self.code, "fixture", headers, BytesIO(b"rate limited"))
        response = Mock(headers=self.record["headers"])
        response.read.return_value = base64.b64decode(self.record["body_base64"])
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        return response


def process_client(tmp_path, monkeypatch, settings, server):
    monkeypatch.setattr(fetch, "build_opener", lambda *args: server)
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", lambda self: Mock(session_headers={}))
    scene = fetch.resolve_scene(tmp_path, PRODUCT)
    payload = fetch.request_payload(scene, server.record["bbox"], *server.record["size"], settings)
    return fetch.ProcessClient(settings, tmp_path / "raw"), payload


def test_429_backoff_same_tile_and_cached_tiles_never_requested(tmp_path, monkeypatch, fetch_settings):
    server = FakeProcessServer(failures=6)
    client, payload = process_client(tmp_path, monkeypatch, fetch_settings, server)
    waits = []
    monkeypatch.setattr(fetch.time, "sleep", waits.append)
    expected = base64.b64decode(server.record["body_base64"])
    assert client.get(payload) == expected
    assert waits == COVERAGE["backoff_seconds"]
    assert client.requests == 7 and len(server.bodies) == 7
    assert all(body == payload for body in server.bodies)
    assert client.get(payload) == expected
    auth = Mock(side_effect=AssertionError("cached tile must not authenticate"))
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", auth)
    cached = fetch.ProcessClient(fetch_settings, tmp_path / "raw")
    assert cached.get(payload) == expected
    assert cached.cache_hits == 1 and cached.requests == 0
    assert len(server.bodies) == 7
    auth.assert_not_called()


@pytest.mark.parametrize("header,expected", [("0", 0), ("12", 12), ("300", 300),
    ("invalid", 30), ("NaN", 30), ("Fri, 27 Nov 2026 22:00:15 GMT", 15)])
def test_429_retry_after(tmp_path, monkeypatch, fetch_settings, header, expected):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 27, 22, 0, 0, tzinfo=timezone.utc)

    server = FakeProcessServer(failures=1, retry_after=header)
    client, payload = process_client(tmp_path, monkeypatch, fetch_settings, server)
    monkeypatch.setattr(fetch, "datetime", FixedClock)
    waits = []
    monkeypatch.setattr(fetch.time, "sleep", waits.append)
    client.get(payload)
    assert client.requests == 2 and waits == [expected]


@pytest.mark.parametrize("code,attempts", [(429, 7), (400, 1), (500, 1)])
def test_http_failure_is_bounded_and_never_cached(tmp_path, monkeypatch, fetch_settings, code, attempts):
    server = FakeProcessServer(failures=20, code=code)
    client, payload = process_client(tmp_path, monkeypatch, fetch_settings, server)
    waits = []
    monkeypatch.setattr(fetch.time, "sleep", waits.append)
    with pytest.raises(ValueError, match=f"HTTP {code}") as error:
        client.get(payload)
    if code == 429:
        assert "exhausted 6 retries" in str(error.value)
    assert client.requests == len(server.bodies) == attempts
    assert waits == (COVERAGE["backoff_seconds"] if code == 429 else [])
    assert not (tmp_path / "raw").exists()


@pytest.mark.parametrize("module_name,worker,args,index,suffix", [
    ("preprocess", "preprocess", ["--scene", PRODUCT], 1, ""),
    ("fetch_s1", "fetch_scene", ["--scene", PRODUCT, "--hotspot", "poti"], 0, ""),
    ("grd", "run", ["--scene", PRODUCT], 2, ""),
    ("ais_lookup", "write_scene", ["--scene", PRODUCT], 0, ""),
    ("app_data", "prepare_overlay", ["--prepare", "--scene", PRODUCT], 0, ""),
    ("gfw", "collect", ["sar", "--bbox", *map(str, RECIPE["bbox"]),
                       "--start", "2026-11-24", "--end", "2026-11-25"], 5, ""),
    ("landmask", "cached_archive", ["--download"], 0, "raw"),
    ("ais_logger", "write_coverage", ["--coverage"], 0, "ais/ais.sqlite"),
])
def test_cli_data_root_fallbacks(module_name, worker, args, index, suffix, tmp_path, monkeypatch, capsys):
    import importlib

    class FixtureStop(RuntimeError):
        pass

    module = importlib.import_module("maris." + module_name)
    monkeypatch.delenv("MARIS_DATA", raising=False)
    monkeypatch.setattr(scene_id, "ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", [module_name, *args])
    calls = []

    def stop(*values, **kwargs):
        calls.append(values)
        raise FixtureStop()

    monkeypatch.setattr(module, worker, stop)
    with pytest.raises(FixtureStop):
        module.main()
    assert calls[0][index] == tmp_path / "data" / suffix
    assert f"MARIS_DATA={tmp_path / 'data'}" in capsys.readouterr().err


def test_scenes_cli_data_root_fallback(tmp_path, monkeypatch, capsys):
    from maris import scenes

    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "scenes.json").write_text("[]")
    monkeypatch.delenv("MARIS_DATA", raising=False)
    monkeypatch.setattr(scene_id, "ROOT", tmp_path)
    scenes.main(["--list"])
    assert f"MARIS_DATA={tmp_path / 'data'}" in capsys.readouterr().err


@pytest.mark.parametrize("key,value", [("max_retries", 7), ("max_retries", 0),
    ("retry_initial_seconds", 0), ("retry_max_seconds", 241),
    ("min_scene_coverage_fraction", 0), ("min_scene_coverage_fraction", 1.01),
    ("min_scene_coverage_fraction", float("nan"))])
def test_fetch_policy_config_validation(key, value, tmp_path):
    config = yaml.safe_load((fetch.ROOT / "config.yaml").read_text())
    config["sentinelhub"][key] = value
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError, match="invalid sentinelhub"):
        fetch.load_config(path)


@pytest.mark.parametrize("output_stage", ["calibrated", "warped"])
def test_grd_merge_keeps_noise_calibration_and_canonical_tags(tmp_path, output_stage):
    from maris import grd
    from rasterio.control import GroundControlPoint

    height, width = RECIPE["shape"]
    west, south, east, north = RECIPE["bbox"]
    gcps = [GroundControlPoint(row=row, col=col, x=lon, y=lat)
            for row, lat in [(0, north), (height, south)]
            for col, lon in [(0, west), (width, east)]]
    measurement = tmp_path / "dn.tiff"
    with rasterio.open(measurement, "w", driver="GTiff", height=height, width=width,
                       count=1, dtype="uint16", gcps=gcps, crs="EPSG:4326", nodata=0) as image:
        image.write(np.full((height, width), 10, dtype="uint16"), 1)
    fixtures = FIXTURES.parent / "grd"
    settings = grd.load_settings(grd.ROOT / "config.yaml")
    settings["noise_max_nesz_db"] = 20  # Hand-arithmetic A≈2 fixture, as in test_grd.py.
    scene = {"product_name": PRODUCT + ".SAFE", "start_time": RECIPE["annotation_time"]}
    calibrated = tmp_path / "calibrated.tif"
    grd.calibrate_measurement(measurement, grd.Calibration(fixtures / "calibration.xml"),
                              calibrated, settings, scene, noise=grd.Noise(fixtures / "noise.xml"))
    with rasterio.open(calibrated) as image:
        # Fixture LUT at (0, 0): DN=10, range noise=4, azimuth=1, A=2.
        assert image.read(1)[0, 0] == pytest.approx((100 - 4) / 4)
    output = calibrated
    if output_stage == "warped":
        output = tmp_path / "sigma0.tif"
        grd.warp_measurements({"VV": calibrated, "VH": calibrated}, output, settings, scene)
    with rasterio.open(output) as image:
        assert image.tags()["product_name"] == PRODUCT
        assert image.tags()["scene_id"] == PRODUCT
        assert image.tags()["thermal_noise_removal"] == "applied"
        preprocess.validate_tags(image.tags(), preprocess.scene_metadata(PRODUCT), output.name)
