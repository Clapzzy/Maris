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
For routes and ignore features with a `source_id`, `source` retains the upstream provider;
`source_id`, `operator`, licences, attribution, `fetched_at`, aliases and all
merged `source_records` survive normalisation. `input_file` always retains the
basename. Placeholder implies approximate;
researcher data can also set `approximate: true`. Summaries retain full input paths.

Route source coverage and any remaining named illustrative fallbacks are documented
below. All eight port locations are approximate. The ignore layer
contains real source positions as described below; the old illustrative Galata
position has been removed. The zones placeholder is empty. EEZs contain
real source boundaries as described below. The PNG labels placeholder features explicitly;
EEZs and zones, when supplied, are drawn as outlines (including holes).

## Open subsea routes (043)

Task 043 uses **EMODnet Human Activities** WFS and **© OpenStreetMap
contributors** via Overpass. TeleGeography data is not used. EMODnet cable layers
are `emodnet:shomcables` and `emodnet:sigcables` (the other telecommunication
layers' published extents do not intersect the Black Sea AOI); pipelines use
`emodnet:pipelines`. These are actual-route layers, with unspecified positional
accuracy. WFS capabilities and exact raw requests are archived in shared data
under `raw/context/routes-open-discovery/`. EMODnet records carry CC BY 4.0 and
EMODnet Human Activities attribution; retain any originator fields in `source_tags`.

OSM cables require `seamark:type=cable_submarine`, or `power=cable` /
`communication=cable` with `location=underwater` or `submarine=yes`. Pipelines
require `seamark:type=pipeline_submarine` or `man_made=pipeline` with
`location=underwater`, and `substance=gas|oil`. Inland/water pipelines and explicitly
planned or abandoned routes are excluded. Original names, tags, operators, source
IDs, fetch time, request URL and raw SHA256 are retained on each feature. Unknown
owners and service years remain null. Relations keep their member lines as separate
parts; no endpoints are connected by invented lines. For the same named route,
EMODnet takes precedence within 100 m; OSM retains uncovered segments.
Relations with absent or empty members are skipped and listed in the prepared
collection's `skipped_source_ids`; standalone ways are still processed. Populated
way members without geometry remain a validation error.

Redistribution: EMODnet records use [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
OSM uses [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/); retain
[© OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
The combined route database is distributed under ODbL, retaining the separate
EMODnet attribution and CC BY terms for its records. **App follow-up outside this
area:** add “EMODnet Human Activities (CC BY 4.0); © OpenStreetMap contributors
(ODbL)” with these links to the source line when displaying these layers.

**Current retrieval result (2026-11-28):** command center obtained a complete OSM
response from the mail.ru Overpass mirror: 26 ways plus relation/8214463 without
members. Offline preparation skips that relation and retains **15 real pipeline
features**: Blue Stream (1), TurkStream (9), CPC (3), Краснодарский край — Крым
(Kuban–Crimea, 1), and unnamed `osm:way/174153771` (1). Neither expected pipeline
name is missing, and no pipeline placeholders remain in `pipelines.geojson`.
OSM's original tags remain intact, including CPC's `fixme=route`; source geometry
is approximate reference linework, not a surveyed alignment. Some ways are sparse
or overlap; they are not joined or counted as distinct named pipelines.

EMODnet returned five cable candidates that clip to no AOI linework and zero
pipeline records. No named telecom cables were found in the complete OSM reply.
**KAFOS, Caucasus Cable System and Georgia–Russia remain missing by name.**
`cables.geojson` keeps the original illustrative Balchik–Poti geometry explicitly
labelled `placeholder`, with a source-coverage reason. One OSM underwater **power**
cable (way/385221167, Kuban–Crimea crossing) was prepared for review but omitted
from this named telecom bundle, as recorded in `omitted_source_ids`. Missing names
do not establish absence from the sea. No TeleGeography data is used.

Bundles retain the actual mirror request (including its 180 s query timeout), raw
SHA256s, source IDs/tags, licences, OSM base timestamp and fetch times derived from
the original cached response file mtimes in UTC. Replay preparation time is separate.
The original cache is unchanged at
`/home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/review-data/raw/context/routes/fetch-f3ada7af/`.
The offline replay and reviewed quicklook are recorded in task 043's receipts.

`--build` remains offline and reports real names/source counts, missing expected
names, and separate placeholder names in `context.summary.json` and CLI output.
Every route is clipped to the current AOI and simplified in a local metric
projection at 50 m (a processing tolerance, not an accuracy guarantee). Original
illustrative lines live separately in `cables-placeholders.geojson` and
`pipelines-placeholders.geojson` for future **named** fallback selection. A named
fallback is retained only after complete responses contain no corresponding named
route. Missing source names do not establish complete geographic absence.

To retrieve in a clean review directory (no existing context/risk outputs replaced):

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/review-fixed-live python -m maris.context --refresh-routes --build
```

Each refresh makes two WFS GETs and tries the configured `routes_overpass_url`
endpoints in order: `https://overpass-api.de/api/interpreter`, then
`https://maps.mail.ru/osm/tools/overpass/api/interpreter` on transport/HTTP failure.
With this configuration there are at most **four requests**, with 45 s timeout per
request, no retries of an endpoint or pagination, and at most 20 MB per response.
The answered endpoint is retained in feature `source_url`, collection
`source_requests`, and `osm.request.txt`. Numbered request/error files preserve
failed attempts. An invalid successful response still fails validation.
Exact queries and responses are archived in a new immutable
`$MARIS_DATA/raw/context/routes/fetch-*/` directory. Both prepared GeoJSON files
must total <2 MB. Truncation, error remarks, missing geometry and size-limit errors
publish neither layer. Prepared files remain cached for review; conflicting existing
inputs in either incoming layer prevent publishing both. Output staging uses
`context/incoming/{cables,pipelines}/sources.geojson`. Review coverage before copying
these prepared files to the committed bundles; incoming files take precedence over
bundles, so preserve/remove obsolete researcher inputs deliberately. A second
refresh uses a clean review directory. Longer downloads belong in command-center jobs.

After the bundled route changes are integrated, command center can rebuild
shared static context and regenerate risk plus downstream outputs on both scenes:

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.context --build
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.run --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --force risk
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.run --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 --force risk
```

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
