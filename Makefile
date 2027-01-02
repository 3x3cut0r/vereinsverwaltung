PYTHON ?= python3
BIN := .venv-tools/bin
LOCAL := bash tools/local_compose.sh
.DEFAULT_GOAL := setup

.PHONY: dev dev-demo dev-stop dev-reset reset dev-password test-app test-local-stack test-environments

dev:
	$(LOCAL) up --build --wait --wait-timeout 120
	@printf 'Local DEV: http://127.0.0.1:%s/\n' "$${LOCAL_PORT:-8000}"

dev-demo:
	$(LOCAL) exec web python manage.py import_demo 1 --local-accounts --extended

dev-stop:
	$(LOCAL) down

dev-reset:
	$(LOCAL) exec -T web python manage.py seed_local --reset

reset:
	$(LOCAL) exec web python manage.py reset_local

dev-password:
	$(LOCAL) exec web python manage.py demo_accounts --reset-password

test-app:
	$(LOCAL) exec -T web python manage.py check
	$(LOCAL) exec -T web python manage.py makemigrations --check --dry-run
	$(LOCAL) exec -T web python manage.py migrate --check
	$(LOCAL) exec -T web python -m mypy manage.py config sandbox app_tests
	$(LOCAL) exec -T web python -m pytest -o cache_dir=/tmp/pytest

test-local-stack:
	bash tools/test_local_stack.sh

test-environments:
	$(BIN)/python tools/test_environments.py

.PHONY: setup tools check check-repo lint test docs format

setup: tools
	$(BIN)/pre-commit install

tools:
	$(PYTHON) -m venv .venv-tools
	$(BIN)/python -m pip install --disable-pip-version-check -r requirements-dev.txt

check: check-repo test-environments test-local-stack

check-repo: lint test docs

lint:
	$(BIN)/pre-commit validate-config
	$(BIN)/pre-commit run --all-files --hook-stage manual
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .
	$(BIN)/mypy

test:
	$(BIN)/python -m tools.run_tests

docs:
	$(BIN)/zensical build --clean --strict

format:
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .
