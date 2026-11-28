PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

check:
	$(PY) -B -m compileall -q scripts $(wildcard maris)
	@if [ -d tests ] && ls tests/test_*.py >/dev/null 2>&1; then $(PY) -B -m pytest -q -x tests; else echo "no tests yet"; fi

thermal-demo:
	PY=$(PY) sh scripts/thermal_demo.sh

.PHONY: check thermal-demo
