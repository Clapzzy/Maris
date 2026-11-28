#!/bin/sh
# Build every file app_thermal.py shows: real constellr samples + one SIMULATED coincident pass.
# Usage: scripts/thermal_demo.sh [SAMPLES_DIR ...]   (MARIS_DATA defaults to ./data)
set -eu
cd "$(dirname "$0")/.."
PY=${PY:-$(if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)}
if [ "$#" -eq 0 ]; then
  set -- CASSINI-BULGARIA_hackathon_constellr-data LSTPRECISION_SBA01_B5Z0Q1H9_20260213T092026Z
fi
for samples in "$@"; do
  [ -d "$samples" ] && "$PY" -m maris.thermal --all "$samples"
done
BACKGROUND=${THERMAL_BACKGROUND:-CASSINI-BULGARIA_hackathon_constellr-data/Bulgaria-Shabla_LSTPRECISION_SBA02_20261108T114605}
SCENARIO=${THERMAL_SCENARIO:-docs/demo/thermal_scenario.geojson}
if [ -n "${THERMAL_S1_SCENE:-}" ]; then
  SOURCE="--scene $THERMAL_S1_SCENE"   # real radar ships from a Maris run (must overlap the background)
else
  SOURCE="--ships $SCENARIO"
fi
# shellcheck disable=SC2086
folder=$("$PY" -m maris.thermal_sim --background "$BACKGROUND" $SOURCE | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["folder"])')
"$PY" -m maris.thermal --input "$folder"
# shellcheck disable=SC2086
"$PY" -m maris.fuse --thermal "$(basename "$folder")" $SOURCE
echo "Done. Run: streamlit run app_thermal.py"
