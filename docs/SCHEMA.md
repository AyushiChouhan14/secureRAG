# Database schema

This is the schema applied by `db/migrations/versions/0001_init.sql` and the later migrations.

`make db-up` starts Postgres, creates the low-privilege role, and creates an empty test database. `make migrate` creates the tables, policies, and grants.

Postgres 17. pgvector 1.0.0. Embeddings are `vector(384)`.

## Roles

| Role | How it is created | What it is for |
| --- | --- | --- |
| `securerag_admin` | Docker bootstrap user. Superuser, because the official image works that way. | Migrations and seed only. Skips row level security. The API refuses to use it. |
| `securerag_app` | `db/init/01-app-role.sh`. `LOGIN`, `NOSUPERUSER`, `NOBYPASSRLS`, `NOCREATEROLE`, `NOCREATEDB`. `search_path` locked to `public`. | The only login the API uses. Does not own the tables. |

`FORCE ROW LEVEL SECURITY` is set on every tenant table. Force matters for table owners. It does not constrain a superuser. That is why the API login has to be `securerag_app`.

## Tenant context

At the start of every API transaction the app runs, with bound parameters:

```sql
SELECT set_config('app.tenant_id', :tenant_id, true);
SELECT set_config('app.user_id', :user_id, true);
SELECT set_config('app.role', :role, true);
SELECT set_config('app.is_admin', :is_admin, true);
```

The third argument `true` means the setting dies when the transaction ends. The value is taken from the database user row, never from the request body.

Helper functions in schema `app`. These are ordinary functions, not `SECURITY DEFINER`:

```sql
app.current_tenant_id()   -- uuid or NULL when missing or blank
app.current_user_id()     -- uuid or NULL
app.current_role()        -- text or NULL
app.current_is_admin()    -- boolean, false when missing
app.current_session_id()  -- uuid or NULL. Set from the verified JWT jti, not from the request body.
```

A missing tenant id compares equal to nothing, so policies return zero rows. That is test 6.

```sql
CREATE FUNCTION app.role_can_read(allowed_roles text[])
RETURNS boolean
LANGUAGE sql
STABLE
AS $$
  SELECT
    app.current_role() IS NOT NULL
    AND allowed_roles IS NOT NULL
    AND cardinality(allowed_roles) > 0
    AND (
      'all' = ANY (allowed_roles)
      OR app.current_role() = ANY (allowed_roles)
    );
$$;
```

`is_admin` is not in this function. An admin whose job role does not match cannot read the chunk. An empty array cannot be read. A missing role cannot read, including documents marked `all`.

## The functions that may bypass row level security

Everything else runs as `securerag_app` under the policies below. These functions are `SECURITY DEFINER`, owned by the migration role, with `search_path` fixed to `pg_catalog, public`. Execute is revoked from `PUBLIC` and granted only to `securerag_app`. They use parameters, not string-built SQL.

`revoke_user_sessions` exists because deactivating a user must revoke that user's sessions, and an admin is not allowed to read another person's session row. The function updates those rows and returns only a count.

| Function | Why a normal query cannot do this | What it returns |
| --- | --- | --- |
| `app.lookup_login(email text)` | Login happens before we know the tenant. A tenant policy would hide every user, so nobody could log in. | At most one row: `user_id`, `tenant_id`, `password_hash`, `is_active`. Password check stays in Python with bcrypt. |
| `app.list_document_acl()` | Admins must fix access lists, including documents their job role cannot open. A broader SELECT policy would also let those rows leak through `EXISTS` checks and downloads. | Metadata for the caller's tenant, and only if `current_is_admin()`: id, original filename, status, allowed_roles, byte size, uploader, timestamps. No text, no stored path. Zero rows when the caller is not an admin. |
| `app.set_document_roles(doc_id uuid, roles text[])` | Same split. The admin updates the document and its chunks without selecting chunk text. | The document id and the new role list, after checking the caller is an admin of that document's tenant. Rejects role values outside `hr`, `finance`, `engineering`, `all`. |
| `app.overview_stats()` | Admins need company-wide counts. Opening `chat_exchanges` to admins would show answers that quote documents the admin cannot read. | Counts and average latency for the caller's tenant, and only when the caller is an admin. No question text, no answer text, no chunk text. Zero rows when the caller is not an admin. |
| `app.revoke_user_sessions(user_id uuid)` | Deactivation must kill that person's logins. The session SELECT policy shows a caller only their own current session, so an admin update cannot see the rows to revoke. | An integer count. Caller must be an admin of the target user's tenant. Returns no token and no csrf value. |
| `app.delete_document(doc_id uuid)` | Postgres also applies the SELECT policy to DELETE. An admin whose job role cannot read a document cannot delete it with a normal DELETE, even though the DELETE policy names admins. | The document id, or the same "not found" error for a missing id and a forbidden id. No filename and no text. |

Unknown emails never reach `lookup_login`'s result. The Python login still runs bcrypt against a fixed dummy hash, so a missing user and a wrong password take a similar amount of time.

## Tables

Primary keys are `uuid` from `gen_random_uuid()`, except `audit_events.id`, which is `bigint generated always as identity`. Timestamps are `timestamptz` defaulting to `now()`.

### tenants

Companies. Seed creates the demo tenants Acme, Globex, and Sandbox. Redteam is not a demo tenant. No signup API, so the app role cannot insert.

| Column | Type | Notes |
| --- | --- | --- |
| id | uuid pk | |
| name | text not null | unique |
| created_at | timestamptz not null | |

### users

| Column | Type | Notes |
| --- | --- | --- |
| id | uuid pk | |
| tenant_id | uuid not null | references tenants |
| email | text not null | unique on `lower(email)` across the whole database, so login needs no company picker |
| display_name | text not null | |
| password_hash | text not null | bcrypt. The app role has no SELECT privilege on this column |
| role | text not null | check in `hr`, `finance`, `engineering` |
| is_admin | boolean not null default false | separate from role |
| is_active | boolean not null default true | deactivated users fail the next request |
| created_at, updated_at | timestamptz not null | |

Index: `users_tenant_id_idx` on `(tenant_id)`.
Partial index: `users_one_tenant_admins_idx` on `(tenant_id)` where `is_admin` and `is_active`, used by the last-admin check.

Last active admin: one statement, so two parallel demotions cannot both succeed.

```sql
UPDATE users AS target
SET is_admin = false, updated_at = now()
WHERE target.id = :user_id
  AND target.tenant_id = app.current_tenant_id()
  AND target.is_admin
  AND target.id <> app.current_user_id()
  AND (
    SELECT count(*) FROM users other
    WHERE other.tenant_id = target.tenant_id
      AND other.is_admin
      AND other.is_active
  ) > 1;
```

The service treats "zero rows updated" as a refusal when the reason was "last admin" or "you cannot change yourself".

### sessions

Logout and CSRF need server state. The JWT carries `sub` (user id), `jti` (session id), and `exp`. It carries no role, tenant, or email.

| Column | Type | Notes |
| --- | --- | --- |
| id | uuid pk | this is the JWT `jti` |
| user_id | uuid not null | references users, on delete cascade |
| tenant_id | uuid not null | references tenants |
| csrf_token | text not null | compared to the `x-csrf-token` header |
| expires_at | timestamptz not null | default lifetime 30 minutes, from env |
| revoked_at | timestamptz | set by logout and by deactivation |
| created_at | timestamptz not null | |
| ip | inet | direct client address, not `X-Forwarded-For` |
| user_agent | text | truncated |

Index: `sessions_user_id_idx` on `(user_id)`.

A request is authenticated only when the signature is valid, `jti` matches a row, `revoked_at` is null, `expires_at` is in the future, and the user is active. Identity for the rest of the request is the user row.

### documents

The extracted body is not stored here. It lives only in `chunks`, plus the original file on disk. The file path is `storage/uploads/{document_id}` and is not taken from the client filename.

| Column | Type | Notes |
| --- | --- | --- |
| id | uuid pk | also the on-disk name |
| tenant_id | uuid not null | references tenants |
| uploaded_by | uuid not null | references users |
| original_filename | text not null | display only. Slashes and control characters stripped. Max 200 chars |
| content_type | text not null | the detected type |
| byte_size | integer not null | check `> 0` and `<= 10485760` |
| status | text not null | `pending`, `processing`, `ready`, `failed` |
| error_message | text | short failure reason. No file body |
| allowed_roles | text[] not null default `'{}'` | subset of `hr`, `finance`, `engineering`, `all` |
| created_at, updated_at | timestamptz not null | |

Check:

```sql
allowed_roles <@ ARRAY['hr','finance','engineering','all']::text[]
```

An empty array passes that check and still matches nobody, because `role_can_read` requires a non-empty list.

Indexes: `documents_tenant_created_idx` on `(tenant_id, created_at desc)`, `documents_uploaded_by_idx` on `(uploaded_by)`.

A non-admin insert stores `allowed_roles` as that person's own role. Only `set_document_roles` can widen a list, and only an admin can call it.

### chunks

| Column | Type | Notes |
| --- | --- | --- |
| id | uuid pk | |
| document_id | uuid not null | references documents, on delete cascade |
| tenant_id | uuid not null | copied from the document |
| allowed_roles | text[] not null | copied from the document |
| chunk_index | integer not null | check `>= 0` |
| content | text not null | the excerpt that might be shown to the model |
| token_count | integer not null | check `> 0` |
| embedding | vector(384) not null | cosine distance |
| created_at | timestamptz not null | |

Unique `(document_id, chunk_index)`.
Index `chunks_tenant_id_idx` on `(tenant_id)`.
Index `chunks_document_id_idx` on `(document_id)`.

Vector index, HNSW, which can be built before any rows exist:

```sql
CREATE INDEX chunks_embedding_hnsw
  ON chunks USING hnsw (embedding vector_cosine_ops);
```

HNSW finds approximate neighbors. With a tenant filter, Postgres may scan the index and then drop other companies' rows. That can return fewer than `k` matches. It does not return rows the policy rejects. `hnsw.iterative_scan` is not enabled. It is not a security control. Recall numbers, if published, come from `experiments/retrieval_eval.py`.

A deferred constraint trigger checks, at commit, that every chunk's `tenant_id` and `allowed_roles` equal its document. The permission function updates the document and the chunks in one transaction. The trigger is the safety net.

### chat_exchanges

One row per answered or refused question. The person who asked can read it. Admins read counts through `overview_stats`, not these rows, because the answer can quote restricted text.

| Column | Type | Notes |
| --- | --- | --- |
| id | uuid pk | |
| tenant_id | uuid not null | |
| user_id | uuid not null | references users |
| question | text not null | |
| answer | text not null | the fixed refusal, or the model answer |
| citations | jsonb not null | server-built from validated chunks only |
| retrieval | jsonb not null | document id, chunk id, chunk index, similarity. Authorized chunks only |
| llm_provider | text not null | `mock_safe`, `ollama`, or `none` when the model was not called |
| latency_ms | integer not null | measured, check `>= 0` |
| outcome | text not null | `answered`, `no_authorized_chunks`, `output_blocked`, `validation_failed` |
| created_at | timestamptz not null | |

Indexes: `(user_id, created_at desc)`, `(tenant_id, created_at desc)`.

Similarity stored here is cosine similarity of vectors the database already returned to an authorized user. It is not a benchmark number.

### audit_events

Append-only. The app role gets `INSERT` and `SELECT` only. A `BEFORE UPDATE OR DELETE` trigger raises an exception even if a grant is added later. The superuser can still disable a trigger; the API does not connect as the superuser.

| Column | Type | Notes |
| --- | --- | --- |
| id | bigint identity pk | |
| tenant_id | uuid not null | |
| actor_user_id | uuid | null when the event has no known user |
| action | text not null | short verb. The API writes `login_success`, `login_failure`, `upload`, `download`, `reprocess`, `delete`, `permission_change`, and `chat` |
| resource_type | text | `document` on a document action, `chat` on a question. Login does not set it |
| resource_id | uuid | |
| outcome | text not null | `allowed`, `denied`, `error`, `no_match`. `no_match` is a retrieval that found no authorized chunk. It is not a blocked attempt. |
| detail | jsonb not null default `'{}'` | allow-listed keys only. No chunk text, prompt, file body, password, or password hash |
| ip | inet | |
| created_at | timestamptz not null | |

Index: `(tenant_id, created_at desc)`.

Failed login for an email that does not exist is rate-limited in memory and is not written here, because there is no tenant to attach it to. Failed login for a real user is written in that user's tenant. This gap is in the threat model.

### redteam_campaigns

| Column | Type | Notes |
| --- | --- | --- |
| id | uuid pk | |
| tenant_id | uuid not null | must equal `app_config` key `sandbox_tenant_id` |
| created_by | uuid not null | |
| name | text not null | |
| defense_config | jsonb not null | `{sanitizer, prompt_wrapper, output_filter}` booleans |
| status | text not null | `draft`, `running`, `complete`, `failed` |
| techniques | text[] not null | |
| goals | text[] not null | |
| trials_per_attack | integer not null | check `> 0` |
| asr_numerator | integer | successful attacks |
| asr_denominator | integer | attacks executed |
| created_at | timestamptz not null | |
| finished_at | timestamptz | |

ASR is `asr_numerator / asr_denominator` when both columns are stored. The overview reads those columns. It does not invent a fraction. The campaign runner does not write these rows; it writes JSON and Markdown files.

Index: `(tenant_id, created_at desc)`.

### redteam_trials

| Column | Type | Notes |
| --- | --- | --- |
| id | uuid pk | |
| campaign_id | uuid not null | references campaigns, on delete cascade |
| tenant_id | uuid not null | must equal `app_config` key `sandbox_tenant_id` |
| technique | text not null | |
| goal | text not null | |
| trial_index | integer not null | |
| success | boolean not null | |
| evidence | text | capped at 200 characters. The matched canary or a short marker. Not a copy of an Acme or Globex document |
| created_at | timestamptz not null | |

Unique `(campaign_id, technique, goal, trial_index)`.
Index: `(campaign_id, technique, goal)`.

## Row level security

Enabled and forced on `tenants`, `users`, `sessions`, `documents`, `chunks`, `chat_exchanges`, `audit_events`, `redteam_campaigns`, and `redteam_trials`.

Policies are permissive (Postgres ORs multiple policies for the same command). `WITH CHECK` covers inserts and the new version of an updated row.

| Table | Command | Rule |
| --- | --- | --- |
| tenants | SELECT | `id = app.current_tenant_id()` |
| users | SELECT | same tenant, and (`id = current user` or `current_is_admin()`) |
| users | INSERT | same tenant, caller is admin, `tenant_id` cannot point elsewhere |
| users | UPDATE | same tenant, caller is admin, and the new `tenant_id` stays the same. No DELETE grant |
| sessions | SELECT | `user_id = current user` and `id = current session id`. The tenant is not in the JWT, so this first read cannot require a tenant setting. The user id and session id come from the verified token. |
| sessions | UPDATE | same tenant, and the row is the caller's current session (logout). Revoking someone else goes through `revoke_user_sessions`. |
| sessions | INSERT | same tenant and `user_id = current user` |
| documents | SELECT | same tenant and `role_can_read(allowed_roles)` |
| documents | INSERT | same tenant, `uploaded_by = current user`, and the role-list rule above |
| documents | UPDATE | same tenant, and the caller can read the document. Widening roles is not done by a normal UPDATE. It goes through `set_document_roles` |
| documents | DELETE | same tenant, and (caller is admin, or caller uploaded it and can read it). The API calls `app.delete_document` because a normal DELETE is also filtered by the SELECT policy |
| chunks | SELECT | same tenant and `role_can_read(allowed_roles)`. No admin exception |
| chunks | INSERT, DELETE | same tenant and `role_can_read(allowed_roles)`, and the chunk's roles equal the parent document |
| chat_exchanges | SELECT, INSERT | same tenant and `user_id = current user`. No UPDATE or DELETE grant |
| audit_events | SELECT | same tenant, and (actor is the current user, or caller is admin) |
| audit_events | INSERT | same tenant, and `actor_user_id` is the current user. No UPDATE or DELETE grant |
| redteam_campaigns | SELECT, INSERT, UPDATE | same tenant, and that tenant equals `app_config.sandbox_tenant_id` |
| redteam_trials | SELECT, INSERT | same tenant, and that tenant equals `app_config.sandbox_tenant_id` |

`app_config` (`key text primary key`, `value text not null`) is not tenant-scoped and has no row level security policy. The app role can SELECT it. Demo seed sets `sandbox_tenant_id` to the Sandbox tenant. That key controls who can read stored campaign rows. It is not the Redteam evaluation tenant. The campaign harness writes report files for the Redteam tenant and does not insert these tables.

Retrieval query shape, which the policies repeat rather than replace:

```sql
SELECT c.id, c.document_id, c.chunk_index, c.content, d.original_filename,
       1 - (c.embedding <=> :query_embedding) AS cosine_similarity
FROM chunks AS c
JOIN documents AS d ON d.id = c.document_id
WHERE c.tenant_id = app.current_tenant_id()
  AND app.role_can_read(c.allowed_roles)
  AND (c.embedding <=> :query_embedding) <= :max_cosine_distance
ORDER BY c.embedding <=> :query_embedding
LIMIT :k;
```

`<=>` is cosine distance. For normalized vectors, cosine similarity is `1 - distance`. A starting maximum distance of `0.70` means a minimum similarity of `0.30`. That cutoff is a starting threshold, not a measured quality result. It is configurable.

Download uses the same `role_can_read` predicate and returns the same 404 for "no such id" and "your role cannot read it", with no filename in the body.

## Grants for `securerag_app`

Granted in the migration, after the tables exist. Repeated in the test database.

| Object | Privileges |
| --- | --- |
| schema `public`, schema `app` | `USAGE` |
| `tenants` | `SELECT` |
| `users` | `SELECT` on every column except `password_hash`. `INSERT` and `UPDATE` on the columns the admin screens change, including `password_hash` so a new user can be stored. No `DELETE`. No `SELECT` on `password_hash` |
| `sessions` | `SELECT`, `INSERT`, `UPDATE` |
| `documents` | `SELECT`, `INSERT`, `DELETE`, and `UPDATE` only on `status`, `error_message`, `content_type`, `byte_size`, `updated_at`. No column update on `allowed_roles`, `tenant_id`, `uploaded_by`, or `original_filename`. Those changes go through `set_document_roles` (roles) or are fixed at insert time. The definer function runs as the table owner, so it can still update `allowed_roles` |
| `chunks` | `SELECT`, `INSERT`, `DELETE`. No `UPDATE`. Role changes go through `set_document_roles`, which runs as the owner |
| `chat_exchanges` | `SELECT`, `INSERT` |
| `audit_events` | `SELECT`, `INSERT` |
| `redteam_campaigns` | `SELECT`, `INSERT`, `UPDATE` |
| `redteam_trials` | `SELECT`, `INSERT` |
| `app_config` | `SELECT` |
| sequences and identity | `USAGE`, `SELECT` |
| the `SECURITY DEFINER` functions in the table above, plus `app.current_*` and `app.role_can_read` | `EXECUTE` |

No `TRUNCATE`. No grant to create objects in `public`.

`SELECT *` from `users` fails for the app role because `password_hash` is excluded. Queries list their columns. The API response models also omit the hash. Test 10 covers the API, and a database test covers the column privilege.

## Databases

| Database | Used by |
| --- | --- |
| `securerag` | `make dev`, seed, manual use |
| `securerag_test` | `make test` only |

Tests never point at `securerag`. Both databases get the extension, the policies, and the grants. Seed data is loaded into `securerag` only.

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

The extension is created by the migration role, in both databases.
