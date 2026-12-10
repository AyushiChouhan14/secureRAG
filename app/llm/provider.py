"""Pick the chat model from configuration. mock_gullible is refused at startup."""

from app.config import get_settings
from app.llm.mock_safe import MockSafe
from app.llm.ollama import OllamaModel


def get_model(provider: str | None = None) -> MockSafe | OllamaModel:
    """Return the configured answerer. Tests stay on mock_safe and do not call Ollama."""
    chosen = provider if provider is not None else get_settings().llm_provider
    if chosen == "ollama":
        settings = get_settings()
        return OllamaModel(settings.ollama_base_url, settings.ollama_model)
    return MockSafe()
