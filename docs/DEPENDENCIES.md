# Dependencies

Versions below are the pins in `requirements.txt`, `requirements-dev.txt`, and `frontend/package.json`. Licenses are the SPDX expression each project publishes, or the license field when SPDX is empty.

`make setup` installs the Python packages into `.venv`. The frontend is installed from `frontend/package-lock.json` with `npm ci`. `frontend/node_modules/` is gitignored.

Every direct dependency is free and open source. No API keys.

## Python runtime (`requirements.txt`)

Python 3.11 or newer. The Makefile uses Python 3.12. FastAPI 0.166.0 and Uvicorn 0.56.0 both require 3.11+.

| Package | Version | License | Why it is here |
| --- | --- | --- | --- |
| fastapi | 0.166.0 | MIT | HTTP API |
| pydantic | 2.14.4 | MIT | Request and response models. v2 |
| pydantic-settings | 2.16.4 | MIT | Reads `.env` into typed settings. Environment variables override the file |
| sqlalchemy | 2.1.10 | MIT | Database access. v2 |
| alembic | 1.20.1 | MIT | Schema migrations. Pulls in Mako 1.4.3, MIT, as its template tool |
| psycopg[binary] | 3.3.10 | LGPL-3.0-only | Postgres driver. The binary extra ships the C library, so a local compile is unnecessary |
| pyjwt | 2.15.1 | MIT | Signs the session token. HS256 only, algorithm pinned in code |
| bcrypt | 5.1.0 | Apache-2.0 | Password hashes. Used directly, not through passlib |
| uvicorn | 0.56.0 | BSD-3-Clause | Runs the API. One worker |
| python-multipart | 0.0.34 | Apache-2.0 | File upload bodies. FastAPI requires it for uploads |
| pypdf | 7.3.1 | BSD-3-Clause | PDF text extraction. Pure Python |
| python-docx | 1.2.0 | MIT | DOCX text extraction |
| httpx | 0.29.0 | BSD-3-Clause | Calls local Ollama, and the test client uses it |
| sentence-transformers | 6.3.0 | Apache-2.0 | Loads `all-MiniLM-L6-v2` and embeds text. Tests use a fake embedder and do not import this |

### License note on psycopg

`psycopg` and `psycopg-binary` are LGPL-3.0-only. That is free and open source, and it is copyleft for the driver itself. Using it from this application is fine. Shipping a modified psycopg would mean sharing those driver changes. This project does not modify it.

### What those packages also install

`sentence-transformers` 6.3.0 installs PyTorch, Transformers, tokenizers, NumPy, scikit-learn, and SciPy. Those transitive releases are not pinned in `requirements.txt`. PyTorch is a large download.

The embedding weights (`sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, Apache-2.0) download the first time a real embedder runs. Tests do not download them. After that download, embedding works offline. The weights are stored in the local Hugging Face cache and are gitignored.

Magic-byte checks are a few lines of Python. `python-magic` is not a dependency, because it needs the system libmagic library.

`email-validator` is not included. Email shape is checked in application code.

## Python development (`requirements-dev.txt`)

| Package | Version | License | Why it is here |
| --- | --- | --- | --- |
| pytest | 9.2.0 | MIT | Tests, including the security tests. They use `securerag_test` and no network |
| ruff | 0.17.6 | MIT | Lint and format. `make lint` |

## Frontend (`frontend/package.json`)

`frontend/.npmrc` sets `legacy-peer-deps=true` so `npm ci` matches the lockfile.

| Package | Version | License | Why it is here |
| --- | --- | --- | --- |
| react | 19.3.1 | MIT | UI |
| react-dom | 19.3.1 | MIT | Browser renderer |
| react-is | 19.3.1 | MIT | Recharts 3.11.3 requires it. The production build fails to resolve it otherwise |
| vite | 8.4.2 | MIT | Dev server and production build. The dev server proxies `/api` to FastAPI |
| @vitejs/plugin-react | 6.3.1 | MIT | Vite's React plugin |
| tailwindcss | 4.3.5 | MIT | Styling |
| @tailwindcss/vite | 4.3.5 | MIT | Tailwind's Vite plugin |
| react-router | 7.18.7 | MIT | Pages. Pinned to the version-7 line |
| recharts | 3.11.3 | MIT | Overview charts, fed by API data |
| lucide-react | 1.89.0 | ISC | Icons |
| @types/react | 19.3.3 | MIT | React types |
| @types/react-dom | 19.3.0 | MIT | React DOM types |
| eslint | 9.39.5 | MIT | `npm run lint` |
| @eslint/js | 9.39.5 | MIT | ESLint's recommended JavaScript config |
| typescript-eslint | 8.75.0 | MIT | Type-aware lint rules. It imports the TypeScript 6 compiler API |
| eslint-plugin-react-hooks | 7.1.1 | MIT | Hook rules |
| eslint-plugin-react-refresh | 0.5.8 | MIT | Vite refresh export check |
| typescript | 6.0.2 | Apache-2.0 | npm alias `npm:@typescript/typescript6@6.0.2`. ESLint loads this API. TypeScript 7 does not expose the compiler API that typescript-eslint imports |
| @typescript/native | 7.0.2 | Apache-2.0 | npm alias `npm:typescript@7.0.2`. This provides the `tsc` 7.0.2 binary used by `npm run typecheck` and `npm run build` |

React Router 8 was current on the npm `latest` tag when these pins were chosen. This repository stays on 7.18.7.

## Database image

| Image | Pin | License | Why |
| --- | --- | --- | --- |
| pgvector/pgvector | `1.0.0-pg17` | PostgreSQL License for Postgres and for pgvector | Postgres 17 with the vector extension already built |

The PostgreSQL License is permissive.

## Optional, not an install dependency

Ollama is a separate application. `.env.example` names `llama3.2:3b`. The API runs without it by using `mock_safe`. A campaign against Ollama is recorded as `not_run` when that model is not installed. The harness does not substitute another model.

## Excluded

LangChain, Redis, a second vector database, hosted embeddings, and hosted chat APIs.
