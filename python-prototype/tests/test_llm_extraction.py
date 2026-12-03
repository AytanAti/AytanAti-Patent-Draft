import pytest

from modules.llm.extraction import extract_synthesis_data, _extract_json


def test_extract_json_from_markdown():
    assert _extract_json('```json\n{"description":"test"}\n```')["description"] == "test"


def test_mock_extraction_is_pydantic_valid(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    result = extract_synthesis_data("example synthesis", "patent.pdf")
    assert result["provider"] == "mock"
    assert result["data"]["starting_materials"] == []
    assert result["data"]["reagents"] == []
    assert result["data"]["solvents"] == []
    assert result["data"].get("temperature") is None
    assert result["data"].get("reaction_time") is None
    assert result["data"]["sources"][0]["file_name"] == "patent.pdf"


def test_empty_text_is_rejected():
    with pytest.raises(ValueError, match="пуст"):
        extract_synthesis_data("  ")
