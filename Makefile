PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
# Node Playwright lives in the main checkout (npm install); worktrees reuse it.
export MARIS_PLAYWRIGHT ?= $(abspath $(shell git rev-parse --path-format=absolute --git-common-dir)/../node_modules/playwright)

check:
	$(PY) -B -m compileall -q scripts $(wildcard maris)
	@if [ -d tests ] && ls tests/test_*.py >/dev/null 2>&1; then $(PY) -B -m pytest -q -x tests; else echo "no tests yet"; fi

.PHONY: check
