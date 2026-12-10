"""Settings from the environment. Secrets stay in .env and out of the code."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Environment variables override the .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    app_secret_key: str
    database_url: str
    database_admin_url: str
    llm_provider: str = "mock_safe"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2:3b"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    chunk_tokens: int = 200
    chunk_overlap: int = 40
    rag_top_k: int = 3
    rag_min_cosine: float = 0.30
    max_upload_bytes: int = 10_485_760
    jwt_ttl_minutes: int = 30
    login_rate_limit: int = 5
    login_rate_window_seconds: int = 60

    @property
    def cookie_secure(self) -> bool:
        """Browsers only send a Secure cookie over HTTPS. Local http needs this off."""
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
