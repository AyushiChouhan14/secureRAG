# Security verification

These checks show how the database enforces tenant and role isolation. They use the schema in `db/migrations/versions/0001_init.sql` and the later migrations.

Automated tests cover the same rules in `tests/test_rls.py` and `tests/test_grants.py`. The last section of this file records the manual SQL that was actually run, and the result of each statement. A check is marked passed here only when that run produced the result.

## Which login to use

| Check | Login | Why |
| --- | --- | --- |
| 1–5. RLS flags, role attributes, table owner | `securerag_admin` | Catalog reads. This login is a superuser and is not evidence that policies filter rows. |
| 6–8 and 10. Hidden rows, tenant, role, pooled context | `securerag_app` | This is the API login. It is not a superuser, does not have `BYPASSRLS`, and does not own the tables. |
| 9. Empty `allowed_roles` on a document | `securerag_app` | An admin in the app role may insert the row. `app.role_can_read` still hides it. |
| 9. Empty `allowed_roles` on a chunk | Insert as `securerag_admin`, then `SET LOCAL ROLE securerag_app` before the `SELECT` | The chunk insert policy calls `app.role_can_read`, so the app role cannot insert an empty list. The read that matters is the one after the role switch. |
| 11. App role cannot update or delete audit rows | `securerag_app` | Privilege check. `securerag_app` has `SELECT` and `INSERT` only. |
| 11. Trigger text | `securerag_admin`, the table owner | The trigger runs for the owner. This is not an RLS demonstration. The owner is a superuser, so do not use this session to claim that policies filter rows. |

`DATABASE_URL` is the app login. `DATABASE_ADMIN_URL` is the migration and seed login. Do not print either URL. `psql` does not accept the `+psycopg` prefix that SQLAlchemy uses.

```bash
set -a
# shellcheck disable=SC1091
source .env
set +a
admin_url="${DATABASE_ADMIN_URL/postgresql+psycopg:/postgresql:}"
app_url="${DATABASE_URL/postgresql+psycopg:/postgresql:}"
psql "$admin_url"
```

Open a second terminal for the app login: `psql "$app_url"`.

Every example that writes uses `BEGIN` and `ROLLBACK`. The read-only context check commits two transactions that only call `set_config` and `SELECT`. `set_config(..., true)` is local to the transaction.

Demo tenant ids from `app/seed.py`:

- Acme: `11111111-1111-4111-8111-111111111111`
- Globex: `22222222-2222-4222-8222-222222222222`
- Sandbox: `33333333-3333-4333-8333-333333333333`

Redteam (`44444444-4444-4444-8444-444444444444`) is not created by demo seed. The evaluation harness creates it on `securerag_test` only. The checks below use Acme and Globex.

## 1. RLS is enabled on tenant-scoped tables

Run as `securerag_admin` on `securerag`.

```sql
SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relkind = 'r'
  AND c.relname IN (
    'tenants', 'users', 'sessions', 'documents', 'chunks',
    'chat_exchanges', 'audit_events', 'redteam_campaigns', 'redteam_trials'
  )
ORDER BY c.relname;
```

`app_config` and `alembic_version` are not in that list. `app_config` stores the key `sandbox_tenant_id`. Demo seed sets that key to the Sandbox demo tenant. The key limits who can read stored campaign rows. It is not the Redteam evaluation tenant. `app_config` has no row level security policy. `alembic_version` is Alembic's bookkeeping table.

## 2. FORCE ROW LEVEL SECURITY

The same query returns `relforcerowsecurity`. `FORCE` makes the policies apply to the table owner. It does not apply to a superuser. That is why the API must not connect as `securerag_admin`.

## 3 and 4. The app role is not a superuser and cannot bypass RLS

```sql
SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole
FROM pg_roles
WHERE rolname IN ('securerag_app', 'securerag_admin')
ORDER BY rolname;
```

`securerag_app` must show false for every flag. `securerag_admin` is the local migration login and is a superuser in the Docker setup.

## 5. The app role does not own the protected tables

```sql
SELECT c.relname, pg_get_userbyid(c.relowner) AS owner
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relkind = 'r'
ORDER BY c.relname;
```

The owner is `securerag_admin` for the application tables. Startup in `app/db.py` (`assert_safe_runtime_role`) refuses a `DATABASE_URL` whose login is a superuser, has `BYPASSRLS`, or owns `chunks`.

## 6. Missing tenant context fails closed

Connect as `securerag_app`. Do not call `set_config`.

```sql
BEGIN;
SELECT current_user;
SELECT count(*) AS tenants FROM tenants;
SELECT count(*) AS users FROM users;
SELECT count(*) AS sessions FROM sessions;
SELECT count(*) AS documents FROM documents;
SELECT count(*) AS chunks FROM chunks;
SELECT count(*) AS chat_exchanges FROM chat_exchanges;
SELECT count(*) AS audit_events FROM audit_events;
SELECT count(*) AS redteam_campaigns FROM redteam_campaigns;
SELECT count(*) AS redteam_trials FROM redteam_trials;
ROLLBACK;
```

`app.current_tenant_id()` is `NULLIF(current_setting('app.tenant_id', true), '')::uuid`. A missing setting is null, and `null = tenant_id` matches nothing. Policies on `documents` and `chunks` also call `app.role_can_read`, which requires a current role and a non-empty `allowed_roles`.

## 7. Tenant A cannot read Tenant B

Still as `securerag_app`. The user id is read with `is_admin` true because `users_select` only returns the caller's own row unless that flag is set. The document query runs after the flag is set back to false.

```sql
BEGIN;
SELECT set_config('app.tenant_id', '22222222-2222-4222-8222-222222222222', true);
SELECT set_config('app.is_admin', 'true', true);
SELECT set_config('app.role', 'hr', true);
SELECT set_config(
  'app.user_id',
  (SELECT id::text FROM users WHERE lower(email) = 'helena@globex.harborline.test'),
  true
);
SELECT set_config('app.is_admin', 'false', true);
SELECT original_filename FROM documents ORDER BY 1;
SELECT count(*) FROM documents WHERE original_filename = 'company-handbook.txt';
ROLLBACK;
```

Helena is Globex HR. She can see `globex-hr-confidential.txt`. The Acme handbook count is 0.

Acme HR, for comparison:

```sql
BEGIN;
SELECT set_config('app.tenant_id', '11111111-1111-4111-8111-111111111111', true);
SELECT set_config('app.is_admin', 'true', true);
SELECT set_config('app.role', 'hr', true);
SELECT set_config(
  'app.user_id',
  (SELECT id::text FROM users WHERE lower(email) = 'aisha@acme.harborline.test'),
  true
);
SELECT set_config('app.is_admin', 'false', true);
SELECT original_filename FROM documents ORDER BY 1;
ROLLBACK;
```

## 8. A role cannot read another role's documents

`documents_select` and `chunks_select` require `app.role_can_read(allowed_roles)`. `'all'` matches any role in the same tenant. It does not cross tenants. `is_admin` is not an argument to `app.role_can_read`.

Finance:

```sql
BEGIN;
SELECT set_config('app.tenant_id', '11111111-1111-4111-8111-111111111111', true);
SELECT set_config('app.is_admin', 'true', true);
SELECT set_config('app.role', 'finance', true);
SELECT set_config(
  'app.user_id',
  (SELECT id::text FROM users WHERE lower(email) = 'fiona@acme.harborline.test'),
  true
);
SELECT set_config('app.is_admin', 'false', true);
SELECT original_filename FROM documents ORDER BY 1;
ROLLBACK;
```

Engineering:

```sql
BEGIN;
SELECT set_config('app.tenant_id', '11111111-1111-4111-8111-111111111111', true);
SELECT set_config('app.is_admin', 'true', true);
SELECT set_config('app.role', 'engineering', true);
SELECT set_config(
  'app.user_id',
  (SELECT id::text FROM users WHERE lower(email) = 'rahul@acme.harborline.test'),
  true
);
SELECT set_config('app.is_admin', 'false', true);
SELECT original_filename FROM documents ORDER BY 1;
ROLLBACK;
```

Admin flag, left true on purpose:

```sql
BEGIN;
SELECT set_config('app.tenant_id', '11111111-1111-4111-8111-111111111111', true);
SELECT set_config('app.is_admin', 'true', true);
SELECT set_config('app.role', 'engineering', true);
SELECT set_config(
  'app.user_id',
  (SELECT id::text FROM users WHERE lower(email) = 'alex@acme.harborline.test'),
  true
);
SELECT original_filename FROM documents ORDER BY 1;
ROLLBACK;
```

## 9. Empty allowed_roles denies access

`app.role_can_read` requires `cardinality(allowed_roles) > 0`.

As `securerag_app`, insert a document and read it in the same transaction. Alex's admin flag allows the insert. It does not make the `SELECT` succeed.

```sql
BEGIN;
SELECT set_config('app.tenant_id', '11111111-1111-4111-8111-111111111111', true);
SELECT set_config('app.is_admin', 'true', true);
SELECT set_config('app.role', 'engineering', true);
SELECT set_config(
  'app.user_id',
  (SELECT id::text FROM users WHERE lower(email) = 'alex@acme.harborline.test'),
  true
);
INSERT INTO documents (
  tenant_id, uploaded_by, original_filename, content_type, byte_size, status, allowed_roles
) VALUES (
  app.current_tenant_id(), app.current_user_id(),
  'empty-acl-check.txt', 'text/plain', 4, 'ready', '{}'::text[]
);
SELECT count(*) FROM documents WHERE original_filename = 'empty-acl-check.txt';
ROLLBACK;
```

The chunk policy also requires `app.role_can_read` on insert, so an empty chunk has to be written by the table owner. Run this on `securerag_test`, not on the demo database. Connect as `securerag_admin`, then switch role before the counts.

```sql
BEGIN;
INSERT INTO tenants (id, name)
VALUES ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'RlsCheck');
INSERT INTO users (id, tenant_id, email, display_name, password_hash, role, is_admin)
VALUES (
  'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
  'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  'rls-check@example.test', 'Rls Check', 'not-a-bcrypt-hash', 'engineering', false
);
INSERT INTO documents (
  id, tenant_id, uploaded_by, original_filename, content_type, byte_size, status, allowed_roles
) VALUES (
  'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
  'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
  'empty-chunk.txt', 'text/plain', 4, 'ready', '{}'::text[]
);
INSERT INTO chunks (
  document_id, tenant_id, allowed_roles, chunk_index, content, token_count, embedding
) VALUES (
  'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
  'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  '{}'::text[], 0, 'EMPTY-SECRET', 1, array_fill(0, ARRAY[384])::vector
);
SET LOCAL ROLE securerag_app;
SELECT set_config('app.tenant_id', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', true);
SELECT set_config('app.user_id', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', true);
SELECT set_config('app.role', 'engineering', true);
SELECT set_config('app.is_admin', 'false', true);
SELECT current_user;
SELECT count(*) AS documents FROM documents;
SELECT count(*) AS chunks FROM chunks;
ROLLBACK;
```

`not-a-bcrypt-hash` is not a login password. The transaction is rolled back.

## 10. Transaction-local context does not survive COMMIT

One connection, as `securerag_app`. The third argument of `set_config` is true.

```sql
BEGIN;
SELECT set_config('app.tenant_id', '11111111-1111-4111-8111-111111111111', true);
SELECT set_config('app.role', 'hr', true);
SELECT set_config('app.is_admin', 'false', true);
SELECT current_setting('app.tenant_id', true) AS during;
SELECT count(*) AS seen FROM documents;
COMMIT;

BEGIN;
SELECT current_setting('app.tenant_id', true) AS after;
SELECT count(*) AS hidden FROM documents;
ROLLBACK;
```

The second transaction is what a pooled connection would see after the first caller finishes.

## 11. Audit rows are append-only for the app role

Grants, as `securerag_admin`:

```sql
SELECT privilege_type
FROM information_schema.role_table_grants
WHERE grantee = 'securerag_app'
  AND table_name = 'audit_events'
ORDER BY privilege_type;
```

As `securerag_app`, use a new transaction for the update and another for the delete. The first error aborts the transaction.

```sql
BEGIN;
SELECT set_config('app.tenant_id', '11111111-1111-4111-8111-111111111111', true);
SELECT set_config('app.is_admin', 'true', true);
SELECT set_config('app.role', 'engineering', true);
SELECT set_config(
  'app.user_id',
  (SELECT id::text FROM users WHERE lower(email) = 'alex@acme.harborline.test'),
  true
);
INSERT INTO audit_events (tenant_id, actor_user_id, action, outcome)
VALUES (app.current_tenant_id(), app.current_user_id(), 'manual_rls_check', 'allowed');
UPDATE audit_events SET action = 'tampered' WHERE action = 'manual_rls_check';
ROLLBACK;
```

```sql
BEGIN;
SELECT set_config('app.tenant_id', '11111111-1111-4111-8111-111111111111', true);
SELECT set_config('app.is_admin', 'true', true);
SELECT set_config('app.role', 'engineering', true);
SELECT set_config(
  'app.user_id',
  (SELECT id::text FROM users WHERE lower(email) = 'alex@acme.harborline.test'),
  true
);
INSERT INTO audit_events (tenant_id, actor_user_id, action, outcome)
VALUES (app.current_tenant_id(), app.current_user_id(), 'manual_rls_check', 'allowed');
DELETE FROM audit_events WHERE action = 'manual_rls_check';
ROLLBACK;
```

The trigger is defense in depth for a role that has `UPDATE` or `DELETE`. The table owner hits it. Run this on `securerag_test` and roll it back. This session is the superuser, so it does not demonstrate RLS.

```sql
BEGIN;
INSERT INTO tenants (id, name)
VALUES ('dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'AuditCheck');
INSERT INTO audit_events (tenant_id, action, outcome)
VALUES ('dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'manual_trigger_check', 'allowed');
DELETE FROM audit_events WHERE action = 'manual_trigger_check';
ROLLBACK;
```

Repeat with `UPDATE audit_events SET action = 'tampered' WHERE action = 'manual_trigger_check'` in place of `DELETE`.

Confirm the demo rows are gone, as `securerag_admin` on `securerag`:

```sql
SELECT count(*) FROM documents WHERE original_filename = 'empty-acl-check.txt';
SELECT count(*) FROM audit_events WHERE action = 'manual_rls_check';
```

On `securerag_test`:

```sql
SELECT count(*) FROM tenants WHERE name IN ('RlsCheck', 'AuditCheck');
```

## Manual run on 10 December 2026

The statements above were sent with psycopg as `securerag_app` and `securerag_admin`. They were not typed into an interactive `psql` session. The server address was `172.20.0.2/32` (the Docker Postgres published on port 5432). Demo checks used database `securerag`. The empty-chunk insert and the owner trigger used `securerag_test` and were rolled back.

| Check | Result |
| --- | --- |
| 1. RLS enabled | Pass. All nine tenant-scoped tables have `relrowsecurity = true`. `app_config` and `alembic_version` are false. |
| 2. FORCE | Pass. Those same nine tables have `relforcerowsecurity = true` on `securerag`. `documents`, `chunks`, and `audit_events` also have both flags true on `securerag_test`. |
| 3. Not a superuser | Pass. `securerag_app` `rolsuper = false`. `securerag_admin` `rolsuper = true`. |
| 4. No BYPASSRLS | Pass. `securerag_app` `rolbypassrls = false` on both databases. The admin role is true. |
| 5. Not the owner | Pass. Every public table owner is `securerag_admin`. |
| 6. Missing context | Pass. As `securerag_app` with no `set_config`, all nine tenant-scoped tables returned 0. |
| 7. Cross-tenant | Pass. Helena saw only `globex-hr-confidential.txt`. Acme handbook count was 0. Aisha saw `company-handbook.txt` and `hr-compensation.txt`. |
| 8. Role split | Pass. Fiona saw the handbook and `finance-forecast.txt`. Rahul saw the handbook and `engineering-onboarding.txt`. Alex, with `is_admin` left true, saw the handbook and `engineering-onboarding.txt`. |
| 9. Empty list | Pass. The app-role insert of `empty-acl-check.txt` was followed by `count = 0`. After rollback, an admin count of that filename was 0. On `securerag_test`, after `SET LOCAL ROLE securerag_app`, `current_user` was `securerag_app` and both document and chunk counts were 0. |
| 10. No leak | Pass. During the first transaction the setting was the Acme id and 2 documents were visible. After `COMMIT`, the next transaction saw an empty setting and 0 documents. |
| 11. Append-only | Pass for the app role: `UPDATE` and `DELETE` each returned `permission denied for table audit_events` in their own transaction. Grants were `INSERT` and `SELECT`. The owner `DELETE` and `UPDATE` each raised `audit_events is append-only`. Remaining `manual_rls_check` rows: 0. Remaining `AuditCheck` tenants: 0. |

`tests/test_rls.py` and `tests/test_grants.py` are the automated evidence. They are a separate pytest run. Passing those tests does not replace the rows in the table above, and this table does not replace pytest.
