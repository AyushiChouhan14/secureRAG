# SecureRAG architecture (Phase 0 plan)

This is the plan for how the pieces fit together. No application code exists yet.
Approval of this document, `docs/SCHEMA.md`, and `docs/PHASE0_REVIEW.md` is the gate to Phase 1.

The promise of the app, in one sentence: a person only gets an answer from documents their company and their job role are allowed to read, and text they are not allowed to read is never sent to the language model.

## The picture

```mermaid
flowchart TB
  subgraph browser [Browser]
    ui["React app<br/>5 pages"]
  end

  subgraph api [FastAPI on your machine]
    auth["Auth<br/>session cookie + CSRF"]
    users["Users and roles"]
    docs["Documents"]
    chat["Secure chat"]
    red["Red Team Lab"]
    audit["Audit and overview"]
  end

  subgraph guards [Checks before any model call]
    sql["SQL filter<br/>tenant + role"]
    recheck["Python re-check<br/>of every chunk"]
    sanitize["Sanitizer + prompt wrapper<br/>+ output filter"]
  end

  subgraph models [Local models only]
    embed["Embedder<br/>all-MiniLM-L6-v2"]
    llm["Answer model<br/>mock_safe or Ollama"]
    gullible["mock_gullible<br/>sandbox red team only"]
  end

  subgraph data [Data that stays on this computer]
    pg[("PostgreSQL + pgvector<br/>row level security")]
    disk["Upload folder<br/>random file names"]
  end

  ui -->|"cookie + CSRF header"| auth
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
  red --> gullible
  red --> pg
  audit --> pg
```

## What each box does, in plain words

**Browser.** The website. It shows Overview, Secure Chat, Documents, Users & Access, and Red Team Lab (with an Audit tab). It does not decide who is allowed to see a document. It can ask. The server decides.

**FastAPI.** The Python program that answers those asks. Every button in the website calls a real endpoint under `/api`.

**Auth.** Checks the login cookie, loads that person from the database, and blocks forged cross-site requests with a CSRF token. The cookie holds a signed token that says *who* is logged in. It does not say their role or their company. Those are loaded from the database on every request.

**Users and roles.** An admin creates people in their own company, and can change a person's job role or turn their login off. An admin flag is separate from the job role. Being an admin does not unlock document text.

**Documents.** Accepts a file, checks that it really is a pdf, docx, txt, or md, saves it under a random name, pulls the text out, cuts it into small chunks, turns each chunk into a vector, and stores the chunks in Postgres. The original file stays on disk. The searchable text lives in the `chunks` table.

**Secure chat.** Turns the question into a vector, asks Postgres for the closest chunks *that this person may read*, checks those chunks again in Python, wraps them as untrusted data, and only then calls the answer model. Citations are assembled by the server from those chunks.

**Red Team Lab.** A practice range. It throws known prompt-injection tricks at an isolated sandbox company and counts how often they work. It does not aim those tricks at Acme or Globex. See the proposed spec change in `docs/PHASE0_REVIEW.md`.

**Audit and overview.** Writes a log line for important actions and shows counts that were actually saved. Empty screens say they are empty. Numbers are never invented.

**SQL filter.** The database query itself contains "this company" and "this role". We do not load a pile of chunks and throw some away in Python.

**Python re-check.** A second look, immediately before the model call. If any chunk is the wrong company or the wrong role, the request stops and the model is not called.

**Sanitizer, prompt wrapper, output filter.** Three layers that make hidden instructions in a document less effective, and that catch some bad answers. They reduce risk. They do not eliminate it. The Red Team Lab exists to measure what remains.

**Embedder.** A small local model (`all-MiniLM-L6-v2`) that turns text into a list of 384 numbers so "similar meaning" can be searched. Tests use a fake version that needs no download and no network.

**Answer model.** `mock_safe` quotes the excerpts it was given and is the default. Ollama is an optional local model if you install it yourself. `mock_gullible` deliberately obeys instructions found inside a document, and the plan is to use it only inside the sandbox.

**PostgreSQL + pgvector.** The database. pgvector stores the 384-number lists and finds the nearest ones. Row level security is a database rule that hides other companies' rows even if the Python code has a bug.

**Upload folder.** Files saved with random names, outside the website's public files. The server opens a file only after the database says this person may read that document.

## A chat request, step by step

Aisha works in HR at Acme. She asks: "What is the pay band for L3?"

1. The browser sends the question with the login cookie and the CSRF header.
2. FastAPI checks the cookie's signature and session id, then loads Aisha from the database. The request now knows: user Aisha, tenant Acme, role hr, not an admin. Anything the browser sent about role or tenant is ignored.
3. The server starts a database transaction and sets the tenant, user, and role for that transaction only.
4. Her question is embedded into 384 numbers.
5. Postgres returns the top matches from `chunks`, and the query requires tenant Acme and a role list that includes `hr` or `all`. Finance rows and Globex rows are not returned.
6. Python checks every returned chunk again. One failure aborts the whole call.
7. If the list is empty, the API returns "I don't have enough information" and does not call a model.
8. If the list is not empty, the excerpt text is sanitized, placed inside a clearly marked data block, and sent to `mock_safe` or Ollama.
9. The output filter checks the answer. The server builds citations from the chunk list, for example `[hr/comp-bands.pdf, chunk #1]`.
10. The question, answer, citations, and timing are saved. An audit row is saved with ids and outcomes, not with someone else's document text.
11. The transaction ends. The tenant setting disappears with it.

## Where authorization lives

Two layers, on purpose.

| Layer | What it stops | Where it lives |
| --- | --- | --- |
| Row level security | Another company's rows, and a query that forgot to set the tenant | Postgres, on every tenant table |
| Role filter in the SQL `WHERE` | Another job role in the same company, including an admin whose job role does not match | The retrieval and download queries, using one shared SQL helper |
| Python re-check | A chunk that somehow got through, right before the model | The chat service |
| Server-built citations | A model inventing a source | The API response, after the model returns |

Role checks also sit in the row level security policy for chunks and documents, so a forgotten `WHERE` still returns no rows. Details and the few functions that are allowed to step outside those policies are in `docs/SCHEMA.md`.

## Processes and ports

| Process | Who starts it | Address |
| --- | --- | --- |
| Postgres 17 + pgvector 1.0.0 | `make db-up` | `localhost:5432` |
| FastAPI | `make dev` (Phase 1+) | `127.0.0.1:8000` |
| Vite dev server | Phase 5 | `127.0.0.1:5173`, proxying `/api` to FastAPI |

The website and the API are same-site in development: the Vite server forwards `/api` to FastAPI. That keeps the login cookie simple and avoids turning on cross-origin requests. Production can serve the built website from the same host as the API.

One API worker in v1. The login rate limiter lives in memory, so a second worker would not share the count.

## Folder structure

Created in this phase:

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
  db/init/01-app-role.sh
  docs/
    PROJECT_SPEC.md
    ARCHITECTURE.md
    SCHEMA.md
    THREAT_MODEL.md
    DEPENDENCIES.md
    GLOSSARY.md
    PHASE0_REVIEW.md
```

Created when the phase that fills them starts. Empty packages are not added now, so the repo does not look like features exist.

```text
app/                      Phase 1. FastAPI package
  main.py                 app startup, routes, security checks
  config.py               reads environment variables
  db.py                   engine, transactions, set_config
  auth/                   login, logout, session, CSRF, passwords
  users/                  admin user management
  documents/              Phase 2. upload, extract, chunk, embed
  chat/                   Phase 3. retrieval and answer
  defenses/               Phase 4. sanitizer, wrapper, output filter
  redteam/                Phase 4. campaigns and ASR
  audit/                  Phase 3. audit log and overview
  llm/                    mock_safe, mock_gullible, ollama
  seed.py                 Phase 1. Harborline data used by scripts/seed.py
scripts/seed.py           Phase 1. documented seed command
tests/                    one test module per feature, separate test database
frontend/                 Phase 5. React + Vite
data/seed_docs/           Phase 1. fictional pdf/docx/txt/md
data/questions.jsonl      Phase 4. retrieval evaluation set
experiments/              Phase 4. scripts that produce every published number
storage/uploads/          runtime only, gitignored, random file names
db/migrations/            Phase 1. Alembic
```

## Two database logins

Docker's Postgres image makes its bootstrap account a superuser. A superuser skips row level security entirely. That account is named `securerag_admin` here, and it is used only by migrations and the demo seed.

The running app connects as `securerag_app`. That role is not a superuser, cannot bypass row level security, and does not own the tables. On startup the API will check those three facts and refuse to boot if the runtime login is too powerful. That check arrives in Phase 1.

Passwords come from `.env`. `.env` is gitignored.

## Native Postgres, if you skip Docker

Docker Compose is the setup this project supports. A local Postgres works too if it is the same major version and the same extension:

1. Install PostgreSQL 17 and pgvector 1.0.0, using the install notes from the PostgreSQL and pgvector projects.
2. Create a database named `securerag` and a superuser you will use only for migrations.
3. Run the same role and test-database statements as `db/init/01-app-role.sh`.
4. Point `DATABASE_ADMIN_URL` and `DATABASE_URL` in `.env` at that server.
5. Use the same `make migrate` and `make seed` targets once they exist in Phase 1.

The application code does not care which of the two setups created the databases. It cares that the runtime role is `securerag_app`.

## What is intentionally out of scope

A second vector database, Redis, LangChain, paid model APIs, user-facing signup, and multi-server deployment. Login throttling is per process, in memory. Files are stored on the local disk, not encrypted by the app. Those limits are written down in `docs/THREAT_MODEL.md` so they stay visible.
