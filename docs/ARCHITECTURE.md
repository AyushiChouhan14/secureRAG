# SecureRAG architecture

A person only gets an answer from documents their company and job role may read. Text they are not allowed to read is not sent to the language model.

## The picture

```mermaid
flowchart TB
  subgraph browser [Browser]
    ui["React app<br/>5 pages"]
  end

  subgraph api [FastAPI on this machine]
    auth["Auth<br/>session cookie and CSRF"]
    users["Users and roles"]
    docs["Documents"]
    chat["Secure chat"]
    red["Red Team Lab<br/>reads stored campaigns"]
    audit["Audit and overview"]
  end

  subgraph guards [Checks before any model call]
    sql["SQL filter<br/>tenant and role"]
    recheck["Python re-check<br/>of every chunk"]
    sanitize["Sanitizer, prompt wrapper,<br/>and output filter"]
  end

  subgraph models [Local models only]
    embed["Embedder<br/>all-MiniLM-L6-v2"]
    llm["Answer model<br/>mock_safe or Ollama"]
    gullible["mock_gullible<br/>harness only"]
  end

  subgraph harness [Harness, not the API]
    runner["experiments/run_redteam.py<br/>Redteam tenant"]
    files["JSON and Markdown<br/>reports/redteam/"]
  end

  subgraph data [Data that stays on this computer]
    pg[("PostgreSQL and pgvector<br/>row level security")]
    disk["Upload folder<br/>random file names"]
  end

  ui -->|"cookie and CSRF header"| auth
  ui --> users
  ui --> docs
  ui --> chat
  ui --> red
  ui --> audit
  auth --> pg
  users --> pg
  docs --> disk
  docs --> embed
  docs --> pg
  chat --> embed
  chat --> sql
  sql --> pg
  sql --> recheck
  recheck --> sanitize
  sanitize --> llm
  red -->|"SELECT campaign rows"| pg
  audit --> pg
  runner --> gullible
  runner --> files
```

`mock_gullible` is not an API provider. Startup rejects `LLM_PROVIDER=mock_gullible`. The harness in `experiments/run_redteam.py` calls it inside the Redteam tenant and writes JSON and Markdown under `reports/redteam/`. That harness does not insert `redteam_campaigns` or `redteam_trials`. The Red Team Lab reads those tables from PostgreSQL when rows are already stored.

## What each part does

**Browser.** Overview, Secure Chat, Documents, Users & Access, and Red Team Lab, which has an Audit tab. The browser does not decide who may read a document.

**FastAPI.** Every dashboard button calls an endpoint under `/api`.

**Auth.** Checks the login cookie, loads the person from the database, and checks the CSRF header on later POST, PUT, and DELETE requests. The cookie identifies the session. It does not carry the role or the company.

**Users and roles.** An admin creates people in their own company and can change a job role or turn a login off. The admin flag does not unlock document text.

**Documents.** Checks that a file is pdf, docx, txt, or md, saves it under a random name, extracts the text, chunks it, embeds it with MiniLM, and stores the chunks. The original file stays on disk. Searchable text lives in `chunks`.

**Secure chat.** Embeds the question, asks Postgres for the closest chunks that person may read, checks those chunks in Python, wraps them as untrusted data, and then calls the answer model. The server builds citations from those chunks.

**Red Team Lab.** The page reads stored `redteam_campaigns` and `redteam_trials` rows from PostgreSQL for the tenant named by `app_config.sandbox_tenant_id`, and it lists audit events. It does not start an attack, and it does not call `mock_gullible`. Attack documents and the harness belong to the separate Redteam tenant (`44444444-4444-4444-8444-444444444444`), not to Acme, Globex, or Sandbox. The harness writes report files and does not insert campaign rows.

**Audit and overview.** `app/audit/` serves `GET /api/overview` and `GET /api/audit` from rows that other parts of the API have already written. Empty screens say they are empty.

**SQL filter.** The query requires the caller's tenant and a role list that `app.role_can_read` accepts.

**Python re-check.** Immediately before the model call, every chunk is checked again. One failure stops the request, and the model is not called.

**Sanitizer, prompt wrapper, output filter.** These three run on every normal chat. They reduce risk. They do not eliminate prompt injection. The output filter looks for the canary `PWNED-7731`.

**Embedder.** `all-MiniLM-L6-v2` turns text into 384 numbers. Tests and `app/seed.py` use `fake_embed`, which needs no download. Uploads and the retrieval evaluation use MiniLM.

**Answer model.** `mock_safe` quotes the excerpts it was given and is the default. Ollama is optional and local. `app/redteam/mock_gullible.py` repeats the canary when an excerpt still contains it. The API will not use that module as `LLM_PROVIDER`.

**PostgreSQL and pgvector.** pgvector stores the 384-number lists. Row level security hides other tenants' rows when the API is connected as `securerag_app`.

**Upload folder.** `storage/uploads/{document_id}`, mode `0600`. The server opens a file only after the database says this person may read that document.

## A chat request

Aisha is HR at Acme and asks about a pay band.

1. The browser sends the question with the login cookie and the CSRF header.
2. FastAPI checks the cookie and loads Aisha from the database: Acme, role `hr`, not an admin. Role or tenant fields in the body are ignored.
3. The server starts a transaction and sets the tenant, user, and role for that transaction only.
4. The question is embedded.
5. Postgres returns matches from `chunks` for Acme whose `allowed_roles` include `hr` or `all`.
6. Python checks every returned chunk. One failure aborts the call.
7. An empty list returns "I don't have enough information" and does not call a model.
8. Otherwise the excerpt is sanitized, placed in a data block, and sent to `mock_safe` or Ollama.
9. The output filter checks the answer. Citations come from the chunk list.
10. The exchange and an audit row are saved. The audit row records the action and the outcome. It does not store document text.
11. The transaction ends, and the tenant setting ends with it.

## Where authorization lives

| Layer | What it stops | Where it lives |
| --- | --- | --- |
| Row level security | Another tenant's rows, and a query with no tenant set | Postgres, on every tenant-scoped table |
| Role filter in SQL | Another job role in the same tenant, including an admin whose job role does not match | Retrieval and download, and the row policies |
| Python re-check | A chunk that reached the chat service with the wrong tenant or role | `app/chat/service.py` before the model call |
| Server-built citations | A model inventing a source | The API response |

Details of the policies and the `SECURITY DEFINER` functions are in `docs/SCHEMA.md`.

## Processes and ports

| Process | How it starts | Address |
| --- | --- | --- |
| Postgres 17 and pgvector 1.0.0 | `make db-up` | `localhost:5432` |
| FastAPI | `make dev` | `127.0.0.1:8000` |
| Vite | `npm run dev` in `frontend/` | `127.0.0.1:5173`, proxying `/api` to FastAPI |

The website and the API share one site in development, because Vite forwards `/api`. That keeps the login cookie on one site. One API worker is the intended process. The login rate limiter lives in that process.

## Directory structure

```text
secureRAG/
  README.md
  Makefile
  docker-compose.yml
  .env.example
  .gitignore
  requirements.txt
  requirements-dev.txt
  ruff.toml
  pytest.ini
  alembic.ini
  .github/workflows/ci.yml
  app/
    main.py                 startup and /api/health
    config.py               environment settings
    db.py                   engine, transactions, set_config, startup role check
    passwords.py            bcrypt
    rate_limit.py           in-process login limit
    identity.py             the caller loaded from the database
    retrieval.py            authorized chunk search and the model call guard
    embeddings.py           MiniLM and fake_embed
    auth/                   login, logout, session, CSRF
    users/                  admin user management
    documents/              upload, extract, chunk, embed, download, delete
    chat/                   question, history, citations
    defenses/               sanitizer, wrapper, output filter
    redteam/                dataset, mock_gullible, harness helpers, read-only HTTP
    audit/                  GET /api/overview and GET /api/audit
    llm/                    mock_safe and Ollama. Not mock_gullible
    seed.py                 Harborline demo rows for scripts/seed.py
  scripts/
    seed.py
    demo_walkthrough.sh
    ci_prepare_database.py
    ci_write_env.py
    ci_confirm_test_database.py
  tests/                    pytest against securerag_test
  frontend/                 React, TypeScript, Vite
  data/sample_documents/    fictional pdf, docx, txt, and md
  data/questions.jsonl      retrieval evaluation questions
  data/redteam/cases.jsonl  18 synthetic cases, marker PWNED-7731
  experiments/
    retrieval_eval.py
    run_redteam.py
  reports/redteam/          JSON and Markdown campaign reports
  storage/uploads/          runtime only, gitignored
  db/init/01-app-role.sh
  db/migrations/            Alembic
  docs/
    PROJECT_SPEC.md
    ARCHITECTURE.md
    SCHEMA.md
    THREAT_MODEL.md
    DEPENDENCIES.md
    GLOSSARY.md
    PHASE0_REVIEW.md
    SETUP.md
    SECURITY_VERIFICATION.md
```

## Two database logins

`securerag_admin` is the Docker bootstrap superuser. Migrations and `make seed` use `DATABASE_ADMIN_URL`. A superuser skips row level security.

The API uses `DATABASE_URL` as `securerag_app`. That role is not a superuser, does not have `BYPASSRLS`, and does not own the tables. `assert_safe_runtime_role` in `app/db.py` checks those facts at startup and exits if the runtime login can skip row level security.

Passwords come from `.env`. `.env` is gitignored. A process environment variable overrides the file.

## Native Postgres

Docker Compose is the setup this repository documents first. A local Postgres 17 with pgvector works when the roles match `db/init/01-app-role.sh`. The steps are in `docs/SETUP.md`: create `securerag_admin` and `securerag_app`, create `securerag`, `securerag_test`, and optionally `securerag_eval`, then run `make migrate` and `make seed`.

The application cares that the runtime role is `securerag_app`.

## Out of scope

A second vector database, Redis, LangChain, paid model APIs, public signup, and a multi-server deployment. Login throttling is per process, in memory. The app does not encrypt files at rest. Those limits are also in `docs/THREAT_MODEL.md`.
