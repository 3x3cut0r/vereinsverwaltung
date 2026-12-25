PYTHON ?= python3
BIN := .venv-tools/bin

.PHONY: setup tools check lint test docs format

setup: tools
	$(BIN)/pre-commit install

tools:
	$(PYTHON) -m venv .venv-tools
	$(BIN)/python -m pip install --disable-pip-version-check -r requirements-dev.txt

check: lint test docs

lint:
	$(BIN)/pre-commit validate-config
	$(BIN)/pre-commit run --all-files --hook-stage manual
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .
	$(BIN)/mypy

test:
	$(BIN)/python -m unittest discover -s tests -v

docs:
	$(BIN)/zensical build --clean --strict

format:
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .
