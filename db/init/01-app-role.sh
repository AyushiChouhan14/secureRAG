#!/bin/sh
# Runs once, inside the database container, the first time the volume is created.
# Creates the low-privilege app login and an empty test database.
# Alembic migrations create the tables, grants, and row level security policies.
set -eu

if [ -z "${APP_DB_PASSWORD:-}" ]; then
  echo "APP_DB_PASSWORD is required" >&2
  exit 1
fi

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$APP_DB_PASSWORD" <<'SQL'
SELECT format(
  'CREATE ROLE securerag_app LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB',
  :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'securerag_app')
\gexec

ALTER ROLE securerag_app SET search_path = public;

SELECT 'CREATE DATABASE securerag_test OWNER securerag_admin'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'securerag_test')
\gexec

GRANT CONNECT ON DATABASE securerag TO securerag_app;
GRANT CONNECT ON DATABASE securerag_test TO securerag_app;
SQL
