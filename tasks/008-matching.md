# 008-matching

**Title.** Match radar ships to AIS: matched, dark, AIS-only small, suspected spoofing
**Size.** S
**Status.** ready (scipy installed)
**Area.** maris/match.py, config.yaml (match keys), tests/test_match.py, tests/fixtures/match/
**Secrets.** none

## Goal

The heart of the story: which ships are on radar but silent, and which AIS signals point at empty sea.

## Acceptance

- `python -m maris.match --scene <scene>` reads `detect.geojson`, `ais_at_scene.parquet` (task 007) and `$MARIS_DATA/context/{ports,ignore}.geojson` if present.
- One-to-one pairing with the Hungarian algorithm (scipy `linear_sum_assignment`) on great-circle distance; a pair is accepted only within 2 km (config).
- Categories, from the build plan: **matched**; **dark** = radar ship with no AIS within 2 km, not within 1 km of a port, not within an ignore-list radius; **ais_only_small** = AIS ship with no radar match and AIS length under 25 m (or unknown length; record which); **suspected_spoofing** = AIS ship over 50 m long with no radar match and an unmatched radar ship within 20 km. Other unmatched AIS ships = **ais_only**. Ignored and port detections keep their own category.
- Writes `match.geojson` (radar ships and unmatched AIS ships, category, mmsi, distance_m, nearest unmatched radar ship for spoofing), `match.summary.json` (count per category) and `match.png` (colours per category).
- Tests: hand-placed fixtures for each category, including two ships competing for one AIS position (Hungarian must pick the closer pairing overall) and a pair at 2.1 km (unmatched).

## Approach

1. Implement configurable great-circle Hungarian pairing and category rules in `maris/match.py`.
2. Add hand-placed fixtures for every category, global competition, the 2.1 km rejection and length boundaries; run `make check` (increment 1).
3. Add the scene CLI, validate detect/AIS provenance, read optional port/ignore context and publish GeoJSON, summary and coloured PNG without overwrites.
4. Exercise the real task-007 Parquet schema, empty/missing-context scenes, provenance failures, configuration and overwrite protection; run `make check` (increment 2).
5. Pin scipy in `requirements.txt` as the mechanical dependency deviation; use no external data or services.

## Receipts

- `python -c 'import sys; print(sys.executable); import scipy; print(scipy.__version__)'` — exit 1: `ModuleNotFoundError: No module named 'scipy'`; interpreter is the shared `/home/jorobg/Coding/Maris/.venv/bin/python`.
- Checked local pip wheel/HTTP caches and standard system package locations: no scipy wheel or installation found.
- `python -m pip install --no-index scipy` — exit 1: no matching distribution available offline.
- No increments completed; `make check` has not run. No implementation or shared data changed; no network requests made.

## Deviations

- None implemented. A scipy pin in `requirements.txt` will be needed as a mechanical dependency edit once the package is available.

## Questions

- May this task access `pypi.org` and `files.pythonhosted.org` solely to install scipy into the shared `.venv`, with a budget of 5 HTTP requests and no dependency downloads? Recommended: yes; use `--no-deps --only-binary=:all:`, then pin the installed version in `requirements.txt`. Alternatively, have the command center supply a compatible scipy wheel locally. AGENTS.md rule 13 permits only hosts named by the task; this task names none. Rule 7 requires recording the question and stopping when an unavailable external service is needed. The acceptance criterion explicitly requires scipy's `linear_sum_assignment`, so a replacement algorithm would change the task.

## Next

- After host authorization, run `python -m pip install --no-deps --only-binary=:all: scipy`, pin its resolved version, then resume Approach step 1. If a wheel is supplied instead, install that local wheel with `--no-index --no-deps` and resume.
- Two increments remain. Run `make check` after each; stop when increment 2 is green.
