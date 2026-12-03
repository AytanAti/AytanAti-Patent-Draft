import hashlib
import json
import os
import urllib.request
import urllib.error
from urllib.parse import urlsplit


class LLMConfigurationError(RuntimeError):
    pass


class MockLLMClient:
    """Безопасная заглушка: имитирует отсутствие анализа, но не выдумывает факты."""

    def generate(self, prompt: str) -> str:
        return json.dumps({
            "description": None,
            "starting_materials": [],
            "reagents": [],
            "solvents": [],
            "temperature": None,
            "reaction_time": None,
            "yield_percent": None,
            "mock": True,
        }, ensure_ascii=False)


class OpenAICompatibleClient:
    """Minimal OpenAI chat-completions client using only the Python standard library."""

    def __init__(self, api_key: str, model: str, base_url: str):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")

    def generate(self, prompt: str) -> str:
        if not self.api_key:
            raise LLMConfigurationError("LLM_API_KEY не задан")

        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": "Ты помощник для извлечения структурированных химических данных. Возвращай только валидный JSON. Не выдумывай отсутствующие значения."},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise LLMConfigurationError(f"LLM API вернул HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise LLMConfigurationError(f"Не удалось подключиться к LLM API: {exc.reason}") from exc

        try:
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMConfigurationError("Ответ LLM не содержит choices[0].message.content") from exc


def get_llm_request_info() -> dict[str, str | bool | None]:
    """Return non-secret routing details for the document-processing consent UI."""
    from dotenv import load_dotenv

    load_dotenv()
    provider = os.getenv("LLM_PROVIDER", "mock").strip().lower() or "mock"
    model = os.getenv("LLM_MODEL", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip()
    is_external = provider not in {"mock", "stub"}

    endpoint_host = None
    consent_fingerprint = None
    if is_external:
        candidate_url = base_url if "://" in base_url else f"//{base_url}"
        try:
            parsed_url = urlsplit(candidate_url)
            endpoint_host = parsed_url.hostname
            if endpoint_host and parsed_url.port:
                endpoint_host = f"{endpoint_host}:{parsed_url.port}"
        except ValueError:
            endpoint_host = None

        endpoint_host = endpoint_host or "custom endpoint"
        consent_fingerprint = hashlib.sha256(
            "\0".join((provider, model, base_url)).encode("utf-8")
        ).hexdigest()[:16]

    return {
        "provider": provider,
        "model": model or None,
        "endpoint_host": endpoint_host,
        "is_external": is_external,
        "consent_fingerprint": consent_fingerprint,
    }


def is_llm_processing_allowed(
    request_info: dict[str, str | bool | None], consent_checked: bool
) -> bool:
    """Mock processing is local; external processing requires explicit consent."""
    return not bool(request_info.get("is_external")) or bool(consent_checked)


def create_llm_client():
    from dotenv import load_dotenv
    load_dotenv()

    provider = os.getenv("LLM_PROVIDER", "mock").strip().lower()
    if provider in {"", "mock", "stub"}:
        return MockLLMClient(), "mock"

    api_key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "")
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
    if not api_key:
        raise LLMConfigurationError("LLM_API_KEY не задан")
    if not model:
        raise LLMConfigurationError("LLM_MODEL не задан")

    return OpenAICompatibleClient(api_key, model, base_url), provider
