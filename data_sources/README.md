# Context inputs

Run `MARIS_DATA=/path/to/shared/data python -m maris.context --build`.
The six outputs live in `$MARIS_DATA/context/`. These are static reference layers,
independent of scene acquisition time. The app should only read these artifacts.

Drop researcher files into `$MARIS_DATA/context/incoming/<layer>/` for `cables`,
`pipelines`, `eez`, `ports`, `zones` or `ignore`. All supported files in a layer
are combined, in filename order. Any incoming files replace that layer's committed
placeholders completely. To publish an intentionally empty layer, supply an empty
GeoJSON FeatureCollection. Unknown file formats and invalid features fail the build
before it replaces any generated artifact. Inputs are never modified.

All inputs use WGS84 longitude, latitude. GeoJSON supports Point/MultiPoint for
ports and ignore, LineString/MultiLineString for cables and pipelines, and
Polygon/MultiPolygon for EEZs and zones. Polygon rings must be closed.
KML supports Placemark names, ExtendedData Data/value or SchemaData/SimpleData,
polygon holes and MultiGeometry. KMZ reads all embedded KML files without extracting
them to disk. GPX reads waypoints, routes and each track segment; for polygon layers,
a route or track segment must be a closed ring. GPX metadata fields go in extensions.
CSV requires `lon,lat` columns; line or polygon vertices are grouped by `name` in
row order, with identical metadata on each vertex. CSV points are separate rows.
CSV cannot represent polygon holes or multipart geometry; use GeoJSON or KML.

Each feature needs `name`, plus these fields:

| Layer | Fields |
| --- | --- |
| cables, pipelines | `owner` (optional, otherwise null) |
| eez, ports | `country` (ISO3, e.g. BGR) |
| zones | `kind` (`thin_ais` or `war_affected`) |
| ignore | `kind` (`platform`, `buoy`, `wind`), positive `radius_m` |

Every normalised feature also has `source`, `input_file`, `placeholder` and
`approximate`. `source` is the input basename, except that a supplied
`source: placeholder` or `placeholder: true` is preserved as `source: placeholder`.
`input_file` always retains the basename. Placeholder implies approximate;
researcher data can also set `approximate: true`. Summaries retain full input paths.

The committed routes are illustrative straight lines, not surveyed alignments.
Balchik–Poti connects approximate endpoints; TurkStream and Blue Stream are
approximate lines. All eight port locations are approximate. Galata uses the task's
approximate 28.27 E, 43.18 N position; its 500 m radius is illustrative placeholder
data, not a verified exclusion radius. EEZ and zones placeholders are empty: no
invented borders or affected areas. The PNG labels placeholder features explicitly;
EEZs and zones, when supplied, are drawn as outlines (including holes).

`--download-eez` is pending authorization of the Marine Regions WFS host
`geo.vliz.be` (see task 009 Questions). Until then, supply EEZ files through the
same incoming directory. No EEZ boundaries are downloaded during `--build`.
