# 021-scene-ids

**Title.** One canonical scene id across all modules; Sentinel Hub 429 back-off
**Size.** S
**Status.** merged 999e58cd
**Area.** maris/scene_id.py (new), and the call sites in maris/scenes.py, fetch_s1.py, grd.py, preprocess.py, detect.py, ais_lookup.py; tests/test_scene_id.py
**Secrets.** none

## Goal

Found live tonight: grd.py and fetch_s1.py write `runs/<product>.SAFE/`, while preprocess refuses ids ending in `.SAFE`. Modules must agree, or the pipeline breaks at every hand-off.

## Acceptance

- `maris/scene_id.py`: `canonical(name)` strips a trailing `.SAFE` and whitespace and validates the Sentinel-1 product pattern; `run_dir(name)` = `$MARIS_DATA/runs/<canonical>/`. Every module above accepts either spelling on the CLI and uses only `run_dir`.
- A one-time migration in `python -m maris.scene_id --migrate`: for each `runs/<x>.SAFE` directory, move its files into `runs/<x>/` (a symlink `runs/<x>` -> `<x>.SAFE` may already exist: replace the link with the real directory; never delete data files); report what moved.
- fetch_s1: on HTTP 429, wait (Retry-After header if present, else 30 s, doubling to 240 s) and retry the same tile up to 6 times; cached tiles are never re-requested. fetch_s1 also refuses (before any request) a bbox covering under 10% of the scene footprint from scenes.json, printing the coverage.
- Live failures to fix (28 Nov 00:20, from the command center's runs):
  - `preprocess --scene S1C_..._BA35` (fetched by fetch_s1) fails "sigma0.tif scene_id disagrees with requested scene": the GeoTIFF tag holds the `.SAFE` name. Writers store `canonical()`; readers compare `canonical()` of both.
  - `preprocess --scene S1D_..._0FF7` (written by grd.py) fails "sigma0.tif acquisition_time disagrees with requested scene": grd.py stores the annotation time with microseconds (`2026-11-24T04:04:37.406696Z`). Define one rule: compare times as datetimes, and accept a sigma0 acquisition time anywhere inside the product's start..stop interval (parsed from the product name).
  - Every CLI that needs `MARIS_DATA` defaults it to `<repo>/data` when unset, printing the path it uses, instead of failing.
- After the fix, the command center reruns both commands; they must pass preprocess and detect.
- Tests for canonical/run_dir, the migration on a temp tree with a symlink, the 429 retry with a fake server, and the footprint refusal.

## Approach
1. Increment 1: merge current main without committing; preserve task-004 thermal-noise calibration and canonical GRD paths/tags. Run `make check`.
2. Read task-021 review/inspection findings newest first if present; none exist at fixer start.
3. Increment 2: main adds GFW; prove its CLI uses/prints the shared default data root using the tiny scene recipe, fix its data-root call mechanically, run `make check`.
4. Increment 3 only if another blocker/major needs a separate fix; first prove a failing regression, then run `make check`.
5. Record every finding, test failure/pass, merge limitation and exact command-center follow-up. No live data writes or commits.

## Receipts
- Fixer increment 1: ordinary `git merge --no-commit main` → exit 128:
  original Git worktree metadata is read-only (`ORIG_HEAD.lock`). Repeated in
  writable scratch metadata → exit 1, the two expected GRD tag conflicts.
- Before resolving those tags canonically: `python -B -m pytest -q
  tests/test_scene_id.py -k grd_merge` → exit 1, 2 failed. Both main-side writers
  kept `.SAFE`; the new 64×64 fixture also checks noise subtraction gives 24
  at (0,0), and both calibrated/warped tags pass downstream identity/time checks.
- Fixer increment 1 after resolution: `make check` → exit 0; 450 passed
  (16.79 s). Main's thermal-noise implementation is unchanged; diff against main
  contains only the canonical scene identity/path/default-data changes.
- Fixer increment 2 regression: `python -B -m pytest -q tests/test_scene_id.py
  -k 'cli_data_root_fallbacks and gfw'` → exit 1, 1 failed before the helper call.
- Fixer increment 2: `make check` → exit 0; 451 passed (16.25 s).
- Scratch probe of the metadata-finalization merge → exit 0; no commit.
- Final helper `--verify-only` → exit 0. Full helper execution against isolated
  metadata → exit 0: exact resolved tree/merge parent; HEAD and files unchanged.
- AST comparison of main/local Calibration, Noise, components and calibration/warp
  functions → exit 0, identical except canonical identity tags. Both ordinary and
  scratch-index `git diff --check` → exit 0. Fixtures total 66,235 bytes.
- Helper verification initially refused because main advanced during the fixer;
  pinned the merge to main at start (`900f928`) and require it remain an ancestor
  of current main. This avoids chasing unrelated handover/task-note updates.
- Increment 1: `make check` → exit 0; 352 passed (13.97 s). Canonical paths,
  collision-safe symlink migration, fractional/offset UTC timestamps, both legacy
  metadata formats through preprocess/detect, and main's GRD noise tests pass.
- Increment 2: `PYTEST_ADDOPTS=--disable-warnings make check` → exit 0;
  388 passed (14.28 s). All CLI fallbacks, Retry-After seconds/HTTP-date,
  six-retry exhaustion, immutable cache reuse, and 0/5/10/50/100% coverage pass.
- Targeted regression checks → exit 0; 214 passed (8.59 s). An earlier targeted
  check exposed a budget test without a footprint (exit 1); supplied a synthetic
  footprint so it still tests the request budget. The existing 429 cache-failure
  test now mocks sleep and verifies all six delays instead of waiting in real time.
- `git diff --check` → exit 0. Fixtures total 54 KB, below the 1 MB limit.

## Deviations
- Finding FIXED: merge conflicts in both GRD metadata writers. Preserved
  task-004 calibration/noise code from main (including 69222ae); canonical tags
  are layered on top. Regression covers calibrated and warped output separately.
- Finding FIXED: newly merged GFW CLI bypassed shared `data_root()` and did not
  print its default path. Mechanical import/call change in `maris/gfw.py`, outside
  the listed area, fulfills the explicit every-CLI fallback acceptance.
- Finding NOT-FIXED-WITH-REASON: original branch/index cannot record the merge
  because `/home/jorobg/Coding/Maris/.git/worktrees/021-scene-ids` is read-only.
  The actual three-way merge and conflict resolution used writable metadata at
  `/home/jorobg/Coding/Maris/.hk/scratch/021-scene-ids/fixer-merge.git`.
  Integrated main files are in this worktree. The helper under Next verifies
  their hashes and records/stages exactly that resolved tree in the original
  repository; it never commits. Its metadata-only merge preserves these files.
- No task-021 review/inspection file exists, so there are no supplied findings
  to classify. Main's separate task-003 inspection is outside this fixer scope.
- All other changed/new files are the ordinary main merge (GFW implementation,
  fixtures/tests, config, task notes, handover docs and command-center docs).
- Mechanical shared-data default imports/call sites in `ais_logger.py`,
  `app_data.py`, `context.py`, `landmask.py`, and `match.py` satisfy the explicit
  every-CLI fallback acceptance; their processing behavior is unchanged.
- Added retry/coverage policy keys to `config.yaml`. Updated existing tests and
  the fetch fixture's explicitly synthetic footprint for the new contract.
- Reconciled `grd.py` with main's merged task-004 thermal-noise implementation;
  brought its existing tests and three small noise fixture/documentation files
  along unchanged, then adjusted only scene spelling/path expectations.
- No dependency additions, external requests, live-data writes, commits or jobs.

## Questions
Integration blocker: the original Git metadata is read-only in this session.
Recommended answer: command center runs the helper below from its writable
session to finalize the prepared merge, then uses hk for any commit. No product
questions; live data has not been migrated or rerun.

## Next
Command center first finalizes the reviewed merge in the original Git metadata:

```bash
python /home/jorobg/Coding/Maris/.hk/scratch/021-scene-ids/finalize_merge.py
```

The helper checks the branch/head/main history and every changed file against this
reviewed snapshot, creates the merge state without touching these files, stages
only the listed merge/fix paths, and verifies the exact resolved tree hash.
It uses `--strategy=ours` solely to retain the already completed three-way merge
in the working tree; staged contents must match the real scratch merge exactly.
It does not commit or run data jobs. Then command center runs `make check` and
commits through hk. This merges main as observed at fixer start (`900f928`);
main has since advanced with handover documentation/task notes. The helper
accepts those descendant updates, but refuses changed files, HEAD or rewritten
main history; review such changes before refreshing the prepared merge.

Command center, from the integrated worktree, run the migration once:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.scene_id --migrate
```

Then start the two whole-scene validation jobs (not run in this session):

```bash
scripts/hk job start 021-ba35-pipeline -- bash -c 'python -m maris.preprocess --scene S1C_IW_GRDH_1SDV_20261124T155932_20261124T155957_010481_014F2A_BA35 && python -m maris.detect --scene S1C_IW_GRDH_1SDV_20261124T155932_20261124T155957_010481_014F2A_BA35'
scripts/hk job start 021-0ff7-pipeline -- bash -c 'python -m maris.preprocess --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7 && python -m maris.detect --scene S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7'
```

Read-only inspection confirmed both canonical directories currently alias their
`.SAFE` directory. Migration fixtures cover exactly this layout. If a real file
collision is reported, preserve both files and resolve provenance before retrying.
