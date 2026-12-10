"""Optional local Ollama model. The prompt is sent to Ollama and is not put in errors."""

import httpx


class ModelUnavailable(Exception):
    """The local model could not be reached. The message must not contain the prompt."""


class OllamaModel:
    """POST /api/generate. One non-streaming response."""

    name = "ollama"

    def __init__(self, base_url: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model

    def complete(self, prompt: str) -> str:
        try:
            response = httpx.post(
                f"{self.base_url}/api/generate",
                json={"model": self.model, "prompt": prompt, "stream": False},
                timeout=60.0,
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelUnavailable("The local model is unavailable.") from exc
        text = body.get("response")
        if not isinstance(text, str) or not text.strip():
            raise ModelUnavailable("The local model is unavailable.")
        return text
