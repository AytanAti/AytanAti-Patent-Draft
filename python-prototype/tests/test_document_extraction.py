import json

import pytest

from modules.llm.document_extraction import (
    _source_references,
    extract_document_research,
)


def test_mock_document_extraction_does_not_invent_facts(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    result = extract_document_research(
        [{"segment_id": "p0001_b0001", "text": "The reaction was heated.", "source": {"page": 1}}],
        source_file_id="file-1",
        source_file_name="paper.pdf",
    )

    assert result["provider"] == "mock"
    assert result["status"] == "mock_no_extraction"
    assert result["data"] == {
        "synthesis": [],
        "characterization": [],
        "biological_activity": [],
    }


def test_source_reference_requires_exact_evidence_quote():
    segment_lookup = {
        "p0001_b0001": {
            "text": "The reaction was heated to 80 °C for 2 h.",
            "source": {"page": 1, "record_index": 1, "field_path": "pdf_block[1]"},
        }
    }
    valid = _source_references(
        [{"segment_id": "p0001_b0001", "quote": "heated to 80 °C for 2 h"}],
        segment_lookup,
        "file-1",
        "paper.pdf",
    )
    invalid = _source_references(
        [{"segment_id": "p0001_b0001", "quote": "heated to 100 °C"}],
        segment_lookup,
        "file-1",
        "paper.pdf",
    )

    assert valid is not None
    assert valid[0].page == 1
    assert valid[0].file_id == "file-1"
    assert invalid is None


def test_research_extraction_discards_claim_without_verifiable_quote(monkeypatch):
    class FakeClient:
        def generate(self, prompt):
            return json.dumps({
                "synthesis": [{
                    "temperature": "100 °C",
                    "evidence": [{
                        "segment_id": "p0001_b0001",
                        "quote": "reaction temperature was 100 °C",
                    }],
                }],
                "characterization": [],
                "biological_activity": [],
            })

    monkeypatch.setattr(
        "modules.llm.document_extraction.create_llm_client",
        lambda: (FakeClient(), "test-provider"),
    )
    result = extract_document_research(
        [{
            "segment_id": "p0001_b0001",
            "text": "The reaction temperature was 80 °C.",
            "source": {"page": 1},
        }],
        source_file_id="file-1",
        source_file_name="paper.pdf",
    )

    assert result["data"]["synthesis"] == []
    assert result["rejected_claims"] == 1
    assert result["status"] == "no_supported_facts"


def test_research_extraction_accepts_supported_fact_with_traceability(monkeypatch):
    class FakeClient:
        def generate(self, prompt):
            return json.dumps({
                "synthesis": [{
                    "temperature": "80 °C",
                    "reaction_time": "2 h",
                    "evidence": [{
                        "segment_id": "p0001_b0001",
                        "quote": "The reaction was heated to 80 °C for 2 h.",
                    }],
                }],
                "characterization": [{
                    "method": "IR",
                    "result": "C=O band at 1700 cm-1",
                    "evidence": [{
                        "segment_id": "p0001_b0002",
                        "quote": "IR (KBr): 1700 cm-1 (C=O).",
                    }],
                }],
                "biological_activity": [{
                    "assay": "enzyme inhibition",
                    "endpoint": "IC50",
                    "value": 12.5,
                    "value_raw": "< 12.5",
                    "qualifier": "<",
                    "unit": "uM",
                    "conditions": "37 °C",
                    "evidence": [{
                        "segment_id": "p0001_b0003",
                        "quote": "IC50 < 12.5 uM at 37 °C.",
                    }],
                }],
            })

    monkeypatch.setattr(
        "modules.llm.document_extraction.create_llm_client",
        lambda: (FakeClient(), "test-provider"),
    )
    segments = [
        {"segment_id": "p0001_b0001", "text": "The reaction was heated to 80 °C for 2 h.", "source": {"page": 1, "field_path": "pdf_block[1]"}},
        {"segment_id": "p0001_b0002", "text": "IR (KBr): 1700 cm-1 (C=O).", "source": {"page": 1, "field_path": "pdf_block[2]"}},
        {"segment_id": "p0001_b0003", "text": "IC50 < 12.5 uM at 37 °C.", "source": {"page": 1, "field_path": "pdf_block[3]"}},
    ]

    result = extract_document_research(
        segments,
        source_file_id="file-1",
        source_file_name="paper.pdf",
    )

    assert len(result["data"]["synthesis"]) == 1
    assert result["data"]["synthesis"][0]["sources"][0]["page"] == 1
    assert result["data"]["characterization"][0]["method"] == "IR"
    activity = result["data"]["biological_activity"][0]
    assert activity["value_raw"] == "< 12.5"
    assert activity["qualifier"] == "<"
    assert result["rejected_claims"] == 0
