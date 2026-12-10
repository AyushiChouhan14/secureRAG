# SecureRAG

Secure knowledge. Trusted AI.

A multi-tenant RAG app where a person only gets answers from documents their company and job role may read. Unauthorized document text is not sent to the language model.

Phase 3 is in place: document upload and secure chat. Defenses and the red-team lab start in Phase 4. Uploaded files are stored as `storage/uploads/{document id}`. Tests use the fake embedder and do not download MiniLM. `experiments/retrieval_eval.py` embeds each question with MiniLM and scores the chunks returned by authorized retrieval. Set `EVAL_DATABASE_URL` to the app role on `securerag_eval` or `securerag_test`. If those chunks are missing, it prints no score.

## Read these first

- [docs/PROJECT_SPEC.md](docs/PROJECT_SPEC.md) — what we are building
- [docs/GLOSSARY.md](docs/GLOSSARY.md) — RLS, pgvector, embeddings, JWT, CSRF, prompt injection
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — the pieces and the folder map
- [docs/SCHEMA.md](docs/SCHEMA.md) — tables, indexes, row level security, grants
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) — what we defend, and what we still accept
- [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) — versions and licenses
- [docs/PHASE0_REVIEW.md](docs/PHASE0_REVIEW.md) — decisions you approved

## Setup that exists today

```bash
cp .env.example .env
```

Edit `.env` before the app will start. `APP_SECRET_KEY` must be a random string of at least 32 characters, not the example placeholder. Each `SEED_PASSWORD_*` value must be a real password of 10 to 72 characters. The database passwords can stay as the local placeholders if you are only running Postgres on this machine.

```bash
make setup
make db-up
make migrate
make seed
make dev
make test
```

`make seed` runs `scripts/seed.py`. That loads the Harborline tenants, users, and demo documents. User passwords come from `SEED_PASSWORD_*`. `make dev` serves the API at `http://127.0.0.1:8000`. There is no website yet. `make test` uses the separate `securerag_test` database and does not need the seed passwords.
