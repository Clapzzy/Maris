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
| ignore | `kind` (`platform`, `buoy`, `wind`, `lighthouse`, `light_vessel`), positive `radius_m` |

Every normalised feature also has `source`, `input_file`, `placeholder` and
`approximate`. `source` is the input basename, except that a supplied
`source: placeholder` or `placeholder: true` is preserved as `source: placeholder`.
For ignore features with a `source_id`, `source` retains the upstream provider;
`source_id`, `operator`, licences, attribution, `fetched_at`, aliases and all
merged `source_records` survive normalisation. `input_file` always retains the
basename. Placeholder implies approximate;
researcher data can also set `approximate: true`. Summaries retain full input paths.

The committed routes are illustrative straight lines, not surveyed alignments.
Balchik–Poti connects approximate endpoints; TurkStream and Blue Stream are
approximate lines. All eight port locations are approximate. The ignore layer
contains real source positions as described below; the old illustrative Galata
position has been removed. The zones placeholder is empty. EEZs contain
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


## Fixed offshore structures (ignore list)

`ignore.geojson` contains **23 platform positions**, fetched on **2026-11-28 at
09:38:15 UTC**, within the configured `[27.4, 40.9, 41.8, 46.7]` AOI. It is 56,105
bytes. It combines 28 retained source records; five nearby duplicates are merged
using WGS84 geodesic distances of at most **200 m** from the retained position.
Coordinates always come from one upstream record; they are never averaged or
invented. Real names take precedence over generated source-ID labels. Node points
are exact as supplied; OSM way/relation bbox centers are marked `approximate: true`
and `position_method: bbox_center`. This is source precision, not a positional
accuracy guarantee. Unknown operators remain null. Source tags, names, IDs and
licences remain available under `source_records`, including both sources when merged.

Sources and redistribution terms:

- **EMODnet Human Activities, Oil and Gas, Offshore Installations**, WFS
  [`emodnet:platforms`](https://ows.emodnet-humanactivities.eu/wfs?service=WFS&version=1.0.0&request=GetCapabilities).
  Attribution: EMODnet Human Activities; data originator **Cogea Srl**. The
  [dataset metadata](https://ows.emodnet-humanactivities.eu/geonetwork/srv/api/records/ddbe3597-4e3f-4e74-8d31-947c4efef2e9)
  publishes **CC BY 4.0**, with no limitations on public access. Licence:
  <https://creativecommons.org/licenses/by/4.0/>. Seven AOI records were returned;
  three explicitly labelled MODU (mobile drilling units) were excluded.
- **© OpenStreetMap contributors**, via
  [Overpass](https://overpass-api.de/api/interpreter), **Open Database Licence
  (ODbL) 1.0**: <https://opendatacommons.org/licenses/odbl/1-0/>. See
  [OSM attribution and copyright](https://www.openstreetmap.org/copyright).
  The combined database is distributed under ODbL 1.0, retaining the separate
  EMODnet attribution and CC BY 4.0 terms for its records. Preserve this attribution
  and licence information with redistributed outputs.

OSM selection includes `man_made=offshore_platform`, `seamark:type=platform`,
`seamark:type=light_vessel`, and lighthouses with explicit `location=offshore` or
`offshore=yes`. Lighthouses lacking explicit offshore evidence are excluded to
avoid treating coastal lights as vessels. Ordinary `seamark:type=buoy_*` objects
are excluded unless a horizontal `length`, `width` or `diameter` (including
`seamark:buoy:*` variants) explicitly exceeds 10 m. Missing dimensions, ambiguous
units, height alone and exactly 10 m do not qualify. No qualifying buoys, offshore
lighthouses or light vessels were found in this response. OSM names explicitly
identifying MODU, jack-up or СПБУ mobile units, and OSM platforms within 200 m of
EMODnet's mobile records, are excluded (four OSM records here). Excluded source IDs
are listed in the bundled collection's `excluded_mobile` metadata. Remaining
platform tags are source evidence of fixed structures, not a fresh survey.

Named positions: **ARHANGELSKAYA-7, BOTAŞ Silivri Doğal Gaz Depolama Tesisi,
GAS PLATFORM, GOLICYNO-5, PFSS-8, PFSS-U Fixed satelite platform, PGSU 3,
PGSU 6, PGSU 7, PGSU-4, SHTORMOVAYA-17, Док**. The other positions have OSM
source-ID labels. `--build` and `--refresh-ignore` print counts by kind and all
names/aliases. The summary also records missing expected names.

**Missing by name: Galata, Kavarna, Lebada and Midia.** EMODnet's Bulgarian record
BG01 is named only `GAS PLATFORM` at `[28.19325, 43.04461]`; it is not relabelled
Galata. OSM has Romanian PGSU/PFSS platforms, but neither response supplies the
expected Lebada/Midia names. No coordinates or aliases were invented to fill these
gaps. Coverage and source dates can be incomplete or stale.

`--build` uses this bundled dataset offline, unless incoming ignore files are
present. It also clips the ignore layer to the current configured bbox. The
existing 500 m ignore radius is retained via `context.ignore_radius_m`; matching
and risk rules are unchanged. The 200 m deduplication distance is a separate setting.

To refresh in a clean review data directory, run:

```sh
MARIS_DATA=/path/to/clean-review-data python -m maris.context --refresh-ignore --build
```

Each explicit refresh performs at most **two requests: one EMODnet WFS GET and one
Overpass POST**, with a configured 45 s timeout and no retries or pagination.
Raw replies and exact requests are archived in a new immutable directory under
`$MARIS_DATA/raw/context/ignore/fetch-*/`; the prepared dataset is cached there too.
Truncated WFS results and Overpass error remarks fail without publishing a partial
ignore layer. The prepared GeoJSON must fit `context.ignore_max_bytes` (999999).
It is staged at `$MARIS_DATA/context/incoming/ignore/sources.geojson`. An existing
different input is never replaced; the error points to the newly cached dataset.
Use a clean review directory for subsequent refreshes. Review the prepared file
before promoting it to the bundled dataset. The original task's discovery replies,
WFS capabilities/schema, and EMODnet licence metadata are archived in shared data
under `raw/context/ignore-discovery/`. The bundled collection records the exact
WFS URL, form-encoded Overpass query, fetch timestamp and both raw-response SHA256s.
