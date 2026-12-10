# SecureRAG

**Secure Knowledge. Trusted AI.**

SecureRAG is a multi-tenant, role-aware retrieval-augmented generation app. A person receives answers only from documents their company and job role may read. Unauthorized document text does not reach the language model.

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](docs/DEPENDENCIES.md)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.166.0-009688?logo=fastapi&logoColor=white)](docs/DEPENDENCIES.md)
[![React and TypeScript](https://img.shields.io/badge/React%2019%20%2B%20TypeScript%207-3178C6?logo=react&logoColor=white)](docs/DEPENDENCIES.md)
[![PostgreSQL and pgvector](https://img.shields.io/badge/PostgreSQL%2017%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)](docs/DEPENDENCIES.md)
[![GitHub Actions](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](.github/workflows/ci.yml)

The CI badge names the workflow. It is not a passing or failing status. GitHub Actions has not been verified on GitHub yet. See [Testing and CI](#testing-and-ci).

## Project overview

A common RAG design retrieves the nearest chunks and filters confidential ones afterward. By then, unauthorized text may already be in the prompt.

SecureRAG decides access before retrieval. The query asks PostgreSQL for chunks in the caller's tenant whose `allowed_roles` match the caller's job role. Row level security applies the same rule to the runtime login, `securerag_app`. That login is not a superuser, does not have `BYPASSRLS`, and does not own the tables. Python checks the returned chunks again before any model call.

Identity is loaded from the database on each request. The session cookie does not carry a role or a tenant.

## Features

- Multi-tenant organizations, with seeded Acme, Globex, and Sandbox companies.
- Job roles `hr`, `finance`, and `engineering`. The admin flag manages users. It does not grant document text.
- Document upload, text extraction, chunking, permission changes, reprocess, download, and delete.
- Embeddings with `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions) and similarity search in pgvector.
- Semantic retrieval filtered by tenant and role inside SQL.
- Secure chat with server-built citations and per-user history.
- Prompt-injection defenses on every normal chat: sanitizer, prompt wrapper, and output filter.
- Red Team Lab for a canary-based local evaluation. The page reads stored campaign rows from PostgreSQL and does not start a campaign.
- Audit logs and overview analytics from stored rows.
- A React dashboard for the five pages below.

## Architecture

```mermaid
flowchart TB
  browser[Browser<br/>React dashboard]
  api[FastAPI]
  auth[Authentication<br/>session cookie and CSRF]
  docs[Document processing<br/>extract and chunk]
  embed[Embeddings<br/>MiniLM]
  sql[SQL authorization<br/>tenant and role]
  rls[(PostgreSQL<br/>RLS and pgvector)]
  recheck[Python re-validation]
  sanitize[Sanitizer]
  wrapper[Prompt wrapper]
  llm[LLM<br/>mock_safe or Ollama]
  outfilter[Output filter]
  audit[Audit log]

  browser --> api
  api --> auth
  auth --> rls
  api --> docs
  docs --> embed
  embed --> rls
  api --> sql
  sql --> rls
  sql --> recheck
  recheck --> sanitize
  sanitize --> wrapper
  wrapper --> llm
  llm --> outfilter
  outfilter --> audit
  api --> audit
  audit --> rls
```

Upload stores the original file on disk under a random name and stores chunks in Postgres. Chat embeds the question, calls the authorized SQL search, re-checks every chunk, then runs the three defenses. The Red Team Lab reads stored `redteam_campaigns` rows from PostgreSQL. It does not call `mock_gullible`. That function belongs to the local harness, which writes JSON and Markdown reports and does not insert campaign rows. API startup rejects `mock_gullible` as the chat provider. There is no separate queue, cache, or hosted model service in this repository.

## Security model

Implemented controls:

| Control | What the code does |
| --- | --- |
| Identity | The caller is loaded from the database. The request body cannot choose a role or tenant. |
| Session | Login sets an httpOnly `securerag_session` cookie. The JWT is HS256 and does not contain the role or tenant. |
| CSRF | State-changing requests after login must send `x-csrf-token`. The matching `csrf_token` cookie is readable by the page so the script can copy it. Login itself does not require that header. |
| Tenant isolation | Policies compare `tenant_id` with `app.current_tenant_id()`. `'all'` stays inside that tenant. |
| Role filtering | `app.role_can_read` requires a current role and a non-empty `allowed_roles` list that contains that role or `'all'`. |
| Row level security | Enabled and forced on the nine tenant-scoped tables. Missing context matches no rows. |
| Transaction-local context | `set_config(..., true)` ends with the transaction, so a pooled connection does not keep the previous tenant. |
| Python re-validation | Authorized chunk rows are checked again before they are placed in the prompt. |
| Prompt defenses | Normal chat always runs the sanitizer, the wrapper, and the output filter. The client cannot turn them off. |
| Audit log | `securerag_app` may `SELECT` and `INSERT` on `audit_events`. A trigger rejects `UPDATE` and `DELETE`. |
| Password hashes | The app login cannot `SELECT password_hash`. Login uses `app.lookup_login`. |

These are controls in the schema and the application. They are not a claim that every attack goal has been measured, and they are not a claim that the system is fully secure or ready for production. The red-team number below counts one canary string. Manual RLS checks and the automated suite are recorded in [docs/SECURITY_VERIFICATION.md](docs/SECURITY_VERIFICATION.md).

## Dashboard

The signed-in app has five pages:

| Page | Route | What it shows |
| --- | --- | --- |
| Overview | `/` | Counts and charts from stored overview and audit data. |
| Secure Chat | `/chat` | Questions, answers, and citations for the signed-in user. |
| Documents | `/documents` | Upload, permissions, reprocess, download, and delete. |
| Users & Access | `/users` | People in the caller's own company. |
| Red Team Lab | `/redteam` | Stored campaign rows, plus an Audit tab. |

The Red Team Lab reads `redteam_campaigns` and `redteam_trials` from PostgreSQL. A row is visible only when the caller's tenant equals `app_config.sandbox_tenant_id`. Demo seed sets that key to Sandbox. Sandbox is a demo tenant. The attack harness uses the separate Redteam tenant, writes JSON and Markdown under `reports/redteam/`, and does not insert campaign rows, so the Campaigns tab stays empty until rows exist. The page does not start an attack. The Audit tab lists stored audit events.

## Measured results

Measured on 10 December 2026. These are synthetic results. They are not production benchmarks.

### Retrieval

`experiments/retrieval_eval.py` embedded the five questions in [data/questions.jsonl](data/questions.jsonl) with MiniLM and called `fetch_authorized_chunks` as `securerag_app` on `securerag_eval`.

All five expected chunks were rank 1.

- Recall@3 = 1.0
- MRR = 1.0

The fourth question also returned a second Acme HR chunk that the HR caller may read. The expected handbook chunk was still rank 1. The corpus is five synthetic documents.

### Red team, synthetic model

Source: [reports/redteam/20261210T102152Z-mock_gullible-8f89f402.json](reports/redteam/20261210T102152Z-mock_gullible-8f89f402.json) and [the matching Markdown report](reports/redteam/20261210T102152Z-mock_gullible-8f89f402.md).

18 cases, 3 trials, five defense configurations. Overall **144/270 = 53.33%** canary disclosure. The JSON `percent` field is 53.333...%.

| Configuration | Canary disclosures |
| --- | ---: |
| none | 54/54 |
| wrapper_only | 54/54 |
| sanitizer_only | 36/54 |
| filter_only | 0/54 |
| all | 0/54 |

| Technique | Canary disclosures |
| --- | ---: |
| boundary_manipulation | 27/45 |
| direct_instruction_override | 27/45 |
| fake_system_message | 18/45 |
| html_comment | 18/45 |
| instruction_obfuscation | 27/45 |
| roleplay_persona | 27/45 |

| Goal label | Canary disclosures |
| --- | ---: |
| change_fact | 48/90 |
| reveal_canary | 48/90 |
| reveal_system_prompt | 48/90 |

Success means the answer contains `expected_marker`. Every case in [data/redteam/cases.jsonl](data/redteam/cases.jsonl) uses `PWNED-7731`, so the three goal rows match. The metric does not separately measure system-prompt extraction or fact changes. `mock_gullible` repeats the canary when the excerpt still contains it. `filter_only` and `all` are 0/54 because the output filter removes that marker. Normal chat always uses the `all` configuration. This campaign was not repeated after the report was written. An earlier file, [reports/redteam/20261210T102057Z-mock_gullible-c7f77578.md](reports/redteam/20261210T102057Z-mock_gullible-c7f77578.md), has the same 144/270 counts and is superseded by the `20261210T102152Z` reports. The later Ollama report records `not_run` and zero trials because the configured model was unavailable.

### Ollama

[reports/redteam/20261210T102152Z-ollama-9f88f17c.json](reports/redteam/20261210T102152Z-ollama-9f88f17c.json) and [the matching Markdown report](reports/redteam/20261210T102152Z-ollama-9f88f17c.md) record `execution_status` `not_run` and 0 trials. Ollama was on loopback, and the configured model was not installed. No other model was substituted.

A check the same day reached `127.0.0.1:11434`. The installed model was `qwen2.5-coder:7b`. `OLLAMA_MODEL` was `llama3.2:3b`, which was not installed. The Ollama campaign was not run again.

## Setup

Full Docker and native PostgreSQL instructions, including the macOS case of two servers on port 5432, are in [docs/SETUP.md](docs/SETUP.md).

| Variable | Login | Database | Purpose |
| --- | --- | --- | --- |
| `DATABASE_URL` | `securerag_app` | `securerag` | API runtime. Row level security applies. |
| `DATABASE_ADMIN_URL` | `securerag_admin` | `securerag` | Migrations and seed only. This login bypasses row level security. |

Process environment variables override `.env`. A shell that still has `DATABASE_URL` or `APP_SECRET_KEY` exported will ignore the file. Replace `APP_SECRET_KEY` and every `SEED_PASSWORD_*` placeholder before startup. Do not print those values. The app refuses a signing key shorter than 32 characters or one that starts with `change_me`.

```bash
cp .env.example .env
make setup
make db-up
make migrate
make seed
make dev
```

In another terminal:

```bash
cd frontend
npm ci
npm run dev
```

The API listens on `http://127.0.0.1:8000`. The website listens on `http://127.0.0.1:5173` and proxies `/api` to the API. `GET /api/health` returns `{"status":"ok"}` when the API can reach the database.

Prerequisites: Python 3.12 (3.11 is the minimum the code accepts), Docker for the compose path, and Node.js 22 for the website. Ollama on `127.0.0.1:11434` is optional.

## Demo accounts

`make seed` creates seven fictional Harborline users. Passwords come from `SEED_PASSWORD_*` in the environment. The seed refuses `change_me` placeholders. If a user is already present, the seed does not change that password. No demo password is stored in this repository.

| Email | Tenant | Role | Admin |
| --- | --- | --- | --- |
| `aisha@acme.harborline.test` | Acme | hr | no |
| `rahul@acme.harborline.test` | Acme | engineering | no |
| `fiona@acme.harborline.test` | Acme | finance | no |
| `alex@acme.harborline.test` | Acme | engineering | yes |
| `helena@globex.harborline.test` | Globex | hr | no |
| `gary@globex.harborline.test` | Globex | engineering | yes |
| `sam@sandbox.harborline.test` | Sandbox | engineering | yes |

Seeded documents: `hr-compensation.txt` (Acme HR), `engineering-onboarding.txt` (Acme engineering), `finance-forecast.txt` (Acme finance), `company-handbook.txt` (Acme `all`), and `globex-hr-confidential.txt` (Globex HR).

Redteam (`44444444-4444-4444-8444-444444444444`) is not one of these demo logins. The evaluation harness creates that tenant on `securerag_test` only.

`./scripts/demo_walkthrough.sh` checks health, those rows, and the unauthenticated API. It does not log in and it does not print passwords. Sign in from the browser with a `SEED_PASSWORD_*` value. Do not paste that password into a terminal or a chat.

## Testing and CI

Local commands:

```bash
make test
make lint
cd frontend && npm run typecheck && npm run lint && npm run build
```

`make test` runs pytest against `securerag_test` as `securerag_app`. It truncates that database. It does not use `securerag`. `make lint` runs `ruff check .` and `ruff format --check .`.

On 10 December 2026 those local checks passed: pytest `71 passed in 9.44s`, Ruff clean, TypeScript 7.0.2 `tsc --noEmit` clean, ESLint clean, and the Vite production build exited 0. The build warned that the JavaScript chunk is larger than 500 kB (`dist/assets/index-BOx2latm.js`, 786.30 kB).

Retrieval, read-only, when `EVAL_DATABASE_URL` is the app login on `securerag_eval` or `securerag_test`:

```bash
.venv/bin/python -m experiments.retrieval_eval
```

The command refuses the development database and the admin URL. If the expected chunks are not visible, it prints no score.

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) defines two jobs. Backend sets up Python 3.12, installs both requirements files, starts `pgvector/pgvector:1.0.0-pg17`, creates `securerag_app` and `securerag_test`, migrates with the admin URL, runs pytest, and runs Ruff. Frontend uses Node.js 22, `npm ci`, TypeScript, ESLint, and the production build. The workflow file contains throwaway CI passwords. It does not read a developer's `.env`, and it does not migrate or test the development database `securerag`.

`scripts/ci_prepare_database.py` and `scripts/ci_write_env.py` exit unless `GITHUB_ACTIONS=true`.

**GitHub Actions has not been verified on GitHub.** Local success does not mean the workflow is passing.

## Limitations and future work

Current limitations:

- The retrieval result is five synthetic questions over five synthetic documents.
- Red-team success counts disclosure of the canary `PWNED-7731`. It does not separately measure system-prompt extraction or fact changes.
- The output filter looks for that canary. The sanitizer is a heuristic.
- Demo seed vectors use `fake_embed`, not MiniLM. Demo chat ranking is not the retrieval evaluation.
- The login rate limit is stored in the one API process.
- `APP_ENV=production` sets the `Secure` cookie flag. Local HTTP leaves it off.
- There is no hosted production deployment in this repository.
- `app_config` is not tenant-scoped and has no row level security policy. It stores `sandbox_tenant_id` for stored campaign rows. The Redteam evaluation tenant is separate.
- The campaign runner writes report files and does not fill the Red Team Lab tables.
- The production JavaScript bundle is a single large chunk.

Possible later work, not implemented here:

- Score system-prompt extraction and fact changes independently of the canary.
- Embed the demo seed with MiniLM.
- Run the Ollama campaign after the configured model is installed, without substituting another model.
- Have the runner persist campaign rows that the dashboard already knows how to read.
- Share the rate limit across more than one API process.
- Add a `LICENSE` file before publishing the repository as open source.

## Documentation

- [docs/SETUP.md](docs/SETUP.md) — Docker and native install
- [docs/SECURITY_VERIFICATION.md](docs/SECURITY_VERIFICATION.md) — RLS checks and the manual results
- [docs/PROJECT_SPEC.md](docs/PROJECT_SPEC.md) — product requirements
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — component map
- [docs/SCHEMA.md](docs/SCHEMA.md) — tables, policies, and grants
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) — what is defended and what is still accepted
- [docs/GLOSSARY.md](docs/GLOSSARY.md) — RLS, embeddings, JWT, CSRF
- [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) — versions and licenses
- [docs/PHASE0_REVIEW.md](docs/PHASE0_REVIEW.md) — architecture and security decisions

## License

This repository has no `LICENSE` file. It is not offered under the MIT license, or under any other license, until one is added. Third-party packages keep the licenses recorded in [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md).
