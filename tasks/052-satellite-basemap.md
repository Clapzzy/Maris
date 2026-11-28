# 052-satellite-basemap

**Title.** Offline satellite background map for the Black Sea demo, licensed and credited
**Size.** S
**Status.** merged 3f2d90c5
**Area.** scripts/basemap.py (new), docs/data-sources.md, tests/test_basemap*.py
**Secrets.** none

## Goal

The founder's redesign uses a satellite-photo background. The demo laptop may be offline, so we need a licensed satellite basemap cached locally for the Black Sea AOI.

## Acceptance

- Pick the source: prefer Sentinel-2 cloudless by EOX (Copernicus imagery). Record in docs/data-sources.md the exact tile URL, layer/year, licence text and required attribution, citing the provider's licence page. If its licence forbids this use (commercial/competition demo), say so and propose the next option (e.g. Esri World Imagery) with its terms; do not download a source whose terms forbid caching.
- `python scripts/basemap.py fetch --bbox <AOI from config> --zoom 5-11 --out data/basemap/<source>/` caches XYZ tiles (or one MBTiles/PMTiles), polite rate limit, resumable, total size printed before download with a `--dry-run`; stop if over 3 GB.
- A tiny static preview `data/basemap/preview.html` (Leaflet, local tiles) proves the tiles load offline.
- `make check` green (tests use a fake tile server).

## From the build plan

AOI is config.yaml's Black Sea box used by the app.

## Decided by the command center

- The command center runs the real fetch after reading the dry-run size.
- Credit line text must be exact as the licence requires.

## Approach

1. Verify provider terms before any imagery request; record exact source, credit and caching scope.
2. Increment 1: source policy, XYZ planning and conservative offline dry-run size guard; tiny hand-calculated tile fixture; `make check`.
3. Increment 2: polite, resumable, bounded atomic tile fetching; fake-server fixture checks interruptions, errors and resume; `make check`.
4. Increment 3: self-contained local Leaflet preview, provenance and operator instructions; offline asset/CLI fixture checks; `make check`.
5. Leave the real AOI download to the command center with an exact dry-run/fetch command.
6. If provider terms block the authorized demo or require a new service/credential, record evidence and recommendation under Questions and stop.

## Receipts

- Increment 1: `make check` exit 0 — 1490 passed, 5374 warnings, 172.80 s.
- Offline AOI dry-run exit 0 — 5312 tiles; conservative bound 1,392,508,928 bytes; no imagery requests or output writes.
- Increment 2: targeted fake-server tests exit 0 — 24 passed; `make check` exit 0 — 1502 passed, 5374 warnings, 201.04 s. Log: `/home/jorobg/Coding/Maris/.hk/scratch/052-satellite-basemap/increment-2-check.log`.
- Increment 3 targeted tests: exit 0 — 27 passed in 0.47 s. Offline Chromium file preview with external DNS blocked: four synthetic tiles loaded, zero failed; screenshot visually checked. Evidence: scratch `offline-fixture-dom.html`, `offline-fixture.png`, `offline-browser.log`.
- Increment 3: final `make check` exit 0 — 1505 passed, 5374 warnings, 172.21 s. Log: `/home/jorobg/Coding/Maris/.hk/scratch/052-satellite-basemap/increment-3-check.log`. All three increments green; no tests skipped or weakened.
- Shared `/home/jorobg/Coding/Maris/data/basemap/preview.html` and local Leaflet assets prepared; real imagery has not been downloaded. It reports missing tiles until the command center fetches them. Synthetic tiles remain in scratch only.
- Final AOI dry-run: exit 0, 5312 remaining tiles, upper bound 1,392,508,928 bytes; scratch `final-dry-run.json`. `git diff --check`: exit 0.

## Deviations

- Mechanical `config.yaml` addition: basemap zoom range, rate, timeouts and size thresholds, following the shared settings contract.
- Added the required tiny hand-calculated fixture under `tests/fixtures/basemap/cases.json`; no new packages, paid services or credentials.

## Questions

None. EOX 2016 is CC BY 4.0 and permits this embedded commercial/competition basemap. Newer restricted layers are not fetched.

## Next

The command center should review this offline dry-run from the worktree:

```sh
python scripts/basemap.py fetch --bbox 27.4 40.9 41.8 46.7 --zoom 5-11 --out /home/jorobg/Coding/Maris/data/basemap/eox-s2cloudless-2016 --dry-run
```

Then start the real fetch as a job (at least 89 minutes plus transfer/retries; resumable):

```sh
scripts/hk job start satellite-basemap-052 --mem 1G -- /home/jorobg/Coding/Maris/.venv/bin/python /home/jorobg/Coding/Maris-wt/052-satellite-basemap/scripts/basemap.py fetch --bbox 27.4 40.9 41.8 46.7 --zoom 5-11 --out /home/jorobg/Coding/Maris/data/basemap/eox-s2cloudless-2016
```

When `fetch.summary.json` says `complete: true`, open `/home/jorobg/Coding/Maris/data/basemap/preview.html` from disk with networking disconnected and inspect zooms 5–11. Retain the visible EOX credit in the app and pitch media. No job or server was started by this task.
