# Dependencies (Phase 0)

Versions were read from the Python Package Index and the npm registry on 9 December 2026.
Licenses are the SPDX expression each project publishes, or the license field when SPDX is empty.

Nothing has been installed yet. `make setup` installs the Python packages into `.venv`.
The frontend packages are pinned here and installed in Phase 5, when the React app is created.

Every direct dependency is free and open source. No API keys.

## Python runtime (`requirements.txt`)

Python 3.11 or newer. FastAPI 0.166.0 and Uvicorn 0.56.0 both require 3.11+.

| Package | Version | License | Why it is here |
| --- | --- | --- | --- |
| fastapi | 0.166.0 | MIT | HTTP API |
| pydantic | 2.14.4 | MIT | Request and response models. v2, as the spec requires |
| pydantic-settings | 2.16.4 | MIT | Reads `.env` into typed settings so secrets are not scattered through the code |
| sqlalchemy | 2.1.10 | MIT | Database access. v2 |
| alembic | 1.20.1 | MIT | Schema migrations. Pulls in Mako 1.4.3, MIT, as its template tool |
| psycopg[binary] | 3.3.10 | LGPL-3.0-only | Postgres driver. The binary extra ships the C library so a local compile is unnecessary |
| pyjwt | 2.15.1 | MIT | Signs the session token. HS256 only, algorithm pinned in code |
| bcrypt | 5.1.0 | Apache-2.0 | Password hashes. Used directly, not through passlib |
| uvicorn | 0.56.0 | BSD-3-Clause | Runs the API. One worker in v1 |
| python-multipart | 0.0.34 | Apache-2.0 | File upload bodies. FastAPI requires it for uploads |
| pypdf | 7.3.1 | BSD-3-Clause | PDF text extraction. Pure Python |
| python-docx | 1.2.0 | MIT | DOCX text extraction |
| httpx | 0.29.0 | BSD-3-Clause | Calls local Ollama, and the test client uses it |
| sentence-transformers | 6.3.0 | Apache-2.0 | Loads `all-MiniLM-L6-v2` and embeds text. Tests use a fake embedder and do not import this |

### License note on psycopg

`psycopg` and `psycopg-binary` are LGPL-3.0-only. That is free and open source, and it is copyleft for the driver itself. Using it from this application is fine. If we later changed the psycopg source and shipped that changed driver, we would share those changes. We are not modifying it. I am keeping it because it is the current Postgres driver and it matches SQLAlchemy 2 well. Say if you want a different driver because of the license.

### What those packages will also install

`sentence-transformers` 6.3.0 installs PyTorch, Transformers, tokenizers, NumPy, scikit-learn, and SciPy. On 9 December 2026 the current torch release is 2.15.0 and NumPy is 2.5.5. Their published license expressions are permissive (Apache-2.0, BSD, MIT, and similar). They are not pinned in `requirements.txt`, so sentence-transformers can pick a compatible release. PyTorch is a large download. `make setup` will take a while and use a few gigabytes.

The embedding model weights (`sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, Apache-2.0) are a separate download the first time a real embedder runs. Tests do not download them. After that download, embedding works offline. The weights are stored in the local Hugging Face cache and are gitignored.

Magic-byte checks are a few lines of Python. I am not adding `python-magic`, because it needs the system libmagic library.

`email-validator` is not included. We will check email shape ourselves and avoid the extra package.

## Python development (`requirements-dev.txt`)

| Package | Version | License | Why it is here |
| --- | --- | --- | --- |
| pytest | 9.2.0 | MIT | Tests, including the security tests. They use a separate database and no network |
| ruff | 0.17.6 | MIT | Lint and format. `make lint` |

## Frontend (Phase 5, not installed now)

| Package | Version | License | Why it is here |
| --- | --- | --- | --- |
| react | 19.3.1 | MIT | UI |
| react-dom | 19.3.1 | MIT | Browser renderer |
| typescript | 7.0.2 | Apache-2.0 | Typed frontend. This is the current `latest` release |
| vite | 8.4.2 | MIT | Dev server and build. Dev server will proxy `/api` to FastAPI |
| @vitejs/plugin-react | 6.3.1 | MIT | Vite's React plugin. Peer of the Vite line above |
| tailwindcss | 4.3.5 | MIT | Styling |
| @tailwindcss/vite | 4.3.5 | MIT | Tailwind's Vite plugin. Tailwind 4 uses this instead of the old PostCSS setup |
| react-router | 7.18.7 | MIT | Pages. This is the registry tag `version-7`, not `latest` |
| recharts | 3.11.3 | MIT | Overview charts, fed by real API numbers |
| lucide-react | 1.89.0 | ISC | Icons |
| @types/react | 19.3.3 | MIT | React types |
| @types/react-dom | 19.3.0 | MIT | React DOM types |

### React Router choice

The npm `latest` tag of `react-router` is 8.5.3, published the same day as 7.18.7. Version 8 declares a peer dependency on React `>=19.2.7`, which React 19.3.1 satisfies. I am pinning the version-7 line anyway. It is the React Router this spec's stack usually means, the `react-router-dom` package still tracks it (7.18.7, MIT), and Phase 5 should not also be a framework upgrade. Say if you want 8.5.3 instead and I will pin that before any frontend code.

## Database image

| Image | Pin | License | Why |
| --- | --- | --- | --- |
| pgvector/pgvector | `1.0.0-pg17` | PostgreSQL License for Postgres and for pgvector | Postgres 17 with the vector extension already built. Tag includes the extension version, so `latest` cannot move under us |

The PostgreSQL License is permissive.

## Optional, not a dependency of the install

Ollama, if you want real local answers. It is a separate application, not a pip or npm package. Default model name in `.env.example` is `llama3.2:3b`. The app runs without it by using `mock_safe`.

## Explicitly excluded

LangChain, Redis, a second vector database, hosted embeddings, and hosted chat APIs. They are out of the spec, and they would add supply chain and key-management surface we do not need.
