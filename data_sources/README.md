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
data, not a verified exclusion radius. The zones placeholder is empty. EEZs contain
real source boundaries as described below. The PNG labels placeholder features explicitly;
EEZs and zones, when supplied, are drawn as outlines (including holes).

## Marine Regions EEZs

`eez.geojson` is a clipped, simplified derivative of the Marine Regions WFS
`MarineRegions:eez` layer, retrieved on 2026-11-28 from
<https://geo.vliz.be/geoserver/MarineRegions/wfs>. Attribution: **Flanders Marine
Institute (VLIZ), Marine Regions, World EEZs**. Licence: **CC BY 4.0**
(<https://creativecommons.org/licenses/by/4.0/>). Each feature includes the exact
request URL, attribution, licence, original Marine Regions ID, raw-response SHA256,
retrieval timestamp, clipping bbox and simplification tolerance in its properties.
Normalised build outputs retain these fields; `source` becomes the input basename,
as with other context inputs. The summary identifies this input as `bundled`.

The WFS query selects BGR, ROU, UKR, RUS, GEO and TUR by `iso_ter1`, intersecting
the configured AOI. Geometries are clipped to `[27.4, 40.9, 41.8, 46.7]` in WGS84
and simplified with topology preservation at 0.001 degrees (about 110 m latitude).
This is a map reference layer, marked `approximate: true` for that simplification.
The source's Ukraine feature is named "Overlapping claim Ukraine: Ukraine / Russia";
its name, `boundary_type` and `sovereign_claims` are retained. Country is the source's
territory ISO3, not a resolution of overlapping claims. Separate feature
simplification does not guarantee coincident shared edges between countries.

`--build` uses this committed dataset offline. To fetch a new AOI subset, run:

```sh
MARIS_DATA=/path/to/shared/data python -m maris.context --download-eez --build
```

The downloader makes at most **one HTTP request per uncached query**, with no
automatic retries or pagination. Raw responses and request URLs are cached under
`$MARIS_DATA/raw/context/<query-sha256>/`. A complete response covering every
configured state is required. The prepared file must fit `context.eez_max_bytes`
(999999). It is staged at `context/incoming/eez/marine_regions.geojson`; a different
existing file is never overwritten. Other incoming EEZ files are still combined
normally, so use a clean incoming directory for a refresh. Change the bbox,
simplification or WFS settings in `config.yaml`, not in code. A broader query taking
more than a few minutes should be run by the command center as a job.
