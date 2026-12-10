"""SecureRAG HTTP API.

Startup refuses three unsafe configurations: a placeholder signing key, the
gullible model as the chat provider, and a database login that can skip row
level security.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.audit.routes import router as audit_router
from app.auth.routes import router as auth_router
from app.chat.routes import router as chat_router
from app.config import get_settings
from app.db import assert_provider_allowed, assert_safe_runtime_role, assert_secret, engine
from app.documents.routes import router as documents_router
from app.redteam.routes import router as redteam_router
from app.users.routes import router as users_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    assert_secret(settings.app_secret_key)
    assert_provider_allowed(settings.llm_provider)
    assert_safe_runtime_role(engine)
    yield


app = FastAPI(title="SecureRAG", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(documents_router)
app.include_router(chat_router)
app.include_router(audit_router)
app.include_router(redteam_router)


@app.get("/api/health", response_model=None)
def health() -> JSONResponse:
    """Say whether the API can reach the database. No secrets and no error text."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "down"}, status_code=503)
    return JSONResponse({"status": "ok"})
