from datetime import date
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from maris import gfw


FIXTURES = Path(__file__).parent / "fixtures" / "gfw"
START, END = date(2022, 1, 1), date(2022, 1, 6)
BOX = [-73, -53, -72, -52]


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


@pytest.fixture
def settings():
    return gfw.load_config(gfw.ROOT / "config.yaml")


@pytest.fixture(autouse=True)
def dummy_token(monkeypatch):
    monkeypatch.setenv("GFW_TOKEN", "fixture-only-not-a-real-token")


def client_for(settings, tmp_path, pages):
    now, calls, sleeps = [0.0], [], []
    responses = iter(pages)

    def fetch(request, timeout):
        calls.append((request, timeout, now[0]))
        page = next(responses)
        return page if isinstance(page, bytes) else json.dumps(page).encode()

    def sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    client = gfw.Client(settings, tmp_path / "raw" / "gfw", fetch, lambda: now[0], sleep)
    return client, calls, sleeps


def test_sar_recorded_unmatched_polygons_and_requests(settings, tmp_path):
    client, calls, sleeps = client_for(settings, tmp_path, [fixture("empty"), fixture("sar_unmatched")])
    features = gfw.sar_features(client, BOX, START, END)
    common = {
        "kind": "GFW density, not per-ship", "datasets": ["public-global-sar-presence:latest"],
        "detections": 1, "ais_matched": 0, "ais_unmatched": 1,
        "cell_resolution_degrees": 0.01, "spatial_resolution": "HIGH",
        "aggregation_period": "HOURLY", "period_start": "2022-01-05T23:00:00Z",
        "period_end": "2022-01-06T00:00:00Z",
    }
    assert features == [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[
            [-72.195, -52.665], [-72.185, -52.665], [-72.185, -52.655],
            [-72.195, -52.655], [-72.195, -52.665]]]},
         "properties": {**common, "lon": -72.19, "lat": -52.66}},
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[
            [-72.035, -52.575], [-72.025, -52.575], [-72.025, -52.565],
            [-72.035, -52.565], [-72.035, -52.575]]]},
         "properties": {**common, "lon": -72.03, "lat": -52.57}},
    ]
    assert client.requests == 2
    assert sleeps == [1]
    assert [call[2] for call in calls] == [0, 1]
    for index, (request, timeout, _) in enumerate(calls):
        assert request.get_header("User-agent") == "maris-hackathon/0.1"
        assert request.get_header("Authorization") == "Bearer fixture-only-not-a-real-token"
        assert request.method == "POST"
        assert timeout == 30
        assert urlsplit(request.full_url).path == "/v3/4wings/report"
        assert parse_qs(urlsplit(request.full_url).query) == {
            "datasets[0]": ["public-global-sar-presence:latest"], "format": ["JSON"],
            "spatial-resolution": ["HIGH"], "temporal-resolution": ["HOURLY"],
            "spatial-aggregation": ["false"], "date-range": ["2022-01-01,2022-01-06"],
            "filters[0]": ["matched='true'" if index == 0 else "matched='false'"],
        }
        assert json.loads(request.data) == {"geojson": {"type": "Polygon", "coordinates": [[
            [-73, -53], [-72, -53], [-72, -52], [-73, -52], [-73, -53]]]}}
    assert len(client.inputs) == 2
    assert json.loads(Path(client.inputs[1]).read_text()) == fixture("sar_unmatched")
    assert all("fixture-only-not-a-real-token" not in path.read_text()
               for path in (tmp_path / "raw").rglob("*.json"))


def test_recorded_matched_is_still_a_grid(settings, tmp_path):
    client, _, _ = client_for(settings, tmp_path, [fixture("sar_matched"), fixture("empty")])
    result = gfw.sar_features(client, [106, -7, 108, -5], date(2017, 1, 1), date(2017, 1, 2))
    assert len(result) == 1
    assert result[0]["geometry"] == {"type": "Polygon", "coordinates": [[
        [106.885, -6.095], [106.895, -6.095], [106.895, -6.085],
        [106.885, -6.085], [106.885, -6.095]]]}
    properties = result[0]["properties"]
    assert (properties["ais_matched"], properties["ais_unmatched"], properties["detections"]) == (1, 0, 1)
    assert properties["period_start"] == "2017-01-01T22:00:00Z"
    assert "vesselId" not in properties
    assert "entryTimestamp" not in properties


def test_synthetic_match_merge_keeps_hours_separate(settings, tmp_path):
    # Hand counts: first cell/hour has 2 matched + 3 unmatched = 5;
    # the same spatial cell in the next hour has 1 unmatched, a separate feature.
    matched, unmatched = fixture("sar_unmatched"), fixture("sar_unmatched")
    matched["entries"][0]["public-global-sar-presence:latest"] = [
        {"date": "2022-01-05 22:00", "detections": 2, "lon": -72.19, "lat": -52.66}]
    unmatched["entries"][0]["public-global-sar-presence:latest"] = [
        {"date": "2022-01-05 22:00", "detections": 3, "lon": -72.19, "lat": -52.66},
        {"date": "2022-01-05 23:00", "detections": 1, "lon": -72.19, "lat": -52.66}]
    client, _, _ = client_for(settings, tmp_path, [matched, unmatched])
    rows = [f["properties"] for f in gfw.sar_features(client, BOX, START, END)]
    assert [(r["period_start"], r["detections"], r["ais_matched"], r["ais_unmatched"]) for r in rows] == [
        ("2022-01-05T22:00:00Z", 5, 2, 3), ("2022-01-05T23:00:00Z", 1, 0, 1)]


def test_sar_cli_and_summary(settings, tmp_path, monkeypatch, capsys):
    client, _, _ = client_for(settings, tmp_path, [fixture("empty"), fixture("sar_unmatched")])
    monkeypatch.setattr(gfw, "Client", lambda *args: client)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    gfw.main(["sar", "--bbox", "-73", "-53", "-72", "-52", "--start", str(START), "--end", str(END)])
    path = tmp_path / "gfw" / "sar_grid_2022-01-01_2022-01-06.geojson"
    summary = json.loads(path.with_suffix(".summary.json").read_text())
    assert len(json.loads(path.read_text())["features"]) == 2
    assert summary["features"] == 2
    assert summary["requests"] == 2
    assert summary["detections"] == 2
    assert summary["ais_matched"] == 0
    assert summary["ais_unmatched"] == 2
    assert summary["newest_date_available"] == "2022-01-05T23:00:00Z"
    assert "not global" in summary["newest_date_scope"]
    assert summary["suitable_for_precision_recall"] is False
    assert summary["inputs"]["raw_responses"] == client.inputs
    assert "2 features, 2 requests" in capsys.readouterr().out


def test_empty_sar_is_honest(settings, tmp_path):
    client, _, _ = client_for(settings, tmp_path, [fixture("empty"), fixture("empty")])
    summary = gfw.collect("sar", settings, BOX, START, END, tmp_path, "config.yaml", client)
    assert summary["features"] == 0
    assert summary["newest_date_available"] is None
    assert summary["detections"] == 0


@pytest.mark.parametrize("key,value", [
    ("max_requests", 61), ("max_requests", 0), ("request_interval_seconds", 0.9),
    ("timeout_seconds", float("inf")), ("page_size", 0),
    ("base_url", "https://other.invalid"), ("sar_dataset", "public-global-presence:latest"),
    ("spatial_resolution", "UNKNOWN"), ("temporal_resolution", "DAILY"),
])
def test_invalid_settings(settings, tmp_path, key, value):
    settings[key] = value
    path = tmp_path / "settings.yaml"
    path.write_text(gfw.yaml.safe_dump({"gfw": settings}))
    with pytest.raises(ValueError):
        gfw.load_config(path)


@pytest.mark.parametrize("key,value", [("detections", -1), ("detections", 1.5),
                                       ("lon", float("nan")), ("lat", 100),
                                       ("date", "2022-01-05 23:15")])
def test_invalid_sar_data_never_published(settings, tmp_path, key, value):
    page = fixture("sar_unmatched")
    page["entries"][0]["public-global-sar-presence:latest"][0][key] = value
    client, _, _ = client_for(settings, tmp_path, [page])
    with pytest.raises(ValueError):
        gfw.collect("sar", settings, BOX, START, END, tmp_path, "config.yaml", client)
    assert not (tmp_path / "gfw").exists()


def test_budget_never_publishes_partial_sar(settings, tmp_path):
    settings["max_requests"] = 1
    client, calls, _ = client_for(settings, tmp_path, [fixture("sar_unmatched")])
    with pytest.raises(ValueError, match="budget exhausted"):
        gfw.collect("sar", settings, BOX, START, END, tmp_path, "config.yaml", client)
    assert len(calls) == 1
    assert not (tmp_path / "gfw").exists()


def test_missing_token_and_malformed_response(settings, tmp_path, monkeypatch):
    client, calls, _ = client_for(settings, tmp_path, [b"not json"])
    monkeypatch.delenv("GFW_TOKEN")
    with pytest.raises(ValueError, match="GFW_TOKEN"):
        client.call("/4wings/report", {}, {})
    assert calls == []
    monkeypatch.setenv("GFW_TOKEN", "fixture-only-not-a-real-token")
    with pytest.raises(ValueError, match="not JSON"):
        client.call("/4wings/report", {}, {})
    assert Path(client.inputs[0]).read_bytes() == b"not json"


@pytest.mark.parametrize("error", [HTTPError("https://example.invalid", 403, "secret", {}, None),
                                  URLError("secret")])
def test_http_errors_do_not_echo_response_details(monkeypatch, error):
    class Opener:
        def open(self, *args, **kwargs):
            raise error
    monkeypatch.setattr(gfw, "build_opener", lambda *args: Opener())
    with pytest.raises(ValueError, match="GFW") as caught:
        gfw.fetch_bytes(gfw.Request(gfw.BASE_URL), 30)
    assert "secret" not in str(caught.value)


def test_redirect_is_refused():
    with pytest.raises(ValueError, match="redirect refused"):
        gfw.NoRedirect().redirect_request(None, None, 302, "found", {}, "https://elsewhere.invalid")


GAP_START, GAP_END = date(2020, 1, 1), date(2026, 11, 28)
GAP_BOX = [27.4, 40.9, 41.8, 46.7]


def test_recorded_gaps_pagination_and_hand_expected_features(settings, tmp_path):
    settings["page_size"] = 6
    client, calls, sleeps = client_for(settings, tmp_path, [fixture("gaps_page1"), fixture("gaps_page2")])
    result = gfw.gap_features(client, GAP_BOX, GAP_START, GAP_END)
    # Every value below is transcribed from the two recorded API responses.
    expected = [
        ("8cc0e542b5c0ff811e7f935fc6c8fd00", "05b8e42e0-0358-740a-c6f4-6bb9a390f53f", "802180170", "802180170",
         "2020-02-08T19:09:51Z", "2020-02-09T11:08:28Z", 36.3496, 40.9443),
        ("909c7bf8ddde1de578ef6827a378425f", "11c0c85f3-3055-6cfc-00e7-93d4ac740a7e", "538009438", "538009438",
         "2022-07-20T01:06:41Z", "2022-07-21T07:10:27Z", 27.4167, 41.2446),
        ("aab81153a2ef89c55e3c3aad9572104c", "ba22fb904-4156-824f-6014-52584ab2bd74", "918000066", "918000066",
         "2023-10-31T15:33:11Z", "2023-12-13T16:37:57Z", 31.0862, 44.7273),
        ("6966eef79747d9651c5e0ccd55fc8e95", "15e7b6fcb-b10d-3925-20f4-0394d2920657", None, "9330232",
         "2024-09-03T22:49:02Z", "2024-10-23T22:47:28Z", 27.9164, 44.9136),
        ("5b8b9fd81603ea06e6995577080f5ba0", "305d8c40a-afab-f3e0-a65f-6a1f7b959c42", None, "825",
         "2024-11-12T16:02:53Z", "2025-03-28T13:46:58Z", 31.9792, 41.8899),
        ("cca3b00f132b1dfb8530009e88d66de0", "0d4b6ecb9-937a-59ba-638a-672e95f03600", None, "831",
         "2025-01-30T07:05:53Z", "2025-04-04T15:41:46Z", 30.4322, 41.7229),
        ("0f9eee784ecdc50dc3fe29396eeed0f3", "a2abc36ba-a171-caa6-3951-de0fc3c031a0", None, "55105",
         "2025-04-23T00:03:38Z", "2025-04-24T10:11:44Z", 33.9841, 41.3928),
    ]
    assert result == [
        {"type": "Feature", "id": event_id,
         "geometry": {"type": "Point", "coordinates": [lon, lat]},
         "properties": {"kind": "GFW AIS gap event", "dataset": "public-global-gaps-events:v5.0",
                        "event_id": event_id, "vessel_id": vessel_id, "mmsi": mmsi, "ssvid": ssvid,
                        "start": start, "end": end, "lon": lon, "lat": lat,
                        "position_kind": "GFW representative event position, not an AIS track"}}
        for event_id, vessel_id, mmsi, ssvid, start, end, lon, lat in expected
    ]
    assert sleeps == [1]
    assert client.requests == 2
    assert [parse_qs(urlsplit(call[0].full_url).query) for call in calls] == [
        {"offset": ["0"], "limit": ["6"]}, {"offset": ["1"], "limit": ["6"]}]
    for request, timeout, _ in calls:
        assert request.get_header("User-agent") == "maris-hackathon/0.1"
        assert request.get_header("Authorization") == "Bearer fixture-only-not-a-real-token"
        assert timeout == 30
        assert urlsplit(request.full_url).path == "/v3/events"
        assert json.loads(request.data) == {
            "datasets": ["public-global-gaps-events:latest"], "startDate": "2020-01-01",
            "endDate": "2026-11-28", "timeFilterMode": "OVERLAP",
            "geometry": {"type": "Polygon", "coordinates": [[
                [27.4, 40.9], [41.8, 40.9], [41.8, 46.7], [27.4, 46.7], [27.4, 40.9]]]},
        }


def test_gaps_cli_summary(settings, tmp_path, monkeypatch):
    client, _, _ = client_for(settings, tmp_path, [fixture("gaps_page1"), fixture("gaps_page2")])
    monkeypatch.setattr(gfw, "Client", lambda *args: client)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    gfw.main(["gaps", "--bbox", "27.4", "40.9", "41.8", "46.7",
              "--start", "2020-01-01", "--end", "2026-11-28"])
    path = tmp_path / "gfw" / "gaps_2020-01-01_2026-11-28.geojson"
    assert len(json.loads(path.read_text())["features"]) == 7
    summary = json.loads(path.with_suffix(".summary.json").read_text())
    assert summary["features"] == 7
    assert summary["requests"] == 2
    assert summary["newest_date_available"] == "2025-04-23T00:03:38Z"
    assert "event start" in summary["newest_date_scope"]
    assert "not global" in summary["newest_date_scope"]
    assert summary["kind"] == "GFW AIS gap event"
    assert "detections" not in summary


@pytest.mark.parametrize("next_offset,total,reason", [
    (0, 7, "did not advance"), (-1, 7, "did not advance"),
    ("1", 7, "did not advance"), (2, 7, "skipped entries"),
    (None, 7, "ended early"), (1, -1, "invalid GFW pagination total"),
])
def test_gaps_pagination_failures_never_publish(settings, tmp_path, next_offset, total, reason):
    page = fixture("gaps_page1")
    page.update(nextOffset=next_offset, total=total)
    client, calls, _ = client_for(settings, tmp_path, [page])
    with pytest.raises(ValueError, match=reason):
        gfw.collect("gaps", settings, GAP_BOX, GAP_START, GAP_END, tmp_path, "config.yaml", client)
    assert len(calls) == 1
    assert not (tmp_path / "gfw").exists()


def test_gaps_budget_exhaustion_has_no_partial_output(settings, tmp_path):
    settings["max_requests"] = 1
    client, calls, _ = client_for(settings, tmp_path, [fixture("gaps_page1")])
    with pytest.raises(ValueError, match="budget exhausted"):
        gfw.collect("gaps", settings, GAP_BOX, GAP_START, GAP_END, tmp_path, "config.yaml", client)
    assert len(calls) == 1
    assert not (tmp_path / "gfw").exists()


def single_gap_page():
    page = fixture("gaps_page1")
    page.update(total=1, nextOffset=None)
    return page


def test_gap_overlap_and_open_end(settings, tmp_path):
    page = single_gap_page()
    page["entries"][0].update(start="2019-12-31T23:00:00Z", end=None)
    client, _, _ = client_for(settings, tmp_path, [page])
    rows = gfw.gap_features(client, GAP_BOX, GAP_START, GAP_END)
    assert rows[0]["properties"]["start"] == "2019-12-31T23:00:00Z"
    assert rows[0]["properties"]["end"] is None


@pytest.mark.parametrize("key,value,reason", [
    ("position", {"lon": 30, "lat": 91}, "coordinates"),
    ("type", "fishing", "event type"), ("id", "", "requires an id"),
    ("vessel", {"ssvid": "825"}, "vessel id or MMSI"),
    ("start", "2020-02-08T19:09:51", "timezone"),
    ("end", "2019-01-01T00:00:00Z", "ends before"),
    ("start", "2026-11-29T00:00:00Z", "ends before"),
])
def test_bad_gap_event_no_outputs(settings, tmp_path, key, value, reason):
    page = single_gap_page()
    page["entries"][0][key] = value
    client, _, _ = client_for(settings, tmp_path, [page])
    with pytest.raises(ValueError, match=reason):
        gfw.collect("gaps", settings, GAP_BOX, GAP_START, GAP_END, tmp_path, "config.yaml", client)
    assert not (tmp_path / "gfw").exists()


def test_gap_mmsi_only_identity(settings, tmp_path):
    page = single_gap_page()
    page["entries"][0]["vessel"] = {"ssvid": "802180170"}
    client, _, _ = client_for(settings, tmp_path, [page])
    row = gfw.gap_features(client, GAP_BOX, GAP_START, GAP_END)[0]["properties"]
    assert row["vessel_id"] is None
    assert row["mmsi"] == "802180170"


def test_repeated_gap_id_deduplicated_and_conflict_refused(settings, tmp_path):
    page1, page2 = fixture("gaps_page1"), fixture("gaps_page1")
    page1.update(total=2, nextOffset=1)
    page2.update(total=2, offset=1, nextOffset=2)
    client, _, _ = client_for(settings, tmp_path, [page1, page2])
    assert len(gfw.gap_features(client, GAP_BOX, GAP_START, GAP_END)) == 1
    page2["entries"][0]["position"]["lon"] = 35
    client, _, _ = client_for(settings, tmp_path, [page1, page2])
    with pytest.raises(ValueError, match="conflicting"):
        gfw.gap_features(client, GAP_BOX, GAP_START, GAP_END)


@pytest.mark.parametrize("kind", ["sar", "gaps"])
@pytest.mark.parametrize("which", ["geojson", "summary", "symlink"])
def test_existing_output_checked_before_any_request(settings, tmp_path, kind, which):
    directory = tmp_path / "gfw"
    directory.mkdir()
    names = gfw.output_names(kind, START, END)
    target = directory / names[1 if which == "summary" else 0]
    if which == "symlink":
        target.symlink_to(tmp_path / "missing-target")
    else:
        target.write_text("preserve existing data")
    client, calls, _ = client_for(settings, tmp_path, [])
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        gfw.collect(kind, settings, BOX, START, END, tmp_path, "config.yaml", client)
    assert calls == []
    assert target.is_symlink() if which == "symlink" else target.read_text() == "preserve existing data"


def test_publish_race_preserves_other_writer_and_rolls_back_own_output(tmp_path, monkeypatch):
    names = ("test.geojson", "test.summary.json")
    original_link = gfw.os.link

    def link(source, target):
        if target.name == names[1]:
            target.write_text("other writer's summary")
        return original_link(source, target)

    monkeypatch.setattr(gfw.os, "link", link)
    with pytest.raises(FileExistsError):
        gfw.write_outputs(tmp_path, names, {"features": []}, {"features": 0})
    assert not (tmp_path / names[0]).exists()
    assert (tmp_path / names[1]).read_text() == "other writer's summary"


@pytest.mark.parametrize("bbox,start,end", [
    ([30, 40, 29, 42], START, END), ([27, float("nan"), 29, 42], START, END),
    (BOX, END, START), (BOX, START, START),
])
def test_invalid_query_no_request(settings, tmp_path, bbox, start, end):
    client, calls, _ = client_for(settings, tmp_path, [])
    with pytest.raises(ValueError):
        gfw.collect("gaps", settings, bbox, start, end, tmp_path, "config.yaml", client)
    assert calls == []


def test_hard_sixty_request_cap(settings, tmp_path):
    client, calls, sleeps = client_for(settings, tmp_path, [fixture("empty")] * 60)
    for _ in range(60):
        client.call("/events", {}, {})
    with pytest.raises(ValueError, match="budget exhausted"):
        client.call("/events", {}, {})
    assert len(calls) == 60
    assert sleeps == [1] * 59


def test_empty_gaps_and_error_envelope(settings, tmp_path):
    client, _, _ = client_for(settings, tmp_path, [fixture("empty")])
    summary = gfw.collect("gaps", settings, GAP_BOX, GAP_START, GAP_END, tmp_path, "config.yaml", client)
    assert summary["features"] == 0
    assert summary["newest_date_available"] is None
    client, _, _ = client_for(settings, tmp_path, [{"error": "Forbidden", "statusCode": 403}])
    with pytest.raises(ValueError, match="lacks entries"):
        client.call("/events", {}, {})


def test_bad_token_header_does_not_echo_credential(settings, tmp_path, monkeypatch):
    client, calls, _ = client_for(settings, tmp_path, [])
    monkeypatch.setenv("GFW_TOKEN", "secret\ninvalid")
    with pytest.raises(ValueError, match="printable") as caught:
        client.call("/events", {}, {})
    assert "secret" not in str(caught.value)
    assert calls == []


def test_low_resolution_cell_is_one_tenth_degree(settings, tmp_path):
    settings["spatial_resolution"] = "LOW"
    client, _, _ = client_for(settings, tmp_path, [fixture("empty"), fixture("sar_unmatched")])
    result = gfw.sar_features(client, BOX, START, END)
    assert result[0]["geometry"] == {"type": "Polygon", "coordinates": [[
        [-72.24, -52.71], [-72.14, -52.71], [-72.14, -52.61],
        [-72.24, -52.61], [-72.24, -52.71]]]}
    assert result[0]["properties"]["cell_resolution_degrees"] == 0.1


@pytest.mark.parametrize("start,end", [
    ("2019-12-31T20:00:00Z", "2020-01-01T00:00:00Z"),
    ("2026-11-28T00:00:00Z", None),
])
def test_gap_touching_exclusive_boundary_is_outside(settings, tmp_path, start, end):
    page = single_gap_page()
    page["entries"][0].update(start=start, end=end)
    client, _, _ = client_for(settings, tmp_path, [page])
    with pytest.raises(ValueError, match="does not overlap"):
        gfw.gap_features(client, GAP_BOX, GAP_START, GAP_END)
