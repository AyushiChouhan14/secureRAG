"""Create the CI database role and the isolated test database.

GitHub Actions sets GITHUB_ACTIONS=true. The script stops when that variable is
absent so it cannot create roles on a developer's Postgres by accident.
"""

import os
import re

from psycopg import sql as psql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("Refusing to prepare a database outside GitHub Actions.")
        return 2
    bootstrap = os.environ.get("BOOTSTRAP_DATABASE_URL", "").strip()
    password = os.environ.get("APP_DB_PASSWORD", "")
    if not bootstrap or not password:
        print("BOOTSTRAP_DATABASE_URL and APP_DB_PASSWORD are required.")
        return 2
    url = make_url(bootstrap)
    if url.username != "securerag_admin" or url.database != "securerag":
        print("Bootstrap URL must be securerag_admin on the securerag maintenance database.")
        return 2

    engine = create_engine(bootstrap, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    row = None
    try:
        with engine.connect() as connection:
            raw = connection.connection.driver_connection
            exists = connection.execute(text("SELECT 1 FROM pg_roles WHERE rolname = 'securerag_app'")).first()
            if exists is None:
                statement = psql.SQL(
                    "CREATE ROLE securerag_app LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB"
                ).format(psql.Literal(password))
                connection.exec_driver_sql(statement.as_string(raw))
            connection.execute(text("ALTER ROLE securerag_app WITH NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB"))
            connection.execute(text("ALTER ROLE securerag_app SET search_path = public"))
            if connection.execute(text("SELECT 1 FROM pg_database WHERE datname = 'securerag_test'")).first() is None:
                connection.exec_driver_sql("CREATE DATABASE securerag_test OWNER securerag_admin")
            connection.exec_driver_sql("GRANT CONNECT ON DATABASE securerag TO securerag_app")
            connection.exec_driver_sql("GRANT CONNECT ON DATABASE securerag_test TO securerag_app")
            row = connection.execute(
                text(
                    """
                    SELECT rolsuper, rolbypassrls
                    FROM pg_roles
                    WHERE rolname = 'securerag_app'
                    """
                )
            ).one()
    except Exception as exc:
        print(_public(exc, password, url.password or ""))
        return 1
    finally:
        engine.dispose()
    if row is None or row.rolsuper or row.rolbypassrls:
        print("securerag_app would bypass row level security.")
        return 1
    print(f"securerag_app superuser={row.rolsuper} bypassrls={row.rolbypassrls}")
    print("test_database=securerag_test")
    return 0


def _public(exc: BaseException, app_password: str, admin_password: str) -> str:
    message = str(exc).replace(app_password, "***").replace(admin_password, "***")
    message = re.sub(r"://[^@\s]+@", "://", message)
    return f"{type(exc).__name__}: {message}"


if __name__ == "__main__":
    raise SystemExit(main())
