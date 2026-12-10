"""Confirm migrations ran on securerag_test as the admin login.

Reads DATABASE_ADMIN_URL from the process environment only. It does not load
.env, and it does not connect when the database name is anything else.
"""

import os
import re

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main() -> int:
    raw_url = os.environ.get("DATABASE_ADMIN_URL", "").strip()
    if not raw_url:
        print("DATABASE_ADMIN_URL is not set in the process environment.")
        return 2
    parsed = make_url(raw_url)
    if parsed.username != "securerag_admin" or parsed.database != "securerag_test":
        print("Refusing to confirm a database other than securerag_admin on securerag_test.")
        return 2
    engine = create_engine(raw_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            database = connection.execute(text("SELECT current_database()")).scalar_one()
            user = connection.execute(text("SELECT current_user")).scalar_one()
            role = connection.execute(
                text(
                    """
                    SELECT rolsuper, rolbypassrls
                    FROM pg_roles
                    WHERE rolname = 'securerag_app'
                    """
                )
            ).one()
    except Exception as exc:
        message = str(exc)
        if parsed.password:
            message = message.replace(parsed.password, "***")
        message = re.sub(r"://[^@\s]+@", "://", message)
        print(f"{type(exc).__name__}: {message}")
        return 1
    finally:
        engine.dispose()
    print(f"migrated db={database} user={user}")
    print(f"securerag_app superuser={role.rolsuper} bypassrls={role.rolbypassrls}")
    if database != "securerag_test" or user != "securerag_admin":
        return 1
    if role.rolsuper or role.rolbypassrls:
        print("securerag_app would bypass row level security.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
