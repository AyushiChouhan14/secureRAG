# python3 on this machine may be 3.14. 3.12 is the version this project is tested with.
PYTHON ?= python3.12
VENV ?= .venv
BIN := $(VENV)/bin

.PHONY: setup db-up migrate seed dev test lint

# Create the virtualenv, install pinned packages, and copy .env.example if needed.
setup:
	@$(PYTHON) -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' \
		|| (echo "Python 3.11 or newer is required" && exit 1)
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install --upgrade pip
	$(BIN)/pip install -r requirements.txt -r requirements-dev.txt
	@if [ ! -f .env ]; then \
		cp .env.example .env; \
		echo "Created .env from .env.example. Replace the change_me values before db-up."; \
	fi

# Start Postgres in the background and wait until the health check passes.
db-up:
	docker compose --env-file .env up -d --wait

migrate:
	$(BIN)/alembic upgrade head

seed:
	$(BIN)/python scripts/seed.py

# One worker: the login rate limiter lives in this process.
dev:
	$(BIN)/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

test:
	$(BIN)/pytest

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .
