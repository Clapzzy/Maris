Synthetic UI artifacts, not a labelled evaluation set or real ship observations.
The official-format product names are synthetic. The acquisition is 12:00 UTC,
14:00 EET in Sofia on 27 November 2026. Summary counts deliberately disagree with
the three map features to prove the app reads counts rather than recounting ships.
The radar is 2 x 2 RGB: red/green on top, blue/white below. At 0.1 degrees per pixel,
its bounds are west 28, south 43.8, east 28.2, north 44. The tests create disposable
GeoTIFF/PNG/Parquet artifacts from this JSON; no binary raster is committed.
MMSI 123456789 is matched; 987654321 is unmatched and must have a hollow AIS marker.

demo.json supplies hand-chosen summary counts, a rectangular scene footprint and
ranked drafts. These counts deliberately exceed the plotted fixture features.
Risk candidates tie at six points: the ship at 1400 m ranks before the one at
2000 m; the zero-point ship at 100 m ranks last. The cached draft takes priority
over this fallback ranking. Tests create only tiny images and disposable runs.
The optional land basemap is another hand-drawn rectangle, not real coastline;
the tests write it to a disposable GeoPackage and check the prepared geometry.
