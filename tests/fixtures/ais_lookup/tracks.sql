-- Synthetic task-001 schema. UTC target: 2026-11-27T20:00:00Z.
CREATE TABLE positions (
    mmsi INTEGER NOT NULL, timestamp_utc TEXT NOT NULL,
    lat REAL NOT NULL, lon REAL NOT NULL, sog REAL, cog REAL,
    heading REAL, message_type TEXT NOT NULL,
    PRIMARY KEY (mmsi, timestamp_utc, message_type, lat, lon)
);
CREATE INDEX positions_time ON positions(timestamp_utc);
CREATE TABLE static_data (
    mmsi INTEGER PRIMARY KEY, timestamp_utc TEXT NOT NULL,
    name TEXT, ship_type INTEGER, length REAL, width REAL
);
-- East at equator, 10 knots for 20 minutes = 6173.333333 m.
-- Equatorial WGS84: circumference = 2*pi*6378137 m; end lon=30.055456...
INSERT INTO positions VALUES
(271000001, '2026-11-27T19:50:00.000000+00:00', 0, 30, 10, 90, NULL, 'PositionReport'),
(271000001, '2026-11-27T20:10:00.000000+00:00', 0, 30.055456, 10, 90, NULL, 'PositionReport'),
(271000002, '2026-11-27T19:40:00.000000+00:00', 0, 30, 10, 90, NULL, 'PositionReport'),
(271000003, '2026-11-27T20:20:00.000000+00:00', 0, 30.055456, 10, 90, NULL, 'PositionReport'),
(271000004, '2026-11-27T20:00:00.000000+00:00', 0, 32, NULL, NULL, NULL, 'PositionReport'),
-- Exactly +/-30 minutes included; one microsecond farther excluded.
(271000005, '2026-11-27T19:30:00.000000+00:00', 0, 30, 0, NULL, NULL, 'PositionReport'),
(271000006, '2026-11-27T20:30:00.000000+00:00', 0, 30, 0, NULL, NULL, 'PositionReport'),
(271000007, '2026-11-27T19:29:59.999999+00:00', 0, 30, 10, 90, NULL, 'PositionReport'),
(271000008, '2026-11-27T20:30:00.000001+00:00', 0, 30, 10, 90, NULL, 'PositionReport'),
(271000009, '2026-11-27T19:50:00.000000+00:00', 0, 30, NULL, 90, NULL, 'PositionReport'),
(271000010, '2026-11-27T19:50:00.000000+00:00', 0, 30, 10, NULL, NULL, 'PositionReport'),
(271000011, '2026-11-27T20:00:00.000000+00:00', 0, 30, NULL, NULL, NULL, 'PositionReport'),
-- 0.04 deg past east edge: 4452.8 m; 0.05 deg: 5566.0 m.
(271000012, '2026-11-27T20:00:00.000000+00:00', 0, 30.14, 0, 0, NULL, 'PositionReport'),
(271000013, '2026-11-27T20:00:00.000000+00:00', 0, 30.15, 0, 0, NULL, 'PositionReport');
INSERT INTO static_data VALUES
(271000001, '2026-11-27T19:00:00.000000+00:00', 'EASTBOUND', 80, 100, 13);
