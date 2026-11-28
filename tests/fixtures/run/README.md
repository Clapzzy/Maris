The fake CLI publishes hand-set counts: three detections, two matched, one dark,
one high risk. It appends invocations, refuses summary overwrites and can fail
with exit 7 before publishing. It reads no data, rasters, services or credentials.
The canonical product name used by the tests is synthetic.
With FAKE_DEMO_CACHE, the fake app prepares the six assets in demo_cache.json.
PNG contents are synthetic text bytes: no raster rendering is exercised. Radar
and chip manifests model match-file mtime invalidation and refuse stale reuse or
orphan image overwrites. Tests require all six assets to be preserved on force,
alongside existing backups, and left untouched on ordinary resume.
The memory probe requests 256 MiB under a 64 MiB address-space cap; the kernel
must deny it before allocation. The expected failure is Python's MemoryError.

Scene selection: all latitudes span the configured box. Longitude widths give
full coverage, 1/2 coverage and 1/10 coverage, also exact in EPSG:6933 because
its x coordinate is linear in longitude. The 04:12 scene is the newest with
at least 20% coverage inside the 03:50–05:00 AIS archive; 06:00 is too late.
The midpoint is 04:12:12.5. Unique received ships inside its footprint and
inclusive +/-15 minute window are 1, 2 (boundary) and 5 (time endpoints).
Ship 3 is outside, 4 is one microsecond too late, 100 establishes archive bounds.
Names, footprints and MMSIs are synthetic; these are not operational scenes.
