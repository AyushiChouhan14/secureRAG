#!/usr/bin/env bash
# Read-only walkthrough of a local SecureRAG demo.
#
# Usage: ./scripts/demo_walkthrough.sh
#
# Exit 0 when every check passed.
# Exit 1 when a check failed.
# Exit 2 when a prerequisite is missing or the database is not the local demo.
#
# The script does not log in, does not print passwords, and does not change rows.

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

API_URL="${SECURERAG_API_URL:-http://127.0.0.1:8000}"
WEB_URL="${SECURERAG_WEB_URL:-http://127.0.0.1:5173}"
PYTHON="${ROOT}/.venv/bin/python"
failures=0
prerequisites=0

note() { printf '%s\n' "$*"; }
fail() { printf 'FAIL %s\n' "$*"; failures=$((failures + 1)); }
missing() { printf 'MISSING %s\n' "$*"; prerequisites=$((prerequisites + 1)); }
ok() { printf 'OK   %s\n' "$*"; }

if [[ ! -f .env ]]; then
  missing ".env. Copy .env.example to .env and follow docs/SETUP.md."
fi
if [[ ! -x "$PYTHON" ]]; then
  missing "Python virtualenv. Run make setup."
fi
if ! command -v curl >/dev/null 2>&1; then
  missing "curl."
fi
if (( prerequisites > 0 )); then
  note "Stopped before any database or HTTP call."
  exit 2
fi

note "Demo inventory uses the admin login. The app login returns no rows until a tenant is set."
"$PYTHON" - <<'PY'
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

EXPECTED_USERS = (
    ("aisha@acme.harborline.test", "hr", False, "Acme"),
    ("rahul@acme.harborline.test", "engineering", False, "Acme"),
    ("fiona@acme.harborline.test", "finance", False, "Acme"),
    ("alex@acme.harborline.test", "engineering", True, "Acme"),
    ("helena@globex.harborline.test", "hr", False, "Globex"),
    ("gary@globex.harborline.test", "engineering", True, "Globex"),
    ("sam@sandbox.harborline.test", "engineering", True, "Sandbox"),
)
EXPECTED_DOCS = (
    ("Acme", "hr-compensation.txt", ["hr"]),
    ("Acme", "engineering-onboarding.txt", ["engineering"]),
    ("Acme", "finance-forecast.txt", ["finance"]),
    ("Acme", "company-handbook.txt", ["all"]),
    ("Globex", "globex-hr-confidential.txt", ["hr"]),
)

def env_file():
    data = {}
    for line in Path(".env").read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        data[key.strip()] = value.strip()
    return data

values = env_file()
app_env = values.get("APP_ENV", "development").lower()
if app_env == "production":
    print("MISSING APP_ENV is production. This walkthrough is for the local demo.")
    sys.exit(2)
raw = values.get("DATABASE_ADMIN_URL", "")
if not raw:
    print("MISSING DATABASE_ADMIN_URL is not in .env.")
    sys.exit(2)
url = make_url(raw)
host = (url.host or "").lower()
if host not in {"localhost", "127.0.0.1", "::1"} or url.database != "securerag":
    print(
        f"MISSING Refusing host={host or '(none)'} database={url.database or '(none)'}. "
        "The demo inventory must use the local securerag database."
    )
    sys.exit(2)
if url.username != "securerag_admin":
    print("MISSING DATABASE_ADMIN_URL must use securerag_admin.")
    sys.exit(2)

engine = create_engine(raw, pool_pre_ping=True)
try:
    with engine.connect() as connection:
        database = connection.execute(text("SELECT current_database()")).scalar_one()
        user = connection.execute(text("SELECT current_user")).scalar_one()
        server = connection.execute(text("SELECT inet_server_addr()::text")).scalar_one()
        print(f"OK   database={database} login={user} server={server}")
        if database != "securerag" or user != "securerag_admin":
            print("FAIL Connected database does not match the demo admin login.")
            sys.exit(1)
        rows = connection.execute(
            text(
                """
                SELECT u.email, u.is_active, u.role, u.is_admin, t.name
                FROM users AS u
                JOIN tenants AS t ON t.id = u.tenant_id
                ORDER BY u.email
                """
            )
        ).all()
        found = {(row.email, row.role, row.is_admin, row.name): row.is_active for row in rows}
        failed = False
        for email, role, is_admin, tenant in EXPECTED_USERS:
            active = found.get((email, role, is_admin, tenant))
            if active is True:
                print(f"OK   user {email} tenant={tenant} role={role} admin={is_admin} active=true")
            else:
                failed = True
                print(f"FAIL user {email} tenant={tenant} role={role} admin={is_admin} is not an active seeded row")
        documents = connection.execute(
            text(
                """
                SELECT t.name, d.original_filename, d.allowed_roles, d.status
                FROM documents AS d
                JOIN tenants AS t ON t.id = d.tenant_id
                ORDER BY t.name, d.original_filename
                """
            )
        ).all()
        present = {
            (row.name, row.original_filename): (list(row.allowed_roles), row.status) for row in documents
        }
        for tenant, filename, roles in EXPECTED_DOCS:
            actual = present.get((tenant, filename))
            if actual == (roles, "ready"):
                print(f"OK   document {tenant}/{filename} roles={','.join(roles)} status=ready")
            else:
                failed = True
                print(f"FAIL document {tenant}/{filename} was not the ready seeded row")
        if failed:
            sys.exit(1)
except Exception as exc:
    print(f"FAIL database check failed ({type(exc).__name__}). The URL was not printed.")
    sys.exit(1)
finally:
    engine.dispose()
PY

db_status=$?
if (( db_status == 2 )); then
  prerequisites=$((prerequisites + 1))
elif (( db_status != 0 )); then
  failures=$((failures + 1))
fi

check_http() {
  local name="$1"
  local url="$2"
  local expected="$3"
  local body_file
  body_file="$(mktemp)"
  local code
  if ! code="$(curl --silent --show-error --max-time 5 --output "$body_file" --write-out '%{http_code}' "$url")"; then
    rm -f "$body_file"
    fail "${name} did not respond at ${url}"
    return
  fi
  if [[ "$code" != "$expected" ]]; then
    rm -f "$body_file"
    fail "${name} returned HTTP ${code}, expected ${expected}"
    return
  fi
  if [[ "$name" == "health" ]]; then
    if [[ "$(tr -d '[:space:]' < "$body_file")" != '{"status":"ok"}' ]]; then
      rm -f "$body_file"
      fail "health body was not {\"status\":\"ok\"}"
      return
    fi
  fi
  rm -f "$body_file"
  ok "${name} HTTP ${code}"
}

check_http health "${API_URL}/api/health" 200
check_http me "${API_URL}/api/me" 401
check_http documents "${API_URL}/api/documents" 401
check_http users "${API_URL}/api/users" 401
check_http chat_history "${API_URL}/api/chat/history" 401
check_http overview "${API_URL}/api/overview" 401
check_http audit "${API_URL}/api/audit" 401
check_http campaigns "${API_URL}/api/redteam/campaigns" 401

web_body="$(mktemp)"
if web_code="$(curl --silent --show-error --max-time 5 --output "$web_body" --write-out '%{http_code}' "${WEB_URL}/")"; then
  if [[ "$web_code" == "200" ]]; then
    ok "frontend HTTP 200"
  else
    fail "frontend returned HTTP ${web_code}, expected 200"
  fi
else
  fail "frontend did not respond at ${WEB_URL}"
fi
rm -f "$web_body"

note ""
note "Browser steps, not performed by this script:"
note "  1. Open ${WEB_URL}/login"
note "  2. Sign in as alex@acme.harborline.test using the SEED_PASSWORD_ALEX value in .env."
note "     Do not paste that password into the terminal or into a chat."
note "  3. Open Overview, Secure Chat, Documents, Users & Access, and Red Team."
note "  4. Alex is an Acme engineering admin. The admin flag does not show HR or finance documents."

if (( prerequisites > 0 )); then
  note "Result: missing prerequisite."
  exit 2
fi
if (( failures > 0 )); then
  note "Result: ${failures} check(s) failed."
  exit 1
fi
note "Result: all checks passed."
exit 0
