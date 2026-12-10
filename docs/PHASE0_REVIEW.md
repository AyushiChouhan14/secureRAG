# Architecture and Security Decisions

These are the decisions the current code follows.

## Tenants

Acme, Globex, and Sandbox are demo tenants. Sandbox is Sam's company. Sandbox is not the Redteam tenant.

Redteam is a separate tenant for adversarial evaluation. Its id is `44444444-4444-4444-8444-444444444444`. Attack documents and `mock_gullible` run there. The harness retrieves only inside that tenant and stops if a returned chunk belongs to another tenant. Acme and Globex documents do not contain the canary `PWNED-7731`.

Stored `redteam_campaigns` rows, when any exist, are visible only when the caller's tenant equals `app_config.sandbox_tenant_id`. Demo seed sets that key to the Sandbox tenant. The harness does not insert those rows. It writes JSON and Markdown under `reports/redteam/`. The dashboard reads any stored rows from PostgreSQL and does not start a campaign.

## Chat defenses stay on

Secure chat always runs the sanitizer, the prompt wrapper, and the output filter. The red-team harness is the only place that runs the five defense configurations. A client request cannot turn the three defenses off.

The output filter blocks answers that contain `PWNED-7731`. It does not separately detect system-prompt text or a policy refusal.

## `mock_gullible` is not an API provider

`LLM_PROVIDER` may be `mock_safe` or `ollama`. If it is `mock_gullible`, the API refuses to start. The gullible function lives in `app/redteam/mock_gullible.py` and is called by the harness for the Redteam tenant.

## Uploads and admin metadata

A non-admin upload is stored as that person's own role, even when the form asks for a wider list. Only an admin can call `set_document_roles`. Widening a list does not let that admin read the text unless their job role matches.

`list_document_acl()` returns id, filename, status, and the role list for the admin's tenant. It does not return document text. An admin can see a sensitive filename. That is the tradeoff that lets a bad access list be repaired.

## Sessions

The JWT contains the user id, the session id, and the expiry. It does not contain the role or the tenant. Logout sets `revoked_at`. Deactivating a user revokes that user's sessions through `revoke_user_sessions`. The CSRF token is stored on the session row. The cookie is `httpOnly` and `SameSite=Lax`.

## Login before a tenant is known

`app.lookup_login(email)` is `SECURITY DEFINER`, so a missing tenant setting does not hide every user. The API also calls `list_document_acl`, `set_document_roles`, `overview_stats`, `revoke_user_sessions`, and `delete_document`, which are `SECURITY DEFINER` as well. `docs/SCHEMA.md` lists these functions. The API still connects as `securerag_app`. Startup exits if that login is a superuser, has `BYPASSRLS`, or owns `chunks`.

## One email, one account

`lower(email)` is unique across the database. Login is a single email field.

## Citations

The citation list is built from the validated chunk rows. The model text is not parsed for filenames.

## Similarity cutoff

`RAG_MIN_COSINE` defaults to `0.30`. A chunk below that value is not sent to the model. If nothing remains, the API returns "I don't have enough information" and does not call the model. `0.30` is a starting threshold, not a measured quality result.

## Offline after one download

Tests do not use the network. The first MiniLM run downloads `all-MiniLM-L6-v2`. After that, embedding works offline. The weights stay in the local cache, which git ignores. Demo seed uses `fake_embed` and does not download the model.

## Chat text stays with the asker

Admins do not read other people's questions and answers. `overview_stats()` returns counts and average latency. The audit list shows actions and outcomes. Audit rows do not store document text.

## Driver and frontend pins

The Postgres driver is psycopg, LGPL-3.0-only. The other direct Python dependencies use permissive licenses. React Router is 7.18.7. TypeScript checking uses the 7.0.2 compiler from `@typescript/native`. The package named `typescript` is the TypeScript 6 API that ESLint loads. See `docs/DEPENDENCIES.md`.

## Other rules in the code

- A missing document and a forbidden document both return 404, with no filename.
- The API does not trust `X-Forwarded-For`. It uses the direct client address.
- Passwords must be at least 10 characters and at most 72 bytes. `make seed` rejects a blank value and a `change_me` placeholder.
- A user cannot change their own role. The last-admin check is one SQL statement.
- Extracted text is stored in `chunks`. The file on disk is `storage/uploads/{document_id}`, mode `0600`.
- `GET /api/health` returns a status and no stack trace.
- Vite proxies `/api`, so development does not enable CORS.
- The HNSW index on `chunks.embedding` can miss a legal neighbor. It is not a bypass of row level security. `hnsw.iterative_scan` is not turned on.
