"""Point every test at securerag_test before the application is imported.

The app login and the admin login are different. Tests that cheat and insert
rows use the admin login. Tests of what a user can see use the app login.
"""

import os
from collections.abc import Iterator
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session


def _load_env_file() -> None:
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.exists():
        raise RuntimeError("Copy .env.example to .env and start Postgres with make db-up.")
    for line in env_path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_env_file()
os.environ["APP_ENV"] = "test"
os.environ["APP_SECRET_KEY"] = "test-secret-key-not-for-production-use!!"
os.environ["LLM_PROVIDER"] = "mock_safe"
os.environ["LOGIN_RATE_LIMIT"] = "1000"
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ["DATABASE_ADMIN_URL"] = os.environ["TEST_DATABASE_ADMIN_URL"]

from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.rate_limit import reset_login_rates  # noqa: E402

admin_engine = create_engine(os.environ["DATABASE_ADMIN_URL"], pool_pre_ping=True)

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated() -> None:
    """Apply the schema to the test database once per pytest run."""
    command.upgrade(Config("alembic.ini"), "head")


def truncate_all() -> None:
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                TRUNCATE
                  audit_events,
                  redteam_trials,
                  redteam_campaigns,
                  chat_exchanges,
                  chunks,
                  documents,
                  sessions,
                  users,
                  tenants,
                  app_config
                RESTART IDENTITY CASCADE
                """
            )
        )


@pytest.fixture(autouse=True)
def clean_database() -> Iterator[None]:
    reset_login_rates()
    truncate_all()
    yield


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db() -> Iterator[Session]:
    """A transaction on the app login. The test sets the RLS context itself."""
    session = Session(engine)
    try:
        session.begin()
        yield session
        session.rollback()
    finally:
        session.close()
