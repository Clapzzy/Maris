#!/usr/bin/env bash
# Deferred command-center job; reconstruct scan inputs before the existing A5000 launcher.
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
exec "${PYTHON:-$repo/.venv/bin/python}" - "$repo" "$@" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv.pop(1))
sys.path.insert(0, str(root))
from maris.scan import main

sys.exit(main(['a5000', *sys.argv[1:]]))
PY
