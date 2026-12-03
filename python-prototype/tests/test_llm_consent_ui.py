from streamlit.testing.v1 import AppTest

from modules.llm.llm_client import get_llm_request_info


def _run_consent_ui(request_info):
    app_source = f"""
import streamlit as st
from modules.ui.upload_page import _render_document_llm_consent

request_info = {request_info!r}
allowed = _render_document_llm_consent("file-1", request_info)
st.button("Извлечь научные сведения", disabled=not allowed)
"""
    return AppTest.from_string(app_source).run()


def test_external_document_processing_is_disabled_until_consent(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "demo-model")
    request_info = get_llm_request_info()

    app = _run_consent_ui(request_info)

    assert not app.exception
    assert len(app.checkbox) == 1
    assert app.button[0].disabled
    assert "полный текст этого документа" in app.warning[0].value
    assert "openai" in app.caption[0].value

    app.checkbox[0].check().run()

    assert not app.button[0].disabled


def test_mock_document_processing_does_not_show_external_consent(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    request_info = get_llm_request_info()

    app = _run_consent_ui(request_info)

    assert not app.exception
    assert not app.checkbox
    assert not app.button[0].disabled
    assert "не отправляется во внешний сервис" in app.info[0].value
