"""Write the throwaway CI env file. Never run this on a developer machine.

conftest.py requires a .env file before it points pytest at TEST_DATABASE_URL.
GitHub Actions already exports those variables. This only copies the names the
tests read. It does not print the values.
"""

import os

from sqlalchemy.engine import make_url

KEYS = (
    "APP_ENV",
    "APP_SECRET_KEY",
    "POSTGRES_ADMIN_PASSWORD",
    "APP_DB_PASSWORD",
    "DATABASE_URL",
    "DATABASE_ADMIN_URL",
    "TEST_DATABASE_URL",
    "TEST_DATABASE_ADMIN_URL",
    "LLM_PROVIDER",
)
URL_KEYS = (
    "DATABASE_URL",
    "DATABASE_ADMIN_URL",
    "TEST_DATABASE_URL",
    "TEST_DATABASE_ADMIN_URL",
)


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("Refusing to write .env outside GitHub Actions.")
        return 2
    missing = [key for key in KEYS if not os.environ.get(key, "").strip()]
    if missing:
        print("Missing CI settings: " + ", ".join(missing))
        return 2
    for key in URL_KEYS:
        parsed = make_url(os.environ[key])
        if parsed.database != "securerag_test":
            print(f"{key} must name securerag_test, found {parsed.database}.")
            return 2
    lines = [f"{key}={os.environ[key].strip()}" for key in KEYS]
    with open(".env", "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("Wrote .env for securerag_test. Values were not printed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
