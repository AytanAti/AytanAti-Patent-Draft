from modules.llm.llm_client import (
    get_llm_request_info,
    is_llm_processing_allowed,
)


def test_mock_request_info_does_not_require_external_consent(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("LLM_API_KEY", "should-not-be-returned")

    request_info = get_llm_request_info()

    assert request_info["is_external"] is False
    assert request_info["endpoint_host"] is None
    assert request_info["consent_fingerprint"] is None
    assert is_llm_processing_allowed(request_info, consent_checked=False)
    assert "should-not-be-returned" not in repr(request_info)


def test_external_request_info_shows_host_without_secrets(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "custom-provider")
    monkeypatch.setenv("LLM_MODEL", "demo-model")
    monkeypatch.setenv("LLM_API_KEY", "api-key-secret")
    monkeypatch.setenv(
        "LLM_BASE_URL",
        "https://user:password@llm.example.test/v1?token=query-secret",
    )

    request_info = get_llm_request_info()

    assert request_info["is_external"] is True
    assert request_info["provider"] == "custom-provider"
    assert request_info["model"] == "demo-model"
    assert request_info["endpoint_host"] == "llm.example.test"
    assert request_info["consent_fingerprint"]
    assert "api-key-secret" not in repr(request_info)
    assert "password" not in repr(request_info)
    assert "query-secret" not in repr(request_info)


def test_external_processing_requires_consent(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    request_info = get_llm_request_info()

    assert not is_llm_processing_allowed(request_info, consent_checked=False)
    assert is_llm_processing_allowed(request_info, consent_checked=True)


def test_consent_fingerprint_changes_with_destination(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "demo-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.test/v1")
    first = get_llm_request_info()["consent_fingerprint"]

    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.test/other")
    second = get_llm_request_info()["consent_fingerprint"]

    assert first != second
