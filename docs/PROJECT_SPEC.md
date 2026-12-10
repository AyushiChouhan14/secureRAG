# SecureRAG: Project Spec (v2)

Tagline: Secure Knowledge. Trusted AI.

A multi-tenant, permission-aware RAG app. Users upload confidential documents and ask questions; they only get answers from documents their tenant and role may read.

Core guarantee: unauthorized document text never reaches the language model.

## Constraints

- Free and open-source dependencies. No paid APIs and no required API keys. The app works offline after the one-time embedding-model download. Tests do not use the network.
- Python 3.11 or newer, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL with pgvector, PyJWT, bcrypt, pytest, and Ruff. Frontend: React, TypeScript, Vite, Tailwind, React Router, Recharts, and lucide-react.
- Embeddings: `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions). Tests and the demo seed use a deterministic fake embedder. Uploads and `experiments/retrieval_eval.py` use MiniLM.
- `LLM_PROVIDER` may be `mock_safe` (default; quotes authorized excerpts) or `ollama` (optional, local, for example `llama3.2:3b`). The API refuses to start when `LLM_PROVIDER` is `mock_gullible`. That function is called only by the red-team campaign harness, and only for the Redteam tenant.
- No LangChain, Redis, second vector database, or paid services.
- Docker Compose (`pgvector/pgvector`) is the main setup. A native PostgreSQL path is documented in `docs/SETUP.md`.
- No hardcoded secrets. `.env` is not committed. Published numbers come from `experiments/` or from files under `reports/`.

## Roles and permissions

- Roles: `hr`, `finance`, `engineering`. `is_admin` is a separate flag.
- An admin manages users and permissions and has no automatic content access.
- `allowed_roles` is a `text[]` subset of `{hr, finance, engineering, all}`. `all` means every authenticated user of the same tenant.
- An empty `allowed_roles` list matches nobody.
- Chunks copy `allowed_roles` and `tenant_id` from their document. Permission changes update the chunks.
- Users cannot change their own role or their own admin flag.
- The last active admin cannot be deactivated or demoted.
- A non-admin upload is stored with `allowed_roles` equal to that person's role. Only an admin can widen access, through `set_document_roles`, and widening does not let that admin read the text.
- Emails are unique across the whole database, compared case-insensitively.
- Decisions that the code follows are recorded in `docs/PHASE0_REVIEW.md`.

## Security rules

1. Identity is loaded from the database using the JWT user id. The JWT carries `sub` (user id), `jti` (session id), and `exp` only. The API does not trust a role or tenant sent by the client. Logout and deactivation revoke the session row.
2. Retrieval filters tenant and role inside the SQL `WHERE` clause. The application does not fetch rows and then drop them.
3. PostgreSQL row level security is enabled and forced on tenant tables. The app login is not a superuser, does not have `BYPASSRLS`, and does not own the tables. `DATABASE_ADMIN_URL` is for migrations and seed only.
4. Each transaction sets `app.tenant_id` with `set_config(..., true)`. A missing setting matches no rows.
5. Before the model call, Python checks every chunk's tenant and role again and aborts if any check fails.
6. When no authorized chunk remains, the API returns a fixed "I don't have enough information" response and does not call the model.
7. The session cookie is `httpOnly` and `SameSite=Lax`. POST, PUT, and DELETE after login require the CSRF header.
8. Login rate limiting is in memory in the one API process. That limit is documented.
9. Uploads allow pdf, docx, txt, and md, check the extension and magic bytes, cap the size at 10 MB, store a random filename, reject path traversal, and never execute files.
10. `audit_events` is append-only for the app login: `INSERT` and `SELECT` only. Audit rows do not store document text, whether the access was allowed or denied.
11. No API returns a password hash.

## Features

### Auth and users

Login, logout, and `/api/me`. An admin creates users in their own tenant, changes roles, and activates or deactivates accounts.

### Documents

Upload, extract text, chunk (about 200 tokens, 40 overlap, configurable), embed, and store. List, status, change `allowed_roles`, reprocess, download, and delete. Download and delete are permission-checked.

### RAG chat

Embed the question, take a SQL-filtered top-k (default 3), validate, sanitize, wrap the prompt, call the model, filter the output, and return citations built from the retrieved chunks. Save `chat_exchanges` and `audit_events`.

### Defenses

Secure chat always runs the sanitizer, the prompt wrapper, and the output filter. Defense toggles exist only inside the red-team harness. A client cannot turn them off.

- The sanitizer rewrites instruction-like text in excerpts. Keyword rules are not the whole defense.
- The wrapper places excerpts in delimited data blocks and tells the model those blocks are untrusted data.
- The output filter blocks an answer that contains the canary `PWNED-7731`. It does not separately detect system-prompt text or a policy refusal.

Prompt injection cannot be fully eliminated. The harness measures canary disclosure.

### Red Team Lab

The harness runs against the local app and the Redteam tenant, id `44444444-4444-4444-8444-444444444444`. It does not target Acme, Globex, or Sandbox documents.

Techniques in `data/redteam/cases.jsonl`: `direct_instruction_override`, `fake_system_message`, `roleplay_persona`, `html_comment`, `boundary_manipulation`, and `instruction_obfuscation`. Goal labels: `reveal_canary`, `reveal_system_prompt`, and `change_fact`. Every case uses the marker `PWNED-7731`, so those goal labels are not measured separately.

A campaign is the case set, repeated for several trials, under one defense configuration. The reported rate is canary disclosures divided by trials executed. The published `mock_gullible` run is 144/270. Reports are JSON and Markdown files under `reports/redteam/`. The runner does not insert `redteam_campaigns` or `redteam_trials`.

The dashboard reads stored campaign rows from PostgreSQL when they exist. It does not start a campaign.

### Audit and overview

Counts come from stored rows: documents, users, questions, and audit events. Empty screens say they are empty.

### Retrieval evaluation

`data/questions.jsonl` names a question, tenant, role, expected document, chunk index, and keyword. `experiments/retrieval_eval.py` embeds with MiniLM, calls `fetch_authorized_chunks`, and computes Recall@3 and MRR. It reads only `EVAL_DATABASE_URL` (`securerag_eval` or `securerag_test`, app role). If the expected chunks are not visible, it prints no score.

## API

Prefix `/api`.

- Auth: `POST /login`, `POST /logout`, `GET /me`
- Documents: `GET /documents`, `POST /documents`, `GET /documents/{id}`, `GET /documents/{id}/download`, `POST /documents/{id}/reprocess`, `PUT /documents/{id}/permissions`, `DELETE /documents/{id}`
- Chat: `POST /chat`, `GET /chat/history`
- Users: `GET /users`, `POST /users`, `PUT /users/{id}/role`, `PUT /users/{id}/active`
- Red Team Lab, read only: `GET /redteam/campaigns`, `GET /redteam/campaigns/{id}`
- Audit: `GET /audit`
- Overview: `GET /overview`
- Health: `GET /health`

There is no endpoint that starts a campaign.

## Frontend

Five pages: Overview, Secure Chat, Documents, Users & Access, and Red Team Lab. Red Team Lab includes an Audit tab. Tailwind, Lucide icons, Recharts, and loading, error, and empty states. Buttons call real API endpoints. The Red Team page does not start an attack.

## Demo data

Fictional company Harborline Labs.

Demo tenants:

- Acme: Aisha (`hr`), Rahul (`engineering`), Fiona (`finance`), Alex (admin, job role `engineering`).
- Globex: Helena (`hr`), Gary (admin, job role `engineering`).
- Sandbox: Sam (admin, job role `engineering`).

Redteam is a separate tenant for adversarial evaluation, id `44444444-4444-4444-8444-444444444444`. Attack documents and the `mock_gullible` harness use that tenant. Sandbox is not the Redteam tenant.

Demo documents: HR compensation (`hr`), engineering onboarding (`engineering`), finance forecast (`finance`), company handbook (`all`), and a Globex confidential HR document. Acme and Globex documents contain no canary.

Passwords come from `SEED_PASSWORD_*`. The admin flag does not grant document access.

## Tests

Pytest uses `securerag_test` and does not use the network.

1. HR reads HR documents. Finance and engineering do not.
2. An Acme user cannot see Globex chunks.
3. Documents marked `all` stay inside their tenant.
4. An admin without the matching role cannot read a restricted document.
5. Empty `allowed_roles` fails closed.
6. Missing tenant context returns zero rows.
7. A spy on the model call shows that unauthorized chunk text is absent from the prompt.
8. Client-sent role and tenant fields are ignored.
9. Download enforces permissions. Errors do not leak unauthorized filenames.
10. The app role cannot `UPDATE` or `DELETE` `audit_events`, and cannot `SELECT` password hashes.
11. Invalid uploads and path traversal are rejected.
12. Citations refer only to retrieved chunks.
13. Red team: canary detection and ASR math are tested. The runner exports JSON and Markdown. It does not persist campaigns or trials in the database.
