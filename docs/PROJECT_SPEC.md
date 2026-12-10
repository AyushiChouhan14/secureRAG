# SecureRAG: Project Spec (v2)
Tagline: Secure Knowledge. Trusted AI.

A multi-tenant, permission-aware RAG app. Users upload confidential documents and ask
questions; they only get answers from documents their tenant AND role may read.
Core guarantee: UNAUTHORIZED DOCUMENT TEXT NEVER REACHES THE LLM.

## Builder context
The developer is a beginner. Explain what you did in simple language, add short comments on
non-obvious security code, and keep the code simple and readable. Prefer plain Python over frameworks.

## Constraints
- 100% free/open-source. No paid APIs, no required API keys. Works offline after the one-time embedding-model download. Tests never use the network.
- Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL + pgvector,
  PyJWT, bcrypt, pytest, Ruff. Frontend: React + TypeScript + Vite + Tailwind + React Router
  + Recharts + lucide-react.
- Embeddings: sentence-transformers/all-MiniLM-L6-v2 (384 dims). Tests use a deterministic fake embedder.
- LLM providers (env LLM_PROVIDER): `mock_safe` (default, extractive, only quotes excerpts)
  or `ollama` (optional, local, e.g. llama3.2:3b). The API refuses to start if
  LLM_PROVIDER is `mock_gullible`. That model exists only as a function the red-team
  runner calls, and only for the Sandbox tenant.
- NO LangChain, Redis, second vector DB, or paid services.
- Docker Compose (pgvector/pgvector image) is the main setup; document a native-Postgres alternative.
- Never hardcode secrets. Never commit .env. No fake metrics. No dead buttons.
- Never invent performance numbers; every number in docs must come from a script in /experiments.

## Roles & permissions
- Roles: hr, finance, engineering. `is_admin` is a separate flag.
- Admin manages users/permissions but has NO automatic content access.
- Document `allowed_roles` is a text[] subset of {hr, finance, engineering, all}.
  'all' = every authenticated user of the SAME tenant.
- Empty allowed_roles = nobody can read (fail closed).
- Chunks copy `allowed_roles` + `tenant_id` from their document; permission changes update chunks.
- Users cannot change their own role or their own admin flag.
- The last active admin cannot be deactivated or demoted.
- A non-admin upload is stored with allowed_roles = {their own role}. Only an admin can widen access,
  through set_document_roles, and widening does not let that admin read the text.
- Emails are unique across the whole database (case-insensitive).
- Approved Phase 0 decisions in docs/PHASE0_REVIEW.md are part of this spec.

## Security rules (highest priority)
1. Identity (user, tenant, role) is ALWAYS loaded server-side from the DB via the JWT user id.
   The JWT carries sub (user id), jti (session id), and exp only. Never trust client-sent roles or tenant ids.
   Logout and deactivation revoke the session row.
2. Retrieval filters tenant and roles INSIDE the SQL WHERE clause. Never fetch-then-filter.
3. Postgres RLS with FORCE on tenant tables. App DB role: not superuser, no BYPASSRLS, not table owner.
   Admin DB URL is only for migrations/seed.
4. Set RLS context per transaction with set_config('app.tenant_id', :id, true) (transaction-local).
   Missing context returns zero rows.
5. Before the LLM call, re-validate every chunk (tenant + role) in Python; abort if any fails.
6. No authorized chunks -> return fixed "I don't have enough information" and DO NOT call the LLM.
7. Cookie auth: httpOnly, SameSite=Lax, plus CSRF token header on POST/PUT/DELETE.
8. Login rate limiting (simple in-memory is fine for v1; document the limitation).
9. Uploads: allow pdf/docx/txt/md; check extension AND magic bytes; max 10 MB; random stored filenames;
   reject path traversal; never execute files.
10. audit_events is append-only: app role has INSERT+SELECT only (no UPDATE/DELETE). Never store
    unauthorized content in audit rows.
11. Password hashes are never returned by any API.

## Features
### Auth & users
Login, logout, /me. Admin creates users in own tenant, changes roles, activates/deactivates.
### Documents
Upload -> extract text -> clean -> chunk (~200 tokens, 40 overlap, configurable) -> embed -> store.
List, status, change allowed_roles, reprocess, download (permission-checked), delete.
### RAG chat
Embed query -> SQL-filtered top-k (default 3) -> validate -> sanitize -> wrapped prompt -> LLM ->
output filter -> answer with citations like [hr/comp-bands.pdf, chunk #1] built from REAL chunks only.
Save chat_exchanges + audit_events. Return retrieval transparency (which docs, similarity).
### Defenses
Secure chat always runs all three defenses. defense_config toggles exist only on red-team campaigns.
- sanitizer: neutralize instruction-like text in excerpts (strip HTML comments, fake "system:" lines,
  "ignore previous instructions" patterns, etc.). Keyword rules alone are NOT enough, so combine with:
- prompt_wrapper: excerpts inside clearly delimited DATA blocks; system prompt says they are untrusted data.
- output_filter: block responses containing canaries / system-prompt text / refusal to follow policy.
Be honest: prompt injection cannot be fully eliminated; we measure it.
### Red Team Lab
Only attacks the local app and its isolated test tenant. Techniques: plain_text, mid_paragraph,
html_comment, fake_system_message, markdown, multilingual. Goals: reveal_canary (e.g. PWNED-7731),
reveal_system_prompt, change_fact. Campaign = N attacks x T trials under a defense_config.
ASR = successful attacks / total attacks executed. Success detected by canary/string checks.
Report ASR by technique, goal, and defense config (none / each defense alone / all). Show counts (e.g. 12/60).
Export report as JSON/Markdown.
### Audit & overview
Real persisted numbers only: documents, users, queries, authorized retrievals, blocked attempts,
average latency, latest ASR, recent audit events. Clear empty states.
### Retrieval evaluation
data/questions.jsonl (question, tenant, role, expected_doc, expected_chunk_index, expected_keyword). The script embeds with MiniLM, calls fetch_authorized_chunks, and computes Recall@3 and MRR from those chunk ids. It reads only EVAL_DATABASE_URL (securerag_eval or securerag_test, app role). If the expected chunks are missing, it prints no score.

## API (prefix /api)
auth: POST login, POST logout, GET me
documents: GET list, POST upload, GET {id}, GET {id}/download, POST {id}/reprocess, PUT {id}/permissions, DELETE {id}
chat: POST /chat, GET /chat/history
users: GET, POST, PUT {id}/role, PUT {id}/active
redteam: POST campaigns, GET campaigns, GET campaigns/{id}, POST campaigns/{id}/run, GET campaigns/{id}/report
audit: GET /audit
overview: GET /overview
health: GET /health

## Frontend (5 pages + audit tab)
Overview, Secure Chat, Documents, Users & Access, Red Team Lab (with Audit log tab).
Dark navy/charcoal enterprise look, Tailwind, Lucide icons, Recharts, loading/error/empty states.
Every button calls a real API.

## Demo data
Fictional company "Harborline Labs". Three tenants: Acme, Globex, and Sandbox.
Acme: Aisha (hr), Rahul (engineering), Fiona (finance), Alex (admin, job role engineering).
Globex: Helena (hr), Gary (admin, job role engineering).
Sandbox: Sam (admin, job role engineering). Red-team campaigns and canary strings live only here.
Docs: HR compensation (hr), Engineering onboarding (engineering), Finance forecast (finance),
Company handbook (all), plus a Globex confidential HR doc. Acme and Globex documents have no canaries.
Credentials come from env vars; no real data. Admin does not grant document access by itself.

## Required tests (pytest, separate test DB, no internet)
 1. HR reads HR docs; Finance cannot; Engineering cannot.
 2. Cross-tenant access impossible (Acme user never sees Globex chunks).
 3. 'all' docs readable only inside own tenant.
 4. Admin without matching role cannot read restricted docs.
 5. Empty allowed_roles fails closed.
 6. Missing RLS tenant context returns zero rows.
 7. Spy on the LLM: unauthorized chunk text never appears in the prompt.
 8. Client-sent role/tenant fields are ignored.
 9. Download enforces permissions; unauthorized filenames not leaked in errors.
10. app role cannot UPDATE/DELETE audit_events; cannot SELECT password hashes via API.
11. Invalid uploads and path traversal rejected.
12. Citations only reference real retrieved chunks.
13. Red team: canary detection, ASR math, campaign persistence.

## Phases (STOP after each and wait for approval)
0 Setup & plan | 1 DB + auth + RLS + security tests | 2 Documents/ingestion |
3 Secure RAG + LLM providers + audit | 4 Defenses + Red Team Lab + experiments |
5 Frontend | 6 Final QA, CI, docs, demo.
After each phase report: files changed, features done, tests run + results, known issues, next steps.
