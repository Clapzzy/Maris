# 001-ais-logger

**Title.** AIS logger for the whole Black Sea, recording to SQLite
**Size.** S
**Status.** ready
**Area.** maris/ais_logger.py, maris/__init__.py, config.yaml, requirements.txt, tests/test_ais_logger.py, tests/fixtures/ais/
**Secrets.** AISSTREAM_KEY (only for the command center's live job; the session tests on fixtures)

## Goal

Every later step (matching, dark ships, spoofing) needs AIS positions at each Sentinel-1 acquisition time, and aisstream.io keeps no history. The task tracker shows the logger as not started on 27 Nov, so every hour it is not running is AIS we can never get back. Build it first and smallest.

## Acceptance

- `python -m maris.ais_logger` subscribes to aisstream.io (`wss://stream.aisstream.io/v0/stream`) with the AOI box from `config.yaml` (27.4–41.8°E, 40.9–46.7°N) and the message types PositionReport, StandardClassBPositionReport, ShipStaticData; the key comes from the `AISSTREAM_KEY` environment variable only.
- Each position is stored once in SQLite at `$MARIS_DATA/ais/ais.sqlite`: MMSI, UTC time from the message metadata, lat, lon, SOG, COG, heading, message type; static data (MMSI, name, ship type, length from A+B, width) in a second table, latest row wins. WAL mode; a commit at least every 5 s.
- Reconnects on disconnect or silence over 60 s with backoff up to 60 s, and never exits on a malformed message; prints one status line a minute (messages, distinct MMSIs in the last hour, last message age).
- `python -m maris.ais_logger --coverage` writes `$MARIS_DATA/ais/coverage.png` and `coverage.summary.json`: a 0.25° grid of distinct MMSIs per cell over the last N hours (default 24), so the domain researcher sees which coasts are heard.
- Tests use recorded message fixtures (JSON in the aisstream format) and a fake socket; expected rows are written by hand from the fixture values.

## From the build plan

Free key; coverage comes from volunteer shore stations, good near Turkey, Bulgaria and Romania, thin offshore and off Russia and Ukraine. Risk signal later: speed under 2 knots near a cable. Matching uses reports from 30 minutes before to 30 after each scene time.

## Decided by the command center

- SQLite over Parquet: one writer, append-only, readable by every later step; Parquet exports can come later.
- Dependency: `websockets` (pinned in requirements.txt). No async framework beyond asyncio.

## Approach

## Receipts

## Deviations

## Questions

## Next

Command center, after merge: `hk job start ais --restart --env AISSTREAM_KEY -- python -m maris.ais_logger` on the always-on machine; after one hour, `python -m maris.ais_logger --coverage` and look at the PNG.
