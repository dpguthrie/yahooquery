.PHONY: install_dev install lint typecheck test test_cov test_with_warnings sync-client sync-screens docs

install_dev:
	uv sync --locked --all-extras

install:
	uv sync --locked

lint:
	uv run --locked --all-extras ruff check
	uv run --locked --all-extras ruff format --check

typecheck:
	uv run --locked --all-extras mypy --check-untyped-defs --ignore-missing-imports yahooquery

test: lint
	uv run --locked --all-extras pytest

test_cov:
	uv run --locked --all-extras pytest --cov=yahooquery --cov-report=xml

test_with_warnings:
	uv run --locked --all-extras pytest -W error

sync-client:
	uv run --locked --extra dev python tools/generate_client.py

sync-screens:
	uv run --locked --extra dev python tools/generate_screens.py

docs:
	uv run --locked --extra dev --isolated --python 3.12 python docs/build.py
