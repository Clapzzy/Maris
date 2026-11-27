# 001-ais-logger

**Title.** AIS logger for the whole Black Sea, recording to SQLite
**Size.** S
**Status.** merged 13c31665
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

1. Fixer increment 1/1: add regression tests for the reported 25-second opening handshake, configured timeout validation/forwarding, and subscription before any subsequent event-loop work.
2. Run the regressions before the fix; add `ais_logger.open_timeout_seconds: 60`, validate it, and pass it to `websockets.connect`, preserving subscription as the first action after connect.
3. Run `make check`; record findings, receipts and the exact command-center restart command. No live connection or background job in this session.

## Receipts

- Fixer increment 1/1, before fix: targeted `python -B -m pytest` timeout/slow-handshake regressions — exit 1; all 7 new cases failed (missing default, missing validation, and simulated 25-second handshake timing out).
- Fixer increment 1/1, after fix: `make check` — exit 0; compileall succeeded; 31 tests passed (0.80 s). Fake sockets verify timeout forwarding at 60 and 30 seconds, a simulated 25-second handshake, immediate subscription before yielding, and ingestion of the existing tiny AIS fixture. No network, key or live archive used.
- Increment 1: `make check` — exit 0; compileall succeeded; 16 tests passed (0.08 s). Tests use fake sockets only; no AIS subscription or key used.
- Increment 2: `make check` — exit 0; compileall succeeded; 24 tests passed (0.78 s). Coverage verified against hand-counted rows, exact grid/AOI/time boundaries, repeated vessels, PNG decoding and the key-free empty-archive CLI.
- Dependencies installed into the existing shared `.venv`; direct dependencies and the existing pytest version pinned in `requirements.txt`.
- Recording flushes independently of receive/reconnect, commits on shutdown, resubscribes after disconnect/silence, caps backoff at 60 s and avoids logging server exception text or credentials.
- Coverage uses read-only SQLite access and lazy headless plotting; summary records UTC window, input archive, AOI/grid/lookback settings, counts, nonzero cells and runtime. No live coverage or reception claimed.

## Deviations

- Command-center live finding — **fixed**: opening handshakes taking 13–25 seconds exceeded the library default. Added positive, finite `ais_logger.open_timeout_seconds: 60` and forwarded it as `websockets.connect(open_timeout=...)`; regression tests failed before the fix and now pass.
- Command-center subscription requirement — **fixed/verified**: send remains the first action after connect; fake socket rejects any intervening event-loop yield, stricter than the reported 3-second subscription deadline. No extra delay was present or added.
- Neither `tasks/001-ais-logger.review.md` nor `tasks/001-ais-logger.inspect.md` exists in this checkout; no additional written findings to address.
- No recorded captures were supplied. Tiny hand-authored AIS Stream-format envelopes are explicitly marked synthetic in `tests/fixtures/ais/README.md`; they do not claim live reception.
- No edits outside the assigned area except this required task-file update. The pre-existing untracked `.venv` symlink was left untouched.

## Questions

- None.

## Next

Command center, after merging this fix, restart from the main checkout on the always-on machine (the configuration now allows 60 seconds for opening):

`MARIS_DATA=/home/jorobg/Coding/Maris/data hk job start ais --restart --env AISSTREAM_KEY -- python -m maris.ais_logger`

The live key belongs only in the command-center job environment; no live connection was made in this session. Confirm the logger receives messages after the slower handshake and does not repeat opening-handshake timeouts.

After one hour: `python -m maris.ais_logger --coverage` (optionally `--hours 1`); inspect `$MARIS_DATA/ais/coverage.png` and `coverage.summary.json`. The default window is 24 h. Empty cells show no received AIS, not proven absence of ships.
