# Setup

Two ways to get a local database. Both end with the same API and the same website. Do not paste passwords, secret keys, hashes, or cookies into a terminal log or into a chat.

`.env` is gitignored. `.env.example` is the template.

## Two database URLs

| Variable | Login | Database | Used for |
| --- | --- | --- | --- |
| `DATABASE_URL` | `securerag_app` | `securerag` | The API. Row level security applies. |
| `DATABASE_ADMIN_URL` | `securerag_admin` | `securerag` | Alembic migrations and `make seed` only. This login is a superuser in the Docker setup and skips RLS. |
| `TEST_DATABASE_URL` | `securerag_app` | `securerag_test` | pytest |
| `TEST_DATABASE_ADMIN_URL` | `securerag_admin` | `securerag_test` | The migrations pytest applies |
| `EVAL_DATABASE_URL` | `securerag_app` | `securerag_eval` or `securerag_test` | `experiments/retrieval_eval.py` only |

Environment variables win over `.env`. `pydantic-settings` and the seed loader both work that way. If a shell still has `APP_SECRET_KEY` or `DATABASE_URL` exported, editing the file does not change the running process. Check without printing the secret:

```bash
python -c "import os; print('APP_SECRET_KEY set:', bool(os.environ.get('APP_SECRET_KEY'))); print('DATABASE_URL set:', bool(os.environ.get('DATABASE_URL')))"
```

Unset a stale value with `unset APP_SECRET_KEY` or `unset DATABASE_URL`, then start the API again.

## Shared steps

Install Python 3.12 and, for the website, Node.js 22.

```bash
cp .env.example .env
```

Generate a signing key and put it in `.env` as `APP_SECRET_KEY`. Do not print the key afterward.

```bash
python3.12 -c "import secrets; print(secrets.token_urlsafe(48))"
```

The app refuses to start when the key is shorter than 32 characters or starts with `change_me`.

Replace all seven `SEED_PASSWORD_*` values. Each one must be 10 to 72 bytes and must not start with `change_me`. The names are `SEED_PASSWORD_AISHA`, `SEED_PASSWORD_RAHUL`, `SEED_PASSWORD_FIONA`, `SEED_PASSWORD_ALEX`, `SEED_PASSWORD_HELENA`, `SEED_PASSWORD_GARY`, and `SEED_PASSWORD_SAM`.

`POSTGRES_ADMIN_PASSWORD` and `APP_DB_PASSWORD` must match the passwords inside the database URLs. The Docker init script rejects spaces and single quotes in those passwords.

```bash
make setup
```

`make setup` creates `.venv` with Python 3.12, installs `requirements.txt` and `requirements-dev.txt`, and copies `.env.example` only when `.env` is missing.

## Option A: Docker PostgreSQL and pgvector

Prerequisites: Docker, and the shared steps above.

`docker-compose.yml` uses `pgvector/pgvector:1.0.0-pg17`. The bootstrap user is `securerag_admin`. The first time the volume is created, `db/init/01-app-role.sh` creates `securerag_app` (`NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB`) and the empty database `securerag_test`. Init scripts do not run again for an existing volume.

```bash
make db-up
make migrate
make seed
make dev
```

`make db-up` runs `docker compose --env-file .env up -d --wait` and waits for `pg_isready`. `make migrate` runs `alembic upgrade head` with `DATABASE_ADMIN_URL`. `make seed` runs `scripts/seed.py`, which also uses the admin URL. `make dev` serves the API at `http://127.0.0.1:8000` with one worker.

Website, in a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Vite listens on `http://127.0.0.1:5173` and proxies `/api` to `http://127.0.0.1:8000`.

Check the API:

```bash
curl --silent http://127.0.0.1:8000/api/health
```

A healthy process returns `{"status":"ok"}`.

Sign in at `http://127.0.0.1:5173/login`. Use one of the emails in the README and the matching `SEED_PASSWORD_*` value. Alex (`alex@acme.harborline.test`) is an Acme engineering admin. That admin flag does not show the HR or finance documents.

A read-only inventory, with no login and no password output:

```bash
./scripts/demo_walkthrough.sh
```

### macOS and two servers on port 5432

Homebrew Postgres often listens on `127.0.0.1:5432` only. Docker often listens on IPv6 port 5432. `localhost` can resolve to `::1` and reach Docker, while `127.0.0.1` reaches Homebrew. The URLs in `.env.example` use `localhost`.

See who is listening:

```bash
lsof -nP -iTCP:5432 -sTCP:LISTEN
```

See which server a URL reached. This prints the database name and server address, not the password. Use the admin URL only for this identification query, and do not echo the URL.

```bash
.venv/bin/python - <<'PY'
import os
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

for line in Path(".env").read_text().splitlines():
    if line.startswith("DATABASE_ADMIN_URL="):
        os.environ["DATABASE_ADMIN_URL"] = line.split("=", 1)[1].strip()
url = make_url(os.environ["DATABASE_ADMIN_URL"])
engine = create_engine(url.render_as_string(hide_password=False))
with engine.connect() as connection:
    print("db", connection.execute(text("SELECT current_database()")).scalar_one())
    print("server", connection.execute(text("SELECT inet_server_addr()::text")).scalar_one())
    print("version", connection.execute(text("SHOW server_version")).scalar_one())
PY
```

A Docker container from this compose file reports a `172.x` address. If the API and `make seed` use different hosts, login will not see the seeded users. Point both URLs at the same host.

### Troubleshooting

- `Set APP_SECRET_KEY to a random string of at least 32 characters` — the process environment still has a placeholder, or `.env` does. Unset the variable or replace the file value, then start again.
- `DATABASE_URL must be securerag_app` — the runtime URL is a superuser, has `BYPASSRLS`, or owns `chunks`.
- `Invalid email or password` after a successful seed — the API is often on `securerag_test` because `DATABASE_URL` is exported, or it is on a different Postgres than the one `make seed` wrote. Compare database name and `inet_server_addr()` for both URLs. Do not reset the password to debug this.
- Seed prints `already present` and leaves the old password in place. It does not update `password_hash`.
- Health returns `{"status":"down"}` — the API is up and the database connection failed.
- The website shows a proxy error — the API is not listening on `127.0.0.1:8000`.
- `make db-up` says a password variable is missing — `POSTGRES_ADMIN_PASSWORD` and `APP_DB_PASSWORD` must be set in `.env`. Compose reads that file with `--env-file`.
- Changing `APP_DB_PASSWORD` after the volume exists does not change the role. The init script runs once. Recreate the volume only when you mean to delete local data.

## Option B: Native PostgreSQL

Use PostgreSQL 17 and the `vector` extension (pgvector). The Docker image pins `pgvector/pgvector:1.0.0-pg17`. Other major versions are not what this repository is written against.

Install the server and pgvector with the packages your OS provides, then connect as a superuser that is allowed to create roles, databases, and extensions. The session below calls that login `$SUPERUSER`. It is not the login the API should use.

```bash
psql -U "$SUPERUSER" -d postgres
```

```sql
CREATE ROLE securerag_admin LOGIN SUPERUSER PASSWORD 'choose-an-admin-password';
CREATE ROLE securerag_app LOGIN PASSWORD 'choose-an-app-password'
  NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB;
ALTER ROLE securerag_app SET search_path = public;

CREATE DATABASE securerag OWNER securerag_admin;
CREATE DATABASE securerag_test OWNER securerag_admin;
CREATE DATABASE securerag_eval OWNER securerag_admin;

GRANT CONNECT ON DATABASE securerag TO securerag_app;
GRANT CONNECT ON DATABASE securerag_test TO securerag_app;
GRANT CONNECT ON DATABASE securerag_eval TO securerag_app;
```

Put those passwords only in `.env`. Use `localhost` or `127.0.0.1` consistently with the listener you saw in `lsof`.

```text
DATABASE_URL=postgresql+psycopg://securerag_app:<app-password>@127.0.0.1:5432/securerag
DATABASE_ADMIN_URL=postgresql+psycopg://securerag_admin:<admin-password>@127.0.0.1:5432/securerag
TEST_DATABASE_URL=postgresql+psycopg://securerag_app:<app-password>@127.0.0.1:5432/securerag_test
TEST_DATABASE_ADMIN_URL=postgresql+psycopg://securerag_admin:<admin-password>@127.0.0.1:5432/securerag_test
EVAL_DATABASE_URL=postgresql+psycopg://securerag_app:<app-password>@127.0.0.1:5432/securerag_eval
```

`securerag_admin` is a superuser so migrations can create the `vector` extension and so seed can insert the first tenant. Do not put that URL in `DATABASE_URL`. The API checks the runtime login on startup and exits when it can skip RLS.

There is no Docker volume, so skip `make db-up`.

```bash
make migrate
make seed
make dev
```

Install and start the website the same way as Option A. `curl --silent http://127.0.0.1:8000/api/health` should return `{"status":"ok"}`. Then run `./scripts/demo_walkthrough.sh`.

Confirm the extension and the app role. Connect with the admin URL, and do not print it.

```sql
SELECT extname FROM pg_extension WHERE extname = 'vector';
SELECT rolname, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname = 'securerag_app';
```

`rolsuper` and `rolbypassrls` must both be false. Further RLS checks are in [SECURITY_VERIFICATION.md](SECURITY_VERIFICATION.md).

## Tests

```bash
make test
make lint
```

pytest loads `.env`, then replaces `DATABASE_URL` and `DATABASE_ADMIN_URL` with the `TEST_*` URLs. Those URLs must name `securerag_test`.

Frontend:

```bash
cd frontend
npm ci
npm run typecheck
npm run lint
npm run build
```

`frontend/.npmrc` sets `legacy-peer-deps=true` so `npm ci` matches the lockfile. The `typescript` package is the TypeScript 6 API used by ESLint. `@typescript/native` provides the TypeScript 7 compiler. `npm run typecheck` and the build use the `tsc` script in `frontend/package.json`.

## Demo walkthrough

```bash
./scripts/demo_walkthrough.sh
```

Exit 0 means health, the seven users, the five documents, the unauthenticated API, and the website all matched. Exit 1 means a check failed. Exit 2 means `.env`, the virtualenv, or curl is missing, or the admin URL is not the local `securerag` database. The script prints the next browser steps. It does not submit the login form.
