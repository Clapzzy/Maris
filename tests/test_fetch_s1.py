import base64
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError

import numpy as np
from PIL import Image
import pytest
import rasterio
import yaml

from maris import fetch_s1 as fetch


FIXTURES = Path(__file__).parent / "fixtures" / "fetch_s1"
PRODUCT = "S1D_IW_GRDH_1SDV_20261125T155129_20261125T155154_005626_00ACA7_80F6"


@pytest.fixture
def config():
    return fetch.load_config(fetch.ROOT / "config.yaml")


@pytest.fixture
def scene(tmp_path):
    (tmp_path / "scenes.json").write_bytes((FIXTURES / "scenes.json").read_bytes())
    return fetch.resolve_scene(tmp_path, PRODUCT)


@pytest.fixture
def record():
    return json.loads((FIXTURES / "response.json").read_text())


def fixture_payload(scene, config, record):
    return fetch.request_payload(scene, record["bbox"], *record["size"], config["sentinelhub"])


def mock_http(monkeypatch, record):
    response = Mock()
    response.headers = record["headers"]
    response.read.return_value = base64.b64decode(record["body_base64"])
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    opener = Mock()
    opener.open.return_value = response
    monkeypatch.setattr(fetch, "build_opener", lambda *args: opener)
    return opener


def test_scene_uses_catalogue_interval(scene):
    assert scene["product_name"] == PRODUCT
    assert scene["start_time"] == "2026-11-25T15:51:29.422289Z"
    assert scene["stop_time"] == "2026-11-25T15:51:54.420527Z"
    assert scene["acquisition_time_utc"] == "2026-11-25T15:51:41.921408Z"


def test_scene_fallback_and_explicit_time(tmp_path):
    scene = fetch.resolve_scene(tmp_path, PRODUCT, "2026-11-25T17:51:40+02:00")
    assert scene["start_time"] == "2026-11-25T15:51:29Z"
    assert scene["stop_time"] == "2026-11-25T15:51:54Z"
    assert scene["source"] == "product_name"
    with pytest.raises(ValueError, match="within"):
        fetch.resolve_scene(tmp_path, PRODUCT, "2026-11-25T15:50:00Z")
    with pytest.raises(ValueError, match="timezone"):
        fetch.resolve_scene(tmp_path, PRODUCT, "2026-11-25T15:51:40")


@pytest.mark.parametrize("product", ["../other", "made-up", PRODUCT.replace("1SDV", "1SDH")])
def test_invalid_scene(tmp_path, product):
    with pytest.raises(ValueError, match="official"):
        fetch.resolve_scene(tmp_path, product)


def test_catalogue_mismatch(tmp_path):
    rows = json.loads((FIXTURES / "scenes.json").read_text())
    rows[0]["stop_time"] = "2026-11-26T15:51:54Z"
    (tmp_path / "scenes.json").write_text(json.dumps(rows))
    with pytest.raises(ValueError, match="disagree"):
        fetch.resolve_scene(tmp_path, PRODUCT)


def test_10m_geographic_resolution():
    # WGS84 radius 6378137 m gives 111319.49079327358 m per equatorial degree.
    equator = fetch.make_grid([0, -0.0001, 0.0003, 0.0001], 10)
    assert equator.resolution_degrees == pytest.approx((0.000089831528412, 0.000089831528412))
    assert equator.size == [4, 3]
    latitude60 = fetch.make_grid([0, 59.9999, 0.0003, 60.0001], 10)
    assert latitude60.resolution_degrees == pytest.approx((0.000179663056824, 0.000089831528412))
    assert latitude60.size == [2, 3]


def test_split_geometry_by_hand():
    grid = fetch.Grid((10, 20, 15, 23), 5, 3, (1, 1))
    windows = list(fetch.split_grid(grid, 2))
    assert [(list(w.flatten()), list(b)) for w, b in windows] == [
        ([0, 0, 2, 2], [10, 21, 12, 23]),
        ([2, 0, 2, 2], [12, 21, 14, 23]),
        ([4, 0, 1, 2], [14, 21, 15, 23]),
        ([0, 2, 2, 1], [10, 20, 12, 21]),
        ([2, 2, 2, 1], [12, 20, 14, 21]),
        ([4, 2, 1, 1], [14, 20, 15, 21]),
    ]


def test_real_limit_is_2500():
    grid = fetch.Grid((10, 20, 15, 23), 5001, 2501, (0.001, 0.001))
    windows = list(fetch.split_grid(grid, 2500))
    assert len(windows) == 6
    assert sum(w.width * w.height for w, _ in windows) == 5001 * 2501
    assert windows[-1][0].flatten() == (5000, 2500, 1, 1)
    assert all(w.width <= 2500 and w.height <= 2500 for w, _ in windows)


def test_process_contract(scene, config, record):
    body = fixture_payload(scene, config, record)
    assert body["input"]["data"] == [{
        "type": "sentinel-1-grd", "dataFilter": {
            "timeRange": {"from": "2026-11-25T15:51:28.422289Z", "to": "2026-11-25T15:51:55.420527Z"},
            "acquisitionMode": "IW", "polarization": "DV", "resolution": "HIGH",
        }, "processing": {"backCoeff": "SIGMA0_ELLIPSOID", "orthorectify": True,
                          "demInstance": "COPERNICUS_30"}}]
    assert body["output"] == {"width": 2, "height": 2, "responses": [
        {"identifier": "default", "format": {"type": "image/tiff"}}]}
    assert 'bands: ["VV", "VH", "dataMask"]' in body["evalscript"]
    assert 'units: ["LINEAR_POWER", "LINEAR_POWER", "DN"]' in body["evalscript"]
    assert 'sampleType: "FLOAT32"' in body["evalscript"]


def test_http_cache_and_units(monkeypatch, tmp_path, scene, config, record):
    opener = mock_http(monkeypatch, record)
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", lambda self: Mock(session_headers={}))
    body = fixture_payload(scene, config, record)
    client = fetch.ProcessClient(config["sentinelhub"], tmp_path / "raw")
    content = client.get(body)
    assert content == base64.b64decode(record["body_base64"])
    request = opener.open.call_args.args[0]
    assert request.full_url == "https://sh.dataspace.copernicus.eu/api/v1/process"
    assert request.get_method() == "POST"
    assert json.loads(request.data) == body
    assert opener.open.call_args.kwargs == {"timeout": 120}
    assert client.requests == 1
    assert client.processing_units == [0.125]
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", Mock(side_effect=AssertionError("unexpected auth")))
    rerun = fetch.ProcessClient(config["sentinelhub"], tmp_path / "raw")
    assert rerun.get(body) == content
    assert rerun.requests == 0 and rerun.cache_hits == 1
    assert opener.open.call_count == 1
    assert len(list((tmp_path / "raw").glob("*/response.tif"))) == 1
    assert fetch.request_hash(body) == fetch.request_hash(dict(reversed(list(body.items()))))
    changed = deepcopy(body)
    changed["input"]["data"][0]["dataFilter"]["timeRange"]["to"] = "2026-11-25T15:51:53Z"
    assert fetch.request_hash(body) != fetch.request_hash(changed)


def test_invalid_response_not_cached(monkeypatch, tmp_path, scene, config, record):
    opener = mock_http(monkeypatch, record)
    opener.open.return_value.read.return_value = b'{"error":"rate limit"}'
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", lambda self: Mock(session_headers={}))
    client = fetch.ProcessClient(config["sentinelhub"], tmp_path / "raw")
    with pytest.raises(fetch.rasterio.errors.RasterioIOError):
        client.get(fixture_payload(scene, config, record))
    assert not (tmp_path / "raw").exists()


def test_http_failure_omits_exception_reason(monkeypatch, scene, config, record):
    opener = mock_http(monkeypatch, record)
    opener.open.side_effect = HTTPError("url", 429, "do not expose body", {}, None)
    with pytest.raises(ValueError, match="HTTP 429") as error:
        fetch.post_process(fixture_payload(scene, config, record), config["sentinelhub"], Mock(session_headers={}))
    assert "do not expose" not in str(error.value)


def test_http_failure_includes_server_body_without_caching(monkeypatch, tmp_path, scene, config, record):
    body = (FIXTURES / "invalid-units.json").read_bytes().strip()
    opener = mock_http(monkeypatch, record)
    opener.open.side_effect = HTTPError("url", 400, "Bad Request", {}, BytesIO(body))
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", lambda self: Mock(session_headers={}))
    client = fetch.ProcessClient(config["sentinelhub"], tmp_path / "raw")
    with pytest.raises(ValueError, match="HTTP 400") as error:
        client.get(fixture_payload(scene, config, record))
    assert body.decode() in str(error.value)
    assert "response not cached" in str(error.value)
    assert client.requests == 1
    assert not (tmp_path / "raw").exists()


def test_budget_preflight(scene, config, capsys):
    grid = fetch.Grid((27.6, 42, 29.9, 45.2), 20000, 36000, (0.0001, 0.0001))
    with pytest.raises(ValueError, match="120 requests exceeds budget 40"):
        fetch.plan_requests(scene, grid, config["sentinelhub"])
    assert "Estimated Process requests: 120" in capsys.readouterr().out
    assert len(fetch.plan_requests(scene, grid, config["sentinelhub"], force=True)) == 120


@pytest.mark.parametrize("key,value", [("max_requests", 41), ("max_tile_pixels", 2501),
                                        ("resolution_m", 20), ("base_url", "https://example.invalid"),
                                        ("token_url", "https://example.invalid")])
def test_invalid_settings(tmp_path, config, key, value):
    config["sentinelhub"][key] = value
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError):
        fetch.load_config(path)


@pytest.fixture
def integration(tmp_path, config, monkeypatch):
    config["hotspots"]["tiny"] = [10, 20, 10.0003, 20.0003]
    config["sentinelhub"]["max_tile_pixels"] = 2
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    (tmp_path / "scenes.json").write_bytes((FIXTURES / "scenes.json").read_bytes())
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", lambda self: Mock(session_headers={}))
    records = json.loads((FIXTURES / "mosaic.json").read_text())
    calls = []

    catalog = json.loads((FIXTURES / "catalog.json").read_text())
    catalog["features"][0]["properties"]["datetime"] = "2026-11-25T15:51:29Z"
    catalog["features"][0]["id"] = PRODUCT.rsplit("_", 1)[0] + "_BEEF_CO"
    catalog_calls = []

    def post(payload, timeout):
        body = json.loads(payload.data)
        if payload.full_url.endswith("/search"):
            catalog_calls.append(body)
            response = Mock(headers={})
            response.read.return_value = json.dumps(catalog).encode()
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            return response
        matches = [r for r in records if np.allclose(r["bbox"], body["input"]["bounds"]["bbox"], rtol=0, atol=1e-12)]
        assert len(matches) == 1
        assert body["output"]["width"] == body["output"]["height"] == 2
        response = Mock()
        response.headers = matches[0]["headers"]
        response.read.return_value = base64.b64decode(matches[0]["body_base64"])
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        calls.append(body)
        return response

    opener = Mock()
    opener.open.side_effect = post
    opener.catalog_response = catalog
    opener.catalog_calls = catalog_calls
    monkeypatch.setattr(fetch, "build_opener", lambda *args: opener)
    return path, calls, opener


def cli_args(config_path):
    return ["--scene", PRODUCT + ".SAFE", "--hotspot", "tiny", "--config", str(config_path)]


def test_cli_mosaic_summary_and_preview(integration, tmp_path, capsys):
    config_path, calls, _ = integration
    fetch.main(cli_args(config_path))
    directory = tmp_path / "runs" / PRODUCT
    assert sorted(p.name for p in directory.iterdir()) == sorted(fetch.OUTPUTS)
    expected_vv = np.array([[0.01, 0.1, 0.02, 0.2], [0, np.nan, 0, np.nan],
                            [0.03, 0.3, 0.04, 0.4], [0, np.nan, 0, np.nan]], dtype="float32")
    expected_vh = np.array([[0.001, 0.01, 0.002, 0.02], [0, np.nan, 0, np.nan],
                            [0.003, 0.03, 0.004, 0.04], [0, np.nan, 0, np.nan]], dtype="float32")
    with rasterio.open(directory / "sigma0.tif") as image:
        assert image.crs.to_epsg() == 4326
        assert image.descriptions == ("VV", "VH")
        assert image.dtypes == ("float32", "float32")
        assert np.isnan(image.nodata)
        assert list(image.bounds) == pytest.approx([10, 20, 10.0003, 20.0003])
        assert image.transform.a == pytest.approx(0.000075)
        assert image.transform.e == pytest.approx(-0.000075)
        assert image.tags()["product_name"] == PRODUCT
        assert image.tags()["acquisition_time_utc"] == "2026-11-25T15:51:41.921408Z"
        np.testing.assert_allclose(image.read(1), expected_vv, rtol=1e-7)
        np.testing.assert_allclose(image.read(2), expected_vh, rtol=1e-7)
    summary = json.loads((directory / "fetch.summary.json").read_text())
    assert summary["requests_estimated"] == summary["requests_made"] == len(calls) == 4
    assert summary["cache_hits"] == 0
    assert summary["size"] == [4, 4]
    assert summary["valid_pixel_counts"] == {"VV": 12, "VH": 12}
    assert summary["total_pixels"] == 16
    assert summary["processing_units_reported"] == summary["processing_units_this_run"] == 0.5
    assert summary["processing_units_complete"] is True
    assert summary["thresholds"]["max_tile_pixels"] == 2
    assert summary["inputs"]["scene"] == str(tmp_path / "scenes.json")
    assert len(summary["inputs"]["cached_responses"]) == 4
    with Image.open(directory / "fetch.png") as image:
        assert image.size == (4, 4)
        assert image.info["product_name"] == PRODUCT
        assert image.info["acquisition_time_utc"] == summary["acquisition_time_utc"]
        assert image.getpixel((0, 0)) == (51, 255)  # -20 dB in the fixed -25..0 range
        assert image.getpixel((1, 1)) == (0, 0)
    assert "Estimated Process requests: 4" in capsys.readouterr().out


def test_identical_rerun_is_read_only(integration, tmp_path, monkeypatch):
    path, calls, _ = integration
    fetch.main(cli_args(path))
    directory = tmp_path / "runs" / PRODUCT
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", Mock(side_effect=AssertionError("unexpected auth")))
    fetch.main(cli_args(path))
    assert len(calls) == 4
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}


def test_legacy_identity_and_equivalent_times_are_read_only(integration, tmp_path):
    path, calls, _ = integration
    fetch.main(cli_args(path))
    directory = tmp_path / "runs" / PRODUCT
    summary_path = directory / "fetch.summary.json"
    summary = json.loads(summary_path.read_text())
    for key in ("product_name", "scene_id"):
        summary[key] += ".SAFE"
    for key in ("start_time", "stop_time", "acquisition_time_utc"):
        summary[key] = summary[key].replace("Z", "+00:00")
    summary_path.write_text(json.dumps(summary))
    with rasterio.open(directory / "sigma0.tif", "r+") as image:
        image.update_tags(product_name=PRODUCT + ".SAFE", scene_id=PRODUCT + ".SAFE",
                          acquisition_time_utc="2026-11-25T15:51:29.422289+00:00")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}
    fetch.main(cli_args(path))
    assert len(calls) == 4
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}


def test_cached_rebuild_costs_nothing(integration, tmp_path, monkeypatch):
    path, calls, _ = integration
    fetch.main(cli_args(path))
    # Remove fixture outputs to exercise rebuilding from immutable raw responses.
    directory = tmp_path / "runs" / PRODUCT
    for name in fetch.OUTPUTS:
        (directory / name).unlink()
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", Mock(side_effect=AssertionError("unexpected auth")))
    fetch.main(cli_args(path))
    summary = json.loads((directory / "fetch.summary.json").read_text())
    assert summary["requests_made"] == 0
    assert summary["cache_hits"] == 4
    assert summary["processing_units_reported"] is None
    assert summary["processing_units_this_run"] == 0
    assert len(calls) == 4


def test_failed_run_keeps_completed_cache_only(integration, tmp_path, monkeypatch):
    path, calls, opener = integration
    normal_post = opener.open.side_effect
    waits = []
    monkeypatch.setattr(fetch.time, "sleep", waits.append)

    def failing_post(*args, **kwargs):
        if len(calls) == 2:
            raise HTTPError("url", 429, "retry later", {}, None)
        return normal_post(*args, **kwargs)

    opener.open.side_effect = failing_post
    with pytest.raises(SystemExit) as error:
        fetch.main(cli_args(path))
    assert error.value.code == 2
    assert waits == [30, 60, 120, 240, 240, 240]
    assert opener.open.call_count == 10  # Catalog, two cached successes, seven attempts.
    directory = tmp_path / "runs" / PRODUCT
    assert list(directory.iterdir()) == []
    assert len(list((tmp_path / "raw" / "sh").glob("*/response.tif"))) == 2
    opener.open.side_effect = normal_post
    fetch.main(cli_args(path))
    summary = json.loads((directory / "fetch.summary.json").read_text())
    assert summary["requests_made"] == summary["cache_hits"] == 2
    assert summary["processing_units_this_run"] == 0.25


@pytest.mark.parametrize("partial", [False, True])
def test_no_overwrite(integration, tmp_path, partial):
    path, calls, _ = integration
    fetch.main(cli_args(path))
    directory = tmp_path / "runs" / PRODUCT
    before = (directory / "sigma0.tif").read_bytes()
    if partial:
        (directory / "fetch.png").unlink()
    else:
        config = yaml.safe_load(path.read_text())
        config["hotspots"]["tiny"][2] += 0.0001
        path.write_text(yaml.safe_dump(config))
    with pytest.raises(SystemExit) as error:
        fetch.main(cli_args(path))
    assert error.value.code == 2
    assert (directory / "sigma0.tif").read_bytes() == before
    assert len(calls) == 4


def test_full_hotspot_budget_before_network(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    rows = json.loads((FIXTURES / "scenes.json").read_text())
    rows[0]["footprint"] = json.loads((FIXTURES.parent / "scene_id" / "coverage.json").read_text())["footprint"]
    (tmp_path / "scenes.json").write_text(json.dumps(rows))
    auth = Mock(side_effect=AssertionError("unexpected auth"))
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", auth)
    with pytest.raises(SystemExit) as error:
        fetch.main(["--scene", PRODUCT, "--hotspot", "bg_ro_coast"])
    assert error.value.code == 2
    assert "Estimated Process requests: 120" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()
    auth.assert_not_called()


def test_bbox_time_cli(integration):
    path, calls, _ = integration
    fetch.main(["--scene", PRODUCT, "--bbox", "10", "20", "10.0003", "20.0003",
                "--time", "2026-11-25T15:51:40Z", "--config", str(path)])
    assert len(calls) == 4


@pytest.mark.parametrize("args", [
    ["--bbox", "10", "20", "11", "21"],
    ["--hotspot", "bg_ro_coast", "--time", "2026-11-25T15:51:40Z"],
    ["--hotspot", "unknown"],
    ["--bbox", "11", "20", "10", "21", "--time", "2026-11-25T15:51:40Z"],
])
def test_invalid_cli_args(args, tmp_path, monkeypatch):
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    with pytest.raises(SystemExit) as error:
        fetch.main(["--scene", PRODUCT, *args])
    assert error.value.code == 2
    assert list(tmp_path.iterdir()) == []


def test_sdk_gets_only_cdse_env_credentials(monkeypatch, tmp_path, config):
    import sentinelhub

    monkeypatch.setenv("SH_CLIENT_ID", "fixture-id")
    monkeypatch.setenv("SH_CLIENT_SECRET", "fixture-secret")
    sdk_session = Mock()
    monkeypatch.setattr(sentinelhub, "SentinelHubSession", sdk_session)
    fetch.ProcessClient(config["sentinelhub"], tmp_path).authenticate()
    sdk_config = sdk_session.call_args.kwargs["config"]
    assert sdk_config.sh_base_url == fetch.BASE_URL
    assert sdk_config.sh_token_url == fetch.TOKEN_URL
    assert sdk_config.sh_client_id == "fixture-id"
    assert sdk_config.sh_client_secret == "fixture-secret"
    assert sdk_config.max_download_attempts == 1
    assert sdk_config.download_timeout_seconds == 120


def test_missing_credentials(monkeypatch, tmp_path, config):
    monkeypatch.delenv("SH_CLIENT_ID", raising=False)
    monkeypatch.delenv("SH_CLIENT_SECRET", raising=False)
    with pytest.raises(ValueError, match="required for uncached"):
        fetch.ProcessClient(config["sentinelhub"], tmp_path).authenticate()


def test_auth_failure_redacts_details(monkeypatch, tmp_path, config):
    import sentinelhub

    monkeypatch.setenv("SH_CLIENT_ID", "fixture-id")
    monkeypatch.setenv("SH_CLIENT_SECRET", "fixture-secret")
    monkeypatch.setattr(sentinelhub, "SentinelHubSession", Mock(side_effect=RuntimeError("fixture-secret")))
    with pytest.raises(ValueError, match="authentication failed") as error:
        fetch.ProcessClient(config["sentinelhub"], tmp_path).authenticate()
    assert "fixture-secret" not in str(error.value)


def test_token_refresh_redacts_details(scene, config, record):
    class ExpiredSession:
        @property
        def session_headers(self):
            raise RuntimeError("fixture-secret")

    with pytest.raises(ValueError, match="token refresh failed") as error:
        fetch.post_process(fixture_payload(scene, config, record), config["sentinelhub"], ExpiredSession())
    assert "fixture-secret" not in str(error.value)


def test_wrong_response_grid_not_cached(monkeypatch, tmp_path, scene, config, record):
    mock_http(monkeypatch, record)
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", lambda self: Mock(session_headers={}))
    payload = fixture_payload(scene, config, record)
    payload["input"]["bounds"]["bbox"] = [11, 20, 13, 22]
    client = fetch.ProcessClient(config["sentinelhub"], tmp_path / "raw")
    with pytest.raises(ValueError, match="does not match"):
        client.get(payload)
    assert not (tmp_path / "raw").exists()


@pytest.mark.parametrize("header", [None, "unavailable", "NaN"])
def test_missing_processing_units_honest(integration, tmp_path, monkeypatch, header):
    path, _, _ = integration
    original = fetch.post_process

    def post(*args):
        content, _ = original(*args)
        return content, {} if header is None else {"X-ProcessingUnits-Spent": header}

    monkeypatch.setattr(fetch, "post_process", post)
    fetch.main(cli_args(path))
    summary = json.loads((tmp_path / "runs" / PRODUCT / "fetch.summary.json").read_text())
    assert summary["processing_units_reported"] is None
    assert summary["processing_units_this_run"] is None
    assert summary["processing_units_complete"] is False
    assert summary["processing_units_requests_reported"] == 0


def test_small_bounded_quicklook(integration, tmp_path):
    path, _, _ = integration
    config = yaml.safe_load(path.read_text())
    config["sentinelhub"]["quicklook_max_pixels"] = 2
    path.write_text(yaml.safe_dump(config))
    fetch.main(cli_args(path))
    with Image.open(tmp_path / "runs" / PRODUCT / "fetch.png") as image:
        assert image.size == (2, 2)


def test_scene_window_includes_rounded_catalog_timestamp(scene, config, record):
    body = fixture_payload(scene, config, record)
    filters = body["input"]["data"][0]["dataFilter"]
    assert filters["timeRange"] == {
        "from": "2026-11-25T15:51:28.422289Z", "to": "2026-11-25T15:51:55.420527Z"}
    assert fetch.utc(filters["timeRange"]["from"]) < fetch.utc("2026-11-25T15:51:29Z")
    assert set(filters) == {"timeRange", "acquisitionMode", "polarization", "resolution"}
    assert scene["start_time"] == "2026-11-25T15:51:29.422289Z"


def test_catalog_contract_and_offline_replay(monkeypatch, tmp_path, config, record):
    catalog = json.loads((FIXTURES / "catalog.json").read_text())
    product = catalog["features"][0]["id"].rsplit("_", 2)[0] + "_BA35"
    scene = fetch.resolve_scene(tmp_path, product)
    scene["start_time"] = "2026-11-24T15:59:32.123456Z"
    opener = mock_http(monkeypatch, record)
    opener.open.return_value.read.return_value = json.dumps(catalog).encode()
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", lambda self: Mock(session_headers={}))
    settings = config["sentinelhub"]
    bbox = [10, 20, 10.0003, 20.0003]
    client = fetch.ProcessClient(settings, tmp_path / "raw")
    assert client.catalog(scene, bbox) == catalog["features"]
    request = opener.open.call_args.args[0]
    assert request.full_url == fetch.BASE_URL + "/api/v1/catalog/1.0.0/search"
    body = json.loads(request.data)
    assert body == {
        "collections": ["sentinel-1-grd"], "bbox": bbox,
        "datetime": "2026-11-24T15:59:31.123456Z/2026-11-24T15:59:58Z",
        "filter": "sar:instrument_mode='IW' AND s1:polarization='DV' AND s1:resolution='HIGH'",
        "filter-lang": "cql2-text", "limit": 100}
    assert client.catalog_requests == 1 and client.requests == 0
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", Mock(side_effect=AssertionError("unexpected auth")))
    cached = fetch.ProcessClient(settings, tmp_path / "raw")
    assert cached.catalog(scene, bbox) == catalog["features"]
    assert cached.catalog_requests == 0 and cached.catalog_cache_hits == 1
    assert opener.open.call_count == 1


def test_empty_catalog_refused_before_process(integration, tmp_path, capsys):
    path, calls, opener = integration
    opener.catalog_response["features"] = []
    with pytest.raises(SystemExit) as error:
        fetch.main(cli_args(path))
    assert error.value.code == 2
    assert "Catalog has no matching" in capsys.readouterr().err
    assert calls == [] and len(opener.catalog_calls) == 1
    assert not (tmp_path / "runs").exists()


def test_catalog_converted_id_logged(integration, tmp_path):
    path, calls, opener = integration
    fetch.main(cli_args(path))
    summary = json.loads((tmp_path / "runs" / PRODUCT / "fetch.summary.json").read_text())
    assert summary["sentinelhub_catalog_item_ids"] == [PRODUCT.rsplit("_", 1)[0] + "_BEEF_CO"]
    assert summary["catalog_requests_made"] == 1 and summary["catalog_cache_hits"] == 0
    assert len(opener.catalog_calls) == 1 and len(calls) == 4
    process_window = calls[0]["input"]["data"][0]["dataFilter"]["timeRange"]
    assert opener.catalog_calls[0]["datetime"] == process_window["from"] + "/" + process_window["to"]


def mock_tile_pixels(monkeypatch, values):
    original = fetch.post_process

    def post(*args):
        content, headers = original(*args)
        with fetch.MemoryFile(content) as memory, memory.open() as source:
            profile = source.profile
        # Works with both the old two-band response and the explicit mask contract.
        pixels = np.array([values[key] for key in ("vv", "vh", "mask")], dtype="float32")
        with fetch.MemoryFile() as memory:
            with memory.open(**profile) as target:
                target.write(pixels[:profile["count"]])
            return memory.read(), headers

    monkeypatch.setattr(fetch, "post_process", post)


def test_evalscript_returns_datamask(scene, config, record):
    script = fixture_payload(scene, config, record)["evalscript"]
    assert 'output: {bands: 3' in script
    assert '[s.VV, s.VH, s.dataMask]' in script
    assert '[-9999, -9999, 0]' in script


@pytest.mark.parametrize("case", list(json.loads((FIXTURES / "empty_tiles.json").read_text())))
def test_empty_covered_tile_refused(integration, tmp_path, monkeypatch, capsys, case):
    path, calls, opener = integration
    opener.catalog_response["features"][0]["geometry"] = fetch.box(9, 19, 11, 21).__geo_interface__
    mock_tile_pixels(monkeypatch, json.loads((FIXTURES / "empty_tiles.json").read_text())[case])
    with pytest.raises(SystemExit) as error:
        fetch.main(cli_args(path))
    assert error.value.code == 2
    assert "covered tile has no positive" in capsys.readouterr().err
    assert len(calls) == 1
    assert list((tmp_path / "runs" / PRODUCT).iterdir()) == []
    assert len(list((tmp_path / "raw" / "sh").glob("*/response.tif"))) == 1


def test_empty_partial_coverage_mosaic_refused(integration, tmp_path, monkeypatch, capsys):
    path, calls, opener = integration
    opener.catalog_response["features"][0]["geometry"] = fetch.box(
        10.00001, 20.00025, 10.00005, 20.00029).__geo_interface__
    mock_tile_pixels(monkeypatch, json.loads((FIXTURES / "empty_tiles.json").read_text())["nodata"])
    with pytest.raises(SystemExit) as error:
        fetch.main(cli_args(path))
    assert error.value.code == 2
    assert "mosaic has no positive" in capsys.readouterr().err
    assert len(calls) == 4
    assert list((tmp_path / "runs" / PRODUCT).iterdir()) == []


def test_datamask_applied_to_finite_sigma0(integration, tmp_path, monkeypatch):
    path, _, _ = integration
    mock_tile_pixels(monkeypatch, {
        "vv": [[.01,.1],[0,-9999]], "vh": [[.001,.01],[0,-9999]], "mask": [[0,1],[1,0]]})
    fetch.main(cli_args(path))
    directory = tmp_path / "runs" / PRODUCT
    with rasterio.open(directory / "sigma0.tif") as image:
        assert np.isnan(image.read(1)[0,0])
        assert image.read(1)[1,0] == 0  # Masked-in zero values are preserved.
        assert image.count == 2
    summary = json.loads((directory / "fetch.summary.json").read_text())
    assert summary["valid_pixel_counts"] == {"VV": 8, "VH": 8}
    assert summary["positive_pixel_counts"] == {"VV": 4, "VH": 4}


@pytest.mark.parametrize("value", [0, float("nan")])
def test_existing_empty_raster_refused(integration, tmp_path, monkeypatch, capsys, value):
    path, calls, _ = integration
    fetch.main(cli_args(path))
    directory = tmp_path / "runs" / PRODUCT
    with rasterio.open(directory / "sigma0.tif", "r+") as image:
        image.write(np.full((2,4,4), value, dtype="float32"))
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}
    monkeypatch.setattr(fetch.ProcessClient, "authenticate", Mock(side_effect=AssertionError("unexpected auth")))
    with pytest.raises(SystemExit) as error:
        fetch.main(cli_args(path))
    assert error.value.code == 2
    assert "existing sigma0.tif has no positive" in capsys.readouterr().err
    assert len(calls) == 4
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}
