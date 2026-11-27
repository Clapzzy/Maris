These are hand-authored, recorded-format AIS Stream envelopes, following
https://aisstream.io/documentation. They are synthetic vessels, not live captures
or evidence of Black Sea reception. No key or live connection is needed.

Hand expectations: two positions; metadata UTC times (not AIS seconds); heading
511 means unavailable. MMSI 271000001's latest static report is MARIS FIXTURE,
type 80, length 80 + 20 = 100 m, width 6 + 7 = 13 m. The older static report
must not replace it when messages arrive out of order.

`coverage.json` contains hand-written SQLite input rows (MMSI, UTC, lat, lon).
For a 24 h window ending 2026-11-28 20:00 UTC: five positions qualify, three
distinct vessels. Southwest cell (row 0, column 0) has two distinct vessels;
the exact 27.65°E boundary belongs to column 1 (one vessel). The inclusive
northeast corner belongs to row 23, column 57 (one vessel). The remaining
four rows are before/after the window or outside the AOI and must not count.
