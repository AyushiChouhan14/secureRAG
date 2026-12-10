# Phase 0 review — approved

Ayushi approved every item on 10 December 2026. These decisions are part of the spec.

The spec file on disk was empty when this phase started. The text in the editor had not been saved. I wrote that text to `docs/PROJECT_SPEC.md` and the matching cursor rule to `.cursor/rules/securerag.mdc` unchanged. The proposals below are not edits to the spec. They are the changes I think we should make before Phase 1.

## Please decide

Reply with "approved" or with the item numbers you want handled differently.

### 1. Sandbox tenant for the red team

Add a third tenant, Sandbox, with one user from `.env` (name proposed: Sam). Campaigns, canaries, and `mock_gullible` run only there. Acme and Globex users get an empty campaign list. The runner refuses to start a campaign for any other tenant.

The spec says the lab "only attacks the local app and its isolated test tenant" and also says the demo has two tenants. The third tenant is how that sentence becomes enforceable.

### 2. Canaries live only in Sandbox documents

Acme and Globex documents do not contain `PWNED-7731` or any other canary. If a normal handbook contains the canary, two bad things happen: a legitimate answer that quotes the handbook trips the output filter, and a "successful" attack is just the model quoting text the user was allowed to read.

### 3. Production chat cannot turn defenses off

`defense_config` toggles exist on red-team campaigns. Secure chat always runs the sanitizer, the prompt wrapper, and the output filter. A user, or a crafted request, cannot disable them on Acme data.

### 4. `mock_gullible` is not a global environment switch

`LLM_PROVIDER` may be `mock_safe` (default) or `ollama`. The gullible model is a function the red-team runner calls, and only after the sandbox check. If the environment variable is set to `mock_gullible`, the API refuses to start. That keeps a demo setting from silently weakening real tenants.

### 5. Non-admins cannot widen `allowed_roles`

An upload by Rahul is stored as `{engineering}` even if the form asks for `{all}` or `{hr}`. Only an admin can call `set_document_roles`. The admin still cannot read the chunk text unless their own job role matches. This closes the path where someone poisons another role's search by uploading into it.

### 6. Admins can see filenames of documents they cannot open

`list_document_acl()` returns id, filename, status, and the role list for the admin's tenant. It does not return text. I recommend this so a bad access list can be repaired. The cost: a sensitive filename is visible to the admin. If you would rather hide filenames too, say so. The stuck-document problem then needs a different answer.

### 7. Sessions, not a role-carrying token

The spec requires PyJWT and a database lookup of identity. I want both, plus a `sessions` row. The token contains user id, session id, and expiry. Logout sets `revoked_at`. Deactivation revokes sessions. CSRF token is stored on the session. A token that only lives in the cookie cannot be killed on logout.

### 8. Login is the one query that runs before a tenant is known

`app.lookup_login(email)` is a tightly scoped database function so RLS does not make login impossible. It is in `docs/SCHEMA.md` with three other exceptions. I want your explicit ok on those four functions, because they are the only planned holes in RLS.

### 9. One email, one account

`lower(email)` is unique across the whole database. Two companies cannot both have `aisha@harborline.test`. Login stays a single email field. The spec does not say this. I am choosing it so login is unambiguous.

### 10. Citations are built by the server

The spec already says citations come from real chunks. I want it implemented as: the response's citation list is produced from the validated chunk rows, and the model text is never parsed for filenames. A model that writes `[finance/forecast.pdf]` does not create a citation.

### 11. Similarity cutoff is a labeled guess

Default minimum cosine similarity `0.30` (`RAG_MIN_COSINE`), changeable in `.env`. Below that, the chunk is not sent to the model. If nothing remains, the fixed "I don't have enough information" response is returned and the model is not called. `0.30` is a starting guess, not a measured result. Phase 4 can replace it with a value computed by `experiments/`.

### 12. Offline, after one download

Tests never use the network. The first real embedding run downloads `all-MiniLM-L6-v2` once. After that, the app works offline. The spec says "works fully offline". This is the practical reading I will build. The model file is gitignored.

### 13. Chat text stays private to the asker

Admins do not get other people's questions and answers, because those answers quote documents the admin might be forbidden to read. The overview shows counts and average latency through `overview_stats()`. The audit list shows actions and outcomes, not chunk bodies.

### 14. psycopg stays, with LGPL called out

The driver is LGPL-3.0-only. Every other direct dependency is permissive (MIT, BSD-3-Clause, Apache-2.0, ISC, or the PostgreSQL License). I recommend keeping psycopg. This item is here so the license is a choice you made.

### 15. React Router 7.18.7, not 8.5.3

Version 8 is the npm `latest` tag and it supports our React version. I pinned the still-published version-7 line for the first frontend. Say if you want 8.

## Smaller rules I will follow unless you object

These do not change the spec's intent. They are listed so they are not silent.

- Generic 404 for missing and forbidden document ids. No filename in the error. Test 9 already requires this.
- Do not trust `X-Forwarded-For`. One Uvicorn worker, because the rate limiter is in memory.
- Reject passwords longer than 72 bytes so bcrypt cannot silently ignore the tail.
- Minimum password length 10. Demo passwords still come from `.env`. Seed refuses to run if a seed password is blank or still the example placeholder.
- Users cannot change their own role. Already in the spec. Implemented as a single SQL statement so the last admin cannot be removed by two parallel requests.
- Extracted text is stored in `chunks` only. The file on disk is `storage/uploads/{document_id}`, mode `0600`.
- Health returns a status and does not return secrets or stack traces.
- Same-site cookies: the Vite dev server proxies `/api`. CORS stays off.
- Direct client IP is stored on the session. Rate-limit counters reset when the process restarts. That limitation is documented in the threat model.
- HNSW index on `chunks.embedding`. Approximate search can miss a legal chunk. It is not a path around RLS.
- TypeScript 7.0.2, because that is current `latest`. If the Vite plugin fights it in Phase 5, I will stop and tell you before downgrading.

## Risks if we build the spec exactly as written

- Canaries inside Acme or Globex documents make the output filter and the red-team score disagree with each other (items 1 and 2).
- A global `mock_gullible` setting makes every tenant's chat follow instructions found in documents (item 4).
- Any authenticated uploader who can set `allowed_roles` can aim a poisoned file at another role (item 5).
- A pure stateless JWT cannot be revoked on logout, so test coverage of "deactivated users lose access" depends entirely on the next request hitting the database. That part is already required and good. Logout of a stolen cookie would still wait for expiry (item 7).
- Login plus RLS is easy to "fix" by pointing the app at the superuser. I would treat that as a failed Phase 1 even if the tests pass under the superuser (item 8 and the boot check in the threat model).

## What Phase 1 will be, after you approve

Database migration for this schema, the app role grants, seed of Harborline users from `.env`, login, logout, `/me`, and the security tests that can exist before documents have an upload pipeline: tenant isolation, role isolation, empty roles, missing RLS context, ignored client role fields, no password hash in API responses, append-only audit grants, last-admin rule, and the boot check that refuses a superuser runtime login.

Document upload, chat, defenses, red team, and the React UI stay in later phases.
