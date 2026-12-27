# Shortcuts so nobody has to remember pytest arguments.   Run `make help` to list them.
#
# Variables you can override:   make test PYTHON=python3.12   make unit WORKERS=1
PYTHON  ?= python3
VENV    ?= .venv
PY      := $(VENV)/bin/python
WORKERS ?= auto

.DEFAULT_GOAL := help

.PHONY: help setup test unit contract faults lab mutation catalog report clean

help:            ## show this list
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | column -t -s "$$(printf '\t')"

setup:           ## one-time: create .venv, install dependencies, download the pinned vcsim
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -e ".[test]"
	scripts/install_vcsim.sh

test:            ## everything that runs on the simulator: unit + contract + faults  (the default CI run)
	$(PY) -m pytest -n $(WORKERS)

unit:            ## fast tests, no simulator (about 1 second)
	$(PY) -m pytest tests/unit -n $(WORKERS)

contract:        ## public-API behaviour on the simulator
	$(PY) -m pytest tests/contract -n $(WORKERS)

faults:          ## failure injection: timeouts, dropped connections, permission errors, TLS
	$(PY) -m pytest tests/faults -n $(WORKERS)

lab:             ## contract + lab tests against the REAL lab vCenter (needs .env.lab, see README)
	@test -f .env.lab || { echo "Missing .env.lab - copy .env.lab.example and fill it in"; exit 1; }
	set -a; . ./.env.lab; set +a; $(PY) -m pytest tests/contract tests/lab --target lab -n 2

mutation:        ## break the library on purpose and check the tests notice (about 1 minute)
	$(PY) scripts/mutation_check.py

catalog:         ## regenerate docs/TEST_CATALOG.md (list of every test, by tier)
	$(PY) scripts/generate_catalog.py

report:          ## open the HTML report of the last run in the browser
	$(PY) -c "import webbrowser, pathlib; webbrowser.open(pathlib.Path('reports/report.html').resolve().as_uri())"

clean:           ## delete reports and caches (keeps .venv and .tools)
	rm -rf reports .pytest_cache .coverage htmlcov
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
