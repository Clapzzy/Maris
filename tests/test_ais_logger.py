import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

import pytest

from maris import ais_logger as ais


FIXTURES = Path(__file__).parent / "fixtures" / "ais"


@pytest.fixture
def messages():
    return json.loads((FIXTURES / "messages.json").read_text())


@pytest.fixture
def config():
    return ais.load_config(ais.ROOT / "config.yaml")


def ingest(archive, message):
    return archive.ingest(json.dumps(message))


def test_subscription(config):
    assert ais.subscription(config, "fixture-key") == {
        "APIKey": "fixture-key",
        "BoundingBoxes": [[[40.9, 27.4], [46.7, 41.8]]],
        "FilterMessageTypes": ["PositionReport", "StandardClassBPositionReport", "ShipStaticData"],
    }


def test_rows_wal_dedup_and_latest_static(tmp_path, messages):
    archive = ais.Archive(tmp_path / "ais.sqlite")
    try:
        assert archive.db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        for message in messages + messages + [messages[2]]:
            ingest(archive, message)
        assert archive.db.execute("SELECT * FROM positions ORDER BY mmsi").fetchall() == [
            (271000001, "2026-11-27T20:00:00.123456+00:00", 42.15, 28.2, 1.5, 90.2, 91.0, "PositionReport"),
            (272000002, "2026-11-27T20:01:00.000000+00:00", 43.0, 29.0, 5.2, 180.0, None, "StandardClassBPositionReport"),
        ]
        assert archive.db.execute("SELECT * FROM static_data").fetchall() == [
            (271000001, "2026-11-27T20:02:00.000000+00:00", "MARIS FIXTURE", 80, 100.0, 13.0)
        ]
    finally:
        archive.close()
    with sqlite3.connect(tmp_path / "ais.sqlite") as reader:
        assert reader.execute("SELECT count(*) FROM positions").fetchone() == (2,)


@pytest.mark.parametrize("raw", ["{", "[]", "null", "0", '"text"',
                                  '{"MessageType": "PositionReport"}', b"\xff"])
def test_malformed_survives(tmp_path, messages, raw):
    archive = ais.Archive(tmp_path / "ais.sqlite")
    try:
        assert archive.ingest(raw) is False
        assert ingest(archive, messages[0]) is True
        assert archive.malformed == 1
    finally:
        archive.close()


def test_invalid_values_and_unavailable_fields(tmp_path, messages):
    archive = ais.Archive(tmp_path / "ais.sqlite")
    try:
        for field, value in [("Latitude", 91), ("Longitude", 181),
                             ("Latitude", float("nan")), ("Valid", False),
                             ("UserID", 999999999)]:
            message = deepcopy(messages[0])
            message["Message"]["PositionReport"][field] = value
            assert ingest(archive, message) is False
        message = deepcopy(messages[0])
        message["MetaData"]["time_utc"] = "2026-11-27T20:00:00"
        assert ingest(archive, message) is False
        message = deepcopy(messages[0])
        message["Message"]["PositionReport"].update(Sog=102.3, Cog=360, TrueHeading=511)
        assert ingest(archive, message)
        assert archive.db.execute("SELECT sog, cog, heading FROM positions").fetchone() == (None, None, None)
        assert archive.ingest('{"MessageType": "SubscriptionConfirmation"}') is False
    finally:
        archive.close()


def test_timestamp_offset():
    assert ais.timestamp("2026-11-27T22:00:00+02:00") == "2026-11-27T20:00:00.000000+00:00"


def test_hourly_status(tmp_path, messages, config):
    archive = ais.Archive(tmp_path / "ais.sqlite")
    try:
        for message in messages:
            ingest(archive, message)
        line = archive.status(config["ais_logger"], datetime(2026, 11, 27, 21, 1, tzinfo=timezone.utc))
        assert "messages=4" in line
        assert "distinct_mmsis_last_1h=2" in line  # one static-only vessel in window
        assert "last_message_age=0s" in line
    finally:
        archive.close()


class FakeSocket:
    def __init__(self, frames=()):
        self.frames = iter(frames)
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def send(self, value):
        self.sent.append(json.loads(value))

    async def recv(self):
        item = next(self.frames, None)
        if isinstance(item, Exception):
            raise item
        if item is not None:
            return item
        await asyncio.Future()  # silent connection, cancelled by timeout/shutdown


def test_default_open_timeout(config):
    assert config["ais_logger"]["open_timeout_seconds"] == 60


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_invalid_open_timeout(tmp_path, config, timeout):
    config["ais_logger"]["open_timeout_seconds"] = timeout
    path = tmp_path / "config.yaml"
    path.write_text(ais.yaml.safe_dump(config))
    with pytest.raises(ValueError, match="ais_logger.open_timeout_seconds"):
        ais.load_config(path)


@pytest.mark.parametrize("timeout", [60, 30])
def test_slow_handshake_subscribes_immediately(tmp_path, messages, config, timeout):
    async def exercise():
        config["ais_logger"]["open_timeout_seconds"] = timeout
        received = asyncio.Event()
        deadline = asyncio.Event()
        attempts = []

        class SlowSocket(FakeSocket):
            async def __aenter__(self):
                # Model the reported 25-second handshake without a wall-clock wait.
                await asyncio.sleep(0)
                if attempts[-1]["open_timeout"] <= 25:
                    raise TimeoutError("timed out during opening handshake")
                # Any event-loop yield before send would miss this stricter deadline.
                asyncio.get_running_loop().call_soon(deadline.set)
                return self

            async def send(self, value):
                assert not deadline.is_set(), "subscription must be sent immediately"
                await super().send(value)

            async def recv(self):
                assert self.sent == [ais.subscription(config, "fixture-key")]
                received.set()
                return await super().recv()

        socket = SlowSocket([json.dumps(messages[0])])

        def connector(endpoint, *, open_timeout=10, **kwargs):
            attempts.append({"open_timeout": open_timeout})
            return socket

        archive = ais.Archive(tmp_path / "ais.sqlite")
        task = asyncio.create_task(ais.receive(archive, config, "fixture-key", connector))
        try:
            await asyncio.wait_for(received.wait(), 1)
            assert attempts == [{"open_timeout": timeout}]
            # recv's result reaches ingest on the next event-loop turn.
            await asyncio.sleep(0)
            assert archive.db.execute("SELECT mmsi, lat, lon FROM positions").fetchall() == [
                (271000001, 42.15, 28.2)
            ]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            archive.close()

    asyncio.run(exercise())


def test_disconnect_silence_and_resubscription(tmp_path, messages, config, capsys):
    async def exercise():
        config["ais_logger"].update(silence_seconds=0.01, reconnect_initial_seconds=0.001)
        sockets = [FakeSocket([b"{", json.dumps(messages[0]).encode(), OSError("secret")]),
                   FakeSocket(), FakeSocket()]
        calls = []
        third_connection = asyncio.Event()

        def connector(endpoint, **kwargs):
            calls.append((endpoint, kwargs))
            if len(calls) == 3:
                third_connection.set()
            return sockets[len(calls) - 1]

        archive = ais.Archive(tmp_path / "ais.sqlite")
        task = asyncio.create_task(ais.receive(archive, config, "fixture-key", connector))
        try:
            await asyncio.wait_for(third_connection.wait(), 1)
            assert archive.messages == 2
            assert archive.malformed == 1
            assert archive.db.execute("SELECT count(*) FROM positions").fetchone() == (1,)
            assert len(calls) == 3
            for socket in sockets:
                assert socket.sent == [ais.subscription(config, "fixture-key")]
            assert calls[0] == ("wss://stream.aisstream.io/v0/stream",
                                {"compression": "deflate", "proxy": None, "open_timeout": 60})
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            archive.close()
    asyncio.run(exercise())
    output = capsys.readouterr().out
    assert "reason=TimeoutError" in output
    assert "reason=OSError" in output
    assert "secret" not in output and "fixture-key" not in output


def test_backoff_caps_at_sixty(tmp_path, config, monkeypatch):
    delays = []

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 8:
            raise asyncio.CancelledError

    def connector(*args, **kwargs):
        raise OSError("do not log credentials")

    archive = ais.Archive(tmp_path / "ais.sqlite")
    monkeypatch.setattr(ais.asyncio, "sleep", sleep)
    try:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(ais.receive(archive, config, "fixture-key", connector))
        assert delays == [1, 2, 4, 8, 16, 32, 60, 60]
    finally:
        archive.close()


def test_commits_and_status_while_silent_and_flush_on_shutdown(tmp_path, messages, config, capsys):
    async def exercise():
        config["ais_logger"].update(commit_seconds=0.01, status_seconds=0.01)
        path = tmp_path / "ais.sqlite"
        socket = FakeSocket([json.dumps(messages[0])])
        task = asyncio.create_task(ais.record(config, path, "fixture-key", lambda *a, **k: socket))
        try:
            for _ in range(50):
                await asyncio.sleep(0.005)
                if path.exists():
                    with sqlite3.connect(path) as reader:
                        if reader.execute("SELECT count(*) FROM positions").fetchone() == (1,):
                            break
            else:
                pytest.fail("position was not committed while socket was silent")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        with sqlite3.connect(path) as reader:
            assert reader.execute("SELECT count(*) FROM positions").fetchone() == (1,)
    asyncio.run(exercise())
    assert "AIS messages=1" in capsys.readouterr().out


def test_missing_key_exits_before_opening_database(tmp_path, monkeypatch):
    monkeypatch.delenv("AISSTREAM_KEY", raising=False)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["ais_logger"])
    with pytest.raises(SystemExit) as error:
        ais.main()
    assert error.value.code == 2
    assert not (tmp_path / "ais").exists()


@pytest.fixture
def coverage_archive(tmp_path):
    path = tmp_path / "ais.sqlite"
    archive = ais.Archive(path)
    rows = json.loads((FIXTURES / "coverage.json").read_text())
    archive.db.executemany("""
        INSERT INTO positions(mmsi, timestamp_utc, lat, lon, message_type)
        VALUES (?, ?, ?, ?, 'PositionReport')
    """, rows)
    archive.close()
    return path


def test_coverage_distinct_counts_boundaries_window_and_aoi(coverage_archive, config):
    grid, summary = ais.coverage_grid(coverage_archive, config, 24,
                                     datetime(2026, 11, 28, 20, tzinfo=timezone.utc))
    assert len(grid) == 24 and len(grid[0]) == 58
    assert grid[0][0] == 2
    assert grid[0][1] == 1
    assert grid[23][57] == 1
    assert sum(map(sum, grid)) == 4  # one vessel visits two cells
    assert summary["positions"] == 5
    assert summary["distinct_mmsis"] == 3
    assert summary["nonempty_cells"] == 3
    assert summary["cells"][-1]["bbox"] == [41.65, 46.65, 41.8, 46.7]
    assert summary["window_start_utc"] == "2026-11-27T20:00:00.000000+00:00"


def test_coverage_png_and_summary(coverage_archive, config):
    from PIL import Image

    summary = ais.write_coverage(coverage_archive, config, 24,
                                 datetime(2026, 11, 28, 20, tzinfo=timezone.utc))
    png = coverage_archive.parent / "coverage.png"
    with Image.open(png) as image:
        assert image.format == "PNG"
        assert image.size == (1200, 600)
        image.verify()
    saved = json.loads((coverage_archive.parent / "coverage.summary.json").read_text())
    assert saved == summary
    assert saved["thresholds"] == {"hours": 24, "grid_degrees": 0.25, "bbox": [27.4, 40.9, 41.8, 46.7]}
    assert saved["input_files"] == [str(coverage_archive)]
    assert saved["runtime_seconds"] >= 0


def test_empty_coverage_cli_needs_no_key(tmp_path, config, monkeypatch):
    path = tmp_path / "ais" / "ais.sqlite"
    ais.Archive(path).close()
    monkeypatch.delenv("AISSTREAM_KEY", raising=False)
    monkeypatch.setenv("MARIS_DATA", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["ais_logger", "--coverage"])
    ais.main()
    saved = json.loads((path.parent / "coverage.summary.json").read_text())
    assert saved["positions"] == saved["distinct_mmsis"] == saved["nonempty_cells"] == 0
    assert saved["cells"] == []
    assert saved["thresholds"]["hours"] == 24
    assert (path.parent / "coverage.png").is_file()


@pytest.mark.parametrize("hours", [0, -1, float("nan"), float("inf")])
def test_coverage_rejects_invalid_hours(coverage_archive, config, hours):
    with pytest.raises(ValueError, match="hours"):
        ais.coverage_grid(coverage_archive, config, hours)


def test_missing_coverage_archive_is_not_created(tmp_path, config):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        ais.coverage_grid(path, config, 24)
    assert not path.exists()
