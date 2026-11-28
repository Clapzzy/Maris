# 043-real-routes

**Title.** Real subsea cable and pipeline routes instead of straight-line placeholders
**Size.** S
**Status.** merged 281c23b7
**Area.** maris/context.py (cables/pipelines sources only), data_sources/cables*, data_sources/pipelines*, data_sources/README.md, tests/test_context.py
**Secrets.** none

## Goal
Every risk reason ("1.4 km from the Balchik–Poti cable") depends on cable and pipeline geometry, which is still a straight-line placeholder (`source: placeholder`). Replace it with real public routes inside the AOI (config.yaml bbox) so the distances judges see are defensible.

## Acceptance
- Source amendment authorized by user on 2026-11-28: **do not use TeleGeography data**. Use EMODnet Human Activities WFS telecommunication cable/pipeline layers (CC BY 4.0/as published; cite EMODnet), with OpenStreetMap via Overpass (ODbL) filling coverage gaps. Retain per-feature source, ID, source URL, fetch time, owners/operator and RFS year where explicitly supplied.
- Cables: real AOI linework, including KAFOS, Caucasus Cable System and Georgia–Russia where available; report found and missing names. OSM requires submarine cable seamarks or underwater/submarine power/communication cables.
- Pipelines: EMODnet preferred; OSM underwater pipeline/seamark routes with gas/oil substance. TurkStream and Blue Stream expected; keep clearly labelled named fallbacks only where no matching source route is available. Transport failure does not establish route absence.
- Committed under data_sources/ (<2 MB, simplified to ~50 m); licences in data_sources/README.md. `maris.context --build` uses them offline; `--refresh-routes` re-fetches without overwriting curated inputs.
- Note app attribution changes. Fixtures and `make check` green. Exact context rebuild and `maris.run --force risk` commands for both official scenes below.

## Approach
Fixer pass (three increments maximum; command-center findings supplied in prompt):
1. Add ordered route Overpass endpoints and answered-endpoint provenance; fixture transport failures prove fallback order, stop-on-success and no publication on exhaustion; `make check`.
2. Skip and record relations with no members; tiny fixture proves valid ways survive and malformed populated members still fail; `make check`.
3. Replay the supplied complete cached responses offline using the preparation API, review and bundle real OSM pipelines while retaining cable placeholders; fixture/offline bundle tests verify source identity, geometry, coverage and provenance; `make check`.
No review/inspect files exist. Raw source cache remains untouched; shared context/risk outputs are not replaced. Record all findings and exact follow-up commands below.

Previous implementation approach:
1. Complete: metric clipping/simplification and synthetic cable provenance tests; `make check` passed.
2. Replace TeleGeography preparation/settings with EMODnet WFS + OSM underwater route selection, per-feature provenance, preference and named fallbacks; tiny hand-defined fixtures; `make check`.
3. Fetch bounded open-source AOI responses, bundle <2 MB, implement immutable `--refresh-routes`, offline build/coverage tests and licence notes; `make check` and stop.
All thresholds/endpoints/request limits stay in config.yaml; raw responses stay in shared data. No TeleGeography data is used.

## Receipts
- Fixer increment 3 final `make check` — exit 0; **1361 passed**, 4171 warnings, 157.35 s. Log: `/home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/fix-increment-3-check.log`. All three fixer increments ended green; no tests skipped or weakened.
- App expectation fix verification: `python -B -m pytest -q tests/test_app_data.py::test_headless_import_and_offline_map_layers` — exit 0; 1 passed, 2 warnings, 0.85 s.
- Final `git diff --check` — exit 0. Bundled route/fallback files total **27623 bytes** (<2 MB); full fixture tree **171705 bytes** (<1 MB). Shared incoming cable/pipeline directories contain no files; shared context/risk outputs were not rebuilt.
- Fixer increment 3 initial `make check` — exit 2; 220 passed then one stale app label expectation failed (`Pipelines [placeholder]` versus the correct real-bundle `Pipelines`), 30.52 s. Updated that exact expected label; assertions remain strict. Original log preserved as `fix-increment-3-check-initial.log` in scratch.
- Fixer increment 2 `make check` — exit 0; **1359 passed**, 4171 warnings, 162.23 s. Log: `/home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/fix-increment-2-check.log`.
- Fixer increment 3 regression before bundle promotion: `python -B -m pytest -q tests/test_context.py -k 'bundled_pipeline_routes or cached_preparation_without'` — exit 1; old pipeline bundle fails expected OSM source IDs (1 failure); tiny cached-response/fallback test passes.
- Offline replay — exit 0, no network calls: `PYTHONPATH=. python /home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/replay_cached_routes.py`. The script creates a fresh scratch directory each time, preserves original requests and raw-cache UTC mtime fetch times, keeps the full power-cable preparation for review, and builds the curated telecom/pipeline inputs offline. Original cache untouched.
- Replay output and visually reviewed quicklook: `/home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/offline-replay-q52kru_2/context/`; receipt `/home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/offline-replay-receipt.json`. Reviewed staged source files promoted into the two bundles. Pipeline source count 15; no pipeline placeholders; Blue Stream and TurkStream both present. One cable placeholder; all three expected telecom names missing.
- Cached OSM SHA256: `4fc3d113763d28fff429a64ff3f829eb1a0fe32396df7d5ce5bc7a532c8b1db8`; actual endpoint `https://maps.mail.ru/osm/tools/overpass/api/interpreter`; OSM base timestamp `2026-11-28T16:35:36Z`; raw-cache fetch time `2026-11-28T16:37:09.193538+00:00`. Collection provenance preserves the original 180 s query, independently of current 45 s fetch configuration.
- Fixer increment 3 focused check: `python -B -m pytest -q tests/test_context.py` — exit 0; **66 passed**, 4.57 s. Offline build checks 15 real pipelines, known source IDs and Blue Stream endpoint/bend geometry, mirror provenance, raw hash, AOI bounds/licences and unchanged cable placeholder vertices.
- Fixer increment 2 regression before fix: `python -B -m pytest -q tests/test_context.py -k memberless` — exit 1; absent/empty members fail (2 failures), populated member missing geometry correctly rejects (1 pass).
- Fixer increment 2 focused check: `python -B -m pytest -q tests/test_context.py` — exit 0, 64 passed in 3.67 s. Test coordinate assertions corrected to compare each vertex because this pytest version rejects nested `approx`; expected coordinates unchanged.
- Fixer increment 1 `make check` — exit 0; **1356 passed**, 4171 warnings, 141.81 s. Log: `/home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/fix-increment-1-check.log`.
- Fixer increment 1 regression before fix: `python -B -m pytest -q tests/test_context.py -k ordered_endpoints` — exit 1, five failures (endpoint list unsupported).
- Fixer increment 1 focused check: `python -B -m pytest -q tests/test_context.py` — exit 0, 61 passed in 3.30 s; transport refusal/HTTP 502/timeout, primary success, exhaustion, answered URL and archived attempts covered.
Previous-pass receipts below are historical; current source coverage and request budgets are described above:

- Increment 3: immutable three-request `--refresh-routes`, combined <2 MB guard, no publish on source errors/conflicting inputs, offline clipping/provenance/coverage and CLI tests implemented. Current placeholders remain explicitly unverified because no complete live OSM response was obtained.
- Increment 3 `python -B -m pytest -q tests/test_context.py` — exit 0; 55 passed, 2.62 s; after the RFS validation refinement, rerun exit 0, 55 passed in 2.58 s.
- Increment 3 `make check` before the final mixed-bundle summary fix — **exit 0; 1350 passed**, 4171 warnings, 131.02 s.
- Increment 3 final mixed-bundle classification fix: `python -B -m pytest -q tests/test_context.py` — exit 0; 56 passed in 2.83 s. Real source counts and separate missing-route placeholder counts are asserted offline.
- Increment 3 final `make check` — **exit 0; 1351 passed**, 4171 warnings, 131.86 s. No tests skipped or weakened. Stopped implementation after this green check; real-route data acceptance remains blocked as documented.
- `git diff --check` — exit 0; all four route/fallback files total 3336 bytes (<2 MB); fixtures total 171060 bytes (<1 MB).
- Increment 2: replaced TeleGeography preparation with EMODnet/OSM selection, metric preference with gap retention, source identity/licences, alias-aware named fallbacks and incomplete-response rejection.
- Increment 2 `python -B -m pytest -q tests/test_context.py -k route` — exit 0; 7 passed, 41 deselected.
- Increment 2 `make check` — **exit 0; 1343 passed**, 4171 warnings, 130.37 s. No tests skipped or weakened.
- Open-source discovery cached under `raw/context/routes-open-discovery/`: fresh EMODnet capabilities, AOI cable/pipeline responses and request URLs. Five cable candidate records clip to no AOI linework; pipeline response has zero records. This establishes no usable EMODnet AOI coverage from the queried layers.
- Overpass primary endpoint returned HTTP 406/502; public Overpass mirrors timed out. No complete OSM response obtained; OSM route absence remains unverified.
- Increment 1: metric route clip/simplify helper, bounded AOI cable candidate selection, owner/RFS/provenance retention and planned-cable exclusion implemented; tiny synthetic fixtures added.
- `.venv/bin/python -B -m pytest -q tests/test_context.py -k 'route_cables or route_metric'` — exit 0; 2 passed, 41 deselected.
- Increment 1 `make check` — **exit 0; 1338 passed**, 4171 warnings, 129.32 s. No tests skipped or weakened.
- `git diff --check` — exit 0. Fixtures total 168837 bytes (<1 MB).
- Historical increment-1 discovery only (superseded; not used by the open-source implementation): public route endpoint: `https://www.submarinecablemap.com/api/v3/cable/cable-geo.json`; details at `/api/v3/cable/<id>.json`. Raw discovery responses are only in `/home/jorobg/Coding/Maris/data/raw/context/routes-discovery/`.
- Historical TeleGeography AOI discovery (not current licensed coverage): KAFOS, Caucasus Cable System, Georgia-Russia, Energy Bridge Cable, Kerch Strait Cable, MedNautilus Submarine System. No expected named cable is missing. Kardesa is also present but marked planned (RFS 2027), excluded by preparation.
- Overpass discovery on its named endpoint failed (HTTP 406/502 and timeout); no complete pipeline response was obtained. Neither TurkStream nor Blue Stream coverage is verified; transport failure is not evidence of missing OSM routes.

## Deviations
- Mechanical out-of-area test edit in `tests/test_app_data.py`: expected pipeline layer label changed from `Pipelines [placeholder]` to `Pipelines`, reflecting the real bundled pipeline source; no app implementation changed and no assertion removed. This failure was discovered by increment 3's full check and is corrected within the same increment.
- Command-center finding 3 **fixed**: replayed the supplied complete cache offline through `prepare_routes`/`routes_bytes` and `build`, then bundled the 15 OSM pipeline features with original provenance. The API supports this replay; no new CLI mode or live requests were needed. Cable placeholder geometry and separate fallback files retained. No shared context/risk outputs overwritten.
- Data nuance: the reply also has one underwater power cable, contrary to the prompt's “no submarine cables” shorthand. It is outside the named telecom targets, so it remains in the full scratch preparation and is explicitly recorded as omitted from the cable bundle. All cable bundle features remain labelled placeholders as requested; pipeline source tags retain uncertainty (`fixme=route` for CPC) and approximation labels.
- Command-center finding 2 **fixed**: relations with absent/empty members are recorded in per-layer `skipped_source_ids` and skipped; valid standalone ways remain, and populated members missing geometry still reject the response. Added one 321-byte synthetic fixture plus fixture documentation.
- Command-center finding 1 **fixed** for routes: primary then mail.ru mirror on transport/HTTP failure, one attempt per endpoint; successful endpoint retained on features and collection, failed attempts archived. Mechanical route-only `config.yaml` change. Optional ignore endpoint change **not-fixed-with-reason**: left outside this route-only pass to avoid changing an unrelated layer's fetch behavior/tests/request budget.

Previous-pass deviations below are historical; the live-retrieval blocker and pipeline-placeholder state were resolved by this fixer pass:

- Mechanical route-only settings changed in config.yaml: removed TeleGeography endpoints; added EMODnet/Overpass layers, limits, expected names and aliases. No requirements or app changes.
- Two tiny synthetic fixtures and fixture documentation added under tests/fixtures/context (total fixture tree 171060 bytes, <1 MB). Original placeholder files copied into separate cables-/pipelines-placeholders.geojson for named fallback selection after a complete refresh.
- Live retrieval could not deliver the required route replacement. Authorized EMODnet layers have no usable AOI linework; Overpass primary returned HTTP 406/502, and public Overpass mirrors timed out. Mirrors are the same authorized OSM/Overpass source; no alternate dataset or paid service was used. Production refresh remains configured to the primary endpoint.
- Current bundles remain the one Balchik–Poti and two pipeline illustrative lines, explicitly marked placeholder with a new failure/unverified-coverage reason. No real source geometry has been bundled. Do not treat passing fixture tests as real-data acceptance.
- No shared context/risk artifacts overwritten; no servers, commits or jobs started. App source line remains a documented follow-up outside scope.
- Stopping under working rule 7: “what a judge or teammate would see differs from the task.” Live real-route acceptance is still unmet despite working refresh code. No fourth increment undertaken.

## Questions
- **Resolved:** user authorizes EMODnet (CC BY 4.0/as published) plus OSM (ODbL), with EMODnet preferred and TeleGeography prohibited. Previous licensing question is closed; permission is not being requested again.
- **Resolved:** command center supplied complete cached EMODnet/OSM responses with original request records; replayed offline and real pipelines bundled. Telecom names are missing from those responses, so cable placeholders remain. No open questions.

## Next
Fixer implementation is complete (3/3 increments); no further increment planned. Command center integrates the changes, adds the EMODnet/OSM app attribution documented in data_sources/README.md (outside this area), then rebuilds static context and regenerates risk plus downstream steps for both official scenes. Preserve any shared incoming researcher inputs deliberately: incoming files override bundles. No shared-output commands below were run by this fixer. Exact next command is the first line below.

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.context --build
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.run --scene S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4 --force risk
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.run --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 --force risk
```

Optional exact replay command (offline, a new scratch directory on each invocation):

```sh
PYTHONPATH=. python /home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/replay_cached_routes.py
```

Optional future live refresh (clean review directory, primary then mirror; not needed for these bundles):

```sh
MARIS_DATA=/home/jorobg/Coding/Maris/.hk/scratch/043-real-routes/review-fixed-live python -m maris.context --refresh-routes --build
```
