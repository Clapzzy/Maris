"""Continuously archive AIS Stream messages; run with ``python -m maris.ais_logger``.

Times are reception times from AIS Stream's MetaData.time_utc, not the AIS
seconds-only Timestamp. SQLite is intentionally independent of radar scenes.
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import signal
import sqlite3
import tempfile
import time

import yaml
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException


ROOT = Path(__file__).resolve().parents[1]
POSITION_TYPES = {"PositionReport", "StandardClassBPositionReport"}


def utc_now():
    return datetime.now(timezone.utc)


def timestamp(value):
    """Accept ISO 8601 and AIS Stream's Go-style '... +0000 UTC' timestamps."""
    parsed = datetime.fromisoformat(value.strip().removesuffix(" UTC"))
    if parsed.tzinfo is None:
        raise ValueError("metadata time must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


def load_config(path):
    with Path(path).open() as source:
        config = yaml.safe_load(source)
    west, south, east, north = config["aoi"]["bbox"]
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("invalid AOI bbox")
    settings = config["ais_logger"]
    for key in ("open_timeout_seconds", "commit_seconds", "silence_seconds", "status_seconds",
                "status_lookback_hours", "reconnect_initial_seconds",
                "reconnect_max_seconds", "coverage_grid_degrees", "coverage_hours"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"invalid ais_logger.{key}")
    if settings["commit_seconds"] > 5 or settings["silence_seconds"] > 60:
        raise ValueError("commit/silence intervals exceed recording contract")
    if not settings["reconnect_initial_seconds"] <= settings["reconnect_max_seconds"] <= 60:
        raise ValueError("invalid reconnect bounds")
    return config


def subscription(config, key):
    west, south, east, north = config["aoi"]["bbox"]
    return {"APIKey": key, "BoundingBoxes": [[[south, west], [north, east]]],
            "FilterMessageTypes": config["ais_logger"]["message_types"]}


def optional_number(value, unavailable):
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) and 0 <= number < unavailable else None


class Archive:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=5)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS positions (
                mmsi INTEGER NOT NULL, timestamp_utc TEXT NOT NULL,
                lat REAL NOT NULL, lon REAL NOT NULL, sog REAL, cog REAL,
                heading REAL, message_type TEXT NOT NULL,
                PRIMARY KEY (mmsi, timestamp_utc, message_type, lat, lon)
            );
            CREATE INDEX IF NOT EXISTS positions_time ON positions(timestamp_utc);
            CREATE TABLE IF NOT EXISTS static_data (
                mmsi INTEGER PRIMARY KEY, timestamp_utc TEXT NOT NULL,
                name TEXT, ship_type INTEGER, length REAL, width REAL
            );
            CREATE INDEX IF NOT EXISTS static_time ON static_data(timestamp_utc);
        """)
        self.messages = self.malformed = self.stored = 0
        self.last_message = None

    def ingest(self, raw):
        """A malformed frame never stops reception; never log raw data or secrets."""
        self.messages += 1
        self.last_message = time.monotonic()
        try:
            return self._ingest(json.loads(raw))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            self.malformed += 1
            return False

    def _ingest(self, envelope):
        kind = envelope["MessageType"]
        if kind not in POSITION_TYPES | {"ShipStaticData"}:
            return False
        metadata = envelope["MetaData"]
        body = envelope["Message"][kind]
        if body.get("Valid") is False:
            raise ValueError("invalid AIS report")
        mmsi = int(metadata["MMSI"])
        if not 100000000 <= mmsi <= 999999999 or int(body.get("UserID", mmsi)) != mmsi:
            raise ValueError("invalid or inconsistent MMSI")
        when = timestamp(metadata["time_utc"])
        if kind in POSITION_TYPES:
            lat = float(body.get("Latitude", metadata.get("latitude", metadata.get("Latitude"))))
            lon = float(body.get("Longitude", metadata.get("longitude", metadata.get("Longitude"))))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("unavailable position")
            cursor = self.db.execute(
                "INSERT OR IGNORE INTO positions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (mmsi, when, lat, lon, optional_number(body.get("Sog"), 102.3),
                 optional_number(body.get("Cog"), 360),
                 optional_number(body.get("TrueHeading"), 360), kind))
        else:
            dimensions = body.get("Dimension") or {}
            def dimension(a, b):
                value = float(dimensions[a]) + float(dimensions[b])
                if not math.isfinite(value) or value < 0:
                    raise ValueError("invalid dimensions")
                return value or None

            length = dimension("A", "B") if "A" in dimensions and "B" in dimensions else None
            width = dimension("C", "D") if "C" in dimensions and "D" in dimensions else None
            name = body.get("Name", metadata.get("ShipName", "")).strip(" @\x00")
            ship_type = body.get("Type")
            ship_type = int(ship_type) if ship_type is not None else None
            cursor = self.db.execute("""
                INSERT INTO static_data VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(mmsi) DO UPDATE SET
                    timestamp_utc=excluded.timestamp_utc, name=excluded.name,
                    ship_type=excluded.ship_type, length=excluded.length, width=excluded.width
                WHERE excluded.timestamp_utc >= static_data.timestamp_utc
            """, (mmsi, when, name, ship_type, length, width))
        self.stored += cursor.rowcount
        return bool(cursor.rowcount)

    def status(self, settings, now=None):
        start = ((now or utc_now()) - timedelta(hours=settings["status_lookback_hours"]))
        count = self.db.execute("""
            SELECT count(DISTINCT mmsi) FROM (
                SELECT mmsi FROM positions WHERE timestamp_utc >= ?
                UNION ALL SELECT mmsi FROM static_data WHERE timestamp_utc >= ?
            )
        """, (start.isoformat(timespec="microseconds"),) * 2).fetchone()[0]
        age = "never" if self.last_message is None else f"{time.monotonic() - self.last_message:.0f}s"
        return (f"AIS messages={self.messages} stored={self.stored} malformed={self.malformed} "
                f"distinct_mmsis_last_{settings['status_lookback_hours']}h={count} last_message_age={age}")

    def close(self):
        try:
            self.db.commit()
        finally:
            self.db.close()


async def maintain(archive, settings):
    """Flush even while recv is silent or reconnection is backing off."""
    last_status = time.monotonic()
    while True:
        await asyncio.sleep(settings["commit_seconds"])
        archive.db.commit()
        if time.monotonic() - last_status >= settings["status_seconds"]:
            print(archive.status(settings), flush=True)
            last_status = time.monotonic()


async def receive(archive, config, key, connector):
    settings = config["ais_logger"]
    delay = settings["reconnect_initial_seconds"]
    while True:
        started = time.monotonic()
        try:
            async with connector(settings["endpoint"], compression="deflate", proxy=None,
                                 open_timeout=settings["open_timeout_seconds"]) as socket:
                # AIS Stream requires subscription within 3 seconds of opening.
                await socket.send(json.dumps(subscription(config, key)))
                while True:
                    raw = await asyncio.wait_for(socket.recv(), settings["silence_seconds"])
                    archive.ingest(raw)
        except (OSError, TimeoutError, WebSocketException) as error:
            # Do not print exception strings: a server may echo a subscription/key.
            if time.monotonic() - started >= settings["silence_seconds"]:
                delay = settings["reconnect_initial_seconds"]
            print(f"AIS reconnect reason={type(error).__name__} delay={delay:g}s", flush=True)
            await asyncio.sleep(delay)
            delay = min(delay * 2, settings["reconnect_max_seconds"])


async def record(config, path, key, connector=connect):
    archive = Archive(path)
    maintenance = asyncio.create_task(maintain(archive, config["ais_logger"]))
    receiver = asyncio.create_task(receive(archive, config, key, connector))
    try:
        # Propagate disk/maintenance failures rather than silently losing commits.
        done, _ = await asyncio.wait({maintenance, receiver}, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in (maintenance, receiver):
            task.cancel()
        await asyncio.gather(maintenance, receiver, return_exceptions=True)
        archive.close()


async def live(config, path, key):
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    await record(config, path, key)


def coverage_grid(path, config, hours, now=None):
    """Aggregate in SQLite so memory use doesn't grow with the position archive.

    Cells are anchored at the AOI's southwest corner, with west/south edges
    included. The final row/column includes the north/east AOI boundary.
    """
    if not math.isfinite(hours) or hours <= 0:
        raise ValueError("coverage hours must be finite and positive")
    end = now or utc_now()
    start = end - timedelta(hours=hours)
    west, south, east, north = config["aoi"]["bbox"]
    size = config["ais_logger"]["coverage_grid_degrees"]
    columns = math.ceil((east - west) / size)
    rows = math.ceil((north - south) / size)
    window = (start.isoformat(timespec="microseconds"),
              end.isoformat(timespec="microseconds"), west, east, south, north)
    where = "timestamp_utc >= ? AND timestamp_utc <= ? AND lon >= ? AND lon <= ? AND lat >= ? AND lat <= ?"
    # Read-only prevents a typo/missing archive from silently creating a blank DB.
    with sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True) as reader:
        cells = reader.execute(f"""
            SELECT min(CAST((lon - ?) / ? AS INTEGER), ?) AS col,
                   min(CAST((lat - ?) / ? AS INTEGER), ?) AS row,
                   count(DISTINCT mmsi)
            FROM positions WHERE {where} GROUP BY col, row ORDER BY row, col
        """, (west, size, columns - 1, south, size, rows - 1) + window).fetchall()
        positions, vessels = reader.execute(
            f"SELECT count(*), count(DISTINCT mmsi) FROM positions WHERE {where}", window
        ).fetchone()
    grid = [[0] * columns for _ in range(rows)]
    for col, row, count in cells:
        grid[row][col] = count
    summary = {
        "source": "aisstream.io", "timestamp_source": "MetaData.time_utc",
        "input_files": [str(Path(path).resolve())],
        "window_start_utc": window[0], "window_end_utc": window[1],
        "generated_utc": utc_now().isoformat(timespec="microseconds"),
        "thresholds": {"hours": hours, "grid_degrees": size, "bbox": config["aoi"]["bbox"]},
        "grid_rows": rows, "grid_columns": columns,
        "grid_origin": "southwest; west/south inclusive; final cells include north/east boundary",
        "positions": positions, "distinct_mmsis": vessels, "nonempty_cells": len(cells),
        "cells": [{"row": row, "column": col, "distinct_mmsis": count,
                   "bbox": [west + col * size, south + row * size,
                            min(west + (col + 1) * size, east),
                            min(south + (row + 1) * size, north)]}
                  for col, row, count in cells],
        "interpretation": "Received AIS only. Empty cells do not establish absence of ships. No coastline mask.",
    }
    return grid, summary


def write_coverage(path, config, hours, now=None):
    started = time.monotonic()
    grid, summary = coverage_grid(path, config, hours, now)
    # Plotting is loaded only for the offline coverage command.
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    west, south, east, north = config["aoi"]["bbox"]
    size = config["ais_logger"]["coverage_grid_degrees"]
    xedges = [min(west + i * size, east) for i in range(summary["grid_columns"] + 1)]
    yedges = [min(south + i * size, north) for i in range(summary["grid_rows"] + 1)]
    figure, axis = plt.subplots(figsize=(10, 5), layout="constrained")
    image = axis.pcolormesh(xedges, yedges, grid, shading="flat", vmin=0,
                           vmax=max(1, max(map(max, grid))), cmap="viridis")
    figure.colorbar(image, ax=axis, label="Distinct MMSIs per cell")
    axis.set(xlabel="Longitude (°E)", ylabel="Latitude (°N)", xlim=(west, east), ylim=(south, north),
             title=f"Black Sea AIS reception · last {hours:g} h\n"
                   f"Through {summary['window_end_utc']} · {summary['distinct_mmsis']} distinct MMSIs")
    axis.set_aspect(1 / math.cos(math.radians((south + north) / 2)))
    figure.text(0.5, 0.005, "Received AIS only: empty cells do not establish absence of ships.",
                ha="center", fontsize=8)
    directory = Path(path).parent
    png_temp = json_temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".png", delete=False) as temporary:
            png_temp = Path(temporary.name)
        figure.savefig(png_temp, dpi=120)
        summary["runtime_seconds"] = round(time.monotonic() - started, 3)
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, suffix=".json", delete=False) as temporary:
            json_temp = Path(temporary.name)
            json.dump(summary, temporary, indent=2, allow_nan=False)
            temporary.write("\n")
        png_temp.replace(directory / "coverage.png")
        json_temp.replace(directory / "coverage.summary.json")
    finally:
        plt.close(figure)
        for temporary in (png_temp, json_temp):
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--coverage", action="store_true", help="plot the existing archive without connecting")
    parser.add_argument("--hours", type=float, help="coverage lookback; default from config.yaml")
    args = parser.parse_args()
    config = load_config(args.config)
    path = Path(os.environ.get("MARIS_DATA", ROOT / "data")) / "ais" / "ais.sqlite"
    if args.coverage:
        hours = config["ais_logger"]["coverage_hours"] if args.hours is None else args.hours
        try:
            summary = write_coverage(path, config, hours)
        except (ValueError, sqlite3.Error) as error:
            parser.error(f"coverage: {error}")
        print(f"AIS coverage positions={summary['positions']} distinct_mmsis={summary['distinct_mmsis']} "
              f"output={path.parent / 'coverage.png'}", flush=True)
        return
    if args.hours is not None:
        parser.error("--hours requires --coverage")
    key = os.environ.get("AISSTREAM_KEY")
    if not key:
        parser.error("AISSTREAM_KEY must be set in the environment")
    print(f"AIS recording database={path}", flush=True)
    with suppress(KeyboardInterrupt, asyncio.CancelledError):
        asyncio.run(live(config, path, key))


if __name__ == "__main__":
    main()
