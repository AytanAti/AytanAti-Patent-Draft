from io import BytesIO

from docx import Document

from modules.documents.docx_export import (
    build_patent_docx,
    build_patent_application_docx,
)
from modules.documents.application_assembly import assemble_patent_application


def _draft():
    return {
        "status": "draft_requires_expert_review",
        "project_name": "Patent project",
        "created_at": "2026-12-02T07:00:00+00:00",
        "source_policy": "Only reviewed facts are used.",
        "data_coverage": {
            "selected_compounds": 2,
            "verified_research_facts": 3,
            "synthesis_facts": 1,
            "characterization_facts": 1,
            "biological_activity_facts": 1,
            "compounds_without_verified_synthesis": 1,
            "unique_source_references": 2,
        },
        "sections": {
            "summary": {
                "title": "Summary",
                "paragraphs": ["Summary contains two selected compounds."],
            },
            "detailed_description": {
                "title": "Detailed Description",
                "paragraphs": [
                    {"text": "Common scaffold SMARTS: c1ccccc1[*:1].", "sources": []},
                    "R1: C[*:1]; N[*:1].",
                ],
            },
            "examples": {
                "title": "Examples",
                "items": [{
                    "title": "Experimental example for CMP-1",
                    "paragraphs": [
                        "Synthesis: crystallized from ethanol.",
                        "Characterization: IR band at 1700 cm-1.",
                    ],
                    "source_citations": ["lab-notes.pdf, page 2"],
                }],
            },
            "claims": {
                "title": "Claims — review template",
                "status": "claim_template_requires_patent_attorney",
                "template": "1. A compound with formula (I), where R1 is ...",
                "notice": "Not a final legal claim.",
                "scaffold_smarts_for_review": "c1ccccc1[*:1]",
                "variables": [{
                    "variable": "R1",
                    "observed_options": ["C[*:1]", "N[*:1]"],
                    "supporting_compound_ids": ["CMP-1", "CMP-2"],
                }],
                "experimentally_supported_combinations": [{
                    "pattern": {"R1": "C[*:1]"},
                    "supporting_compounds": ["CMP-1"],
                }],
                "blocking_items": ["Prior-art search is missing."],
            },
        },
        "source_references": [{
            "file_name": "lab-notes.pdf",
            "page": 2,
            "excerpt": "Crystallized from ethanol.",
            "field_path": "paragraph[5]",
        }],
        "blocking_items": ["Prior-art search is missing."],
        "notices": ["Working draft only."],
    }


def test_docx_export_is_a_valid_editable_word_document():
    content = build_patent_docx(_draft())

    assert content.startswith(b"PK")
    document = Document(BytesIO(content))

    headings = [paragraph.text for paragraph in document.paragraphs]
    full_text = "\n".join(headings)
    table_text = "\n".join(
        cell.text
        for table in document.tables
        for row in table.rows
        for cell in row.cells
    )

    assert "Черновик патентной заявки" in full_text
    assert "Summary contains two selected compounds." in full_text
    assert "Technical Field" in headings
    assert "Background" in headings
    assert "Synthesis: crystallized from ethanol." in full_text
    assert "Not a final legal claim." in full_text
    assert "Prior-art search is missing." in full_text
    assert "lab-notes.pdf" in table_text
    assert "R1" in table_text
    assert len(document.tables) >= 4


def test_docx_export_rejects_invalid_draft_structure():
    import pytest

    with pytest.raises(ValueError, match="Некорректная структура"):
        build_patent_docx({"sections": None})



def test_docx_includes_dynamic_technical_field_and_background():
    draft = _draft()
    draft["sections"]["technical_field"] = {
        "title": "Technical Field",
        "paragraphs": ["Organic chemistry and medicinal chemistry."],
    }
    draft["sections"]["background"] = {
        "title": "Background",
        "paragraphs": [{
            "text": "WO2026000001A1 — related disclosure.",
            "source_url": "https://patents.example.org/doc",
        }],
    }
    draft["prior_art_references"] = [{
        "publication_number": "WO2026000001A1",
        "title": "Related disclosure",
        "publication_date": "2026-01-15",
        "source_url": "https://patents.example.org/doc",
        "disclosure_summary": "Discloses a related scaffold.",
        "relevance": "Relevant to the claimed core.",
        "review_status": "verified",
    }]

    document = Document(BytesIO(build_patent_docx(draft)))
    text = "\\n".join(p.text for p in document.paragraphs)
    tables = "\\n".join(
        cell.text for table in document.tables
        for row in table.rows for cell in row.cells
    )
    assert "Organic chemistry and medicinal chemistry." in text
    assert "WO2026000001A1 — related disclosure." in text
    assert "WO2026000001A1" in tables



def test_assembled_application_docx_includes_numbering_and_reference_indexes():
    from test_application_assembly import _draft

    application = assemble_patent_application(_draft())
    document = Document(BytesIO(build_patent_application_docx(application)))
    paragraphs = "\\n".join(item.text for item in document.paragraphs)
    tables = "\\n".join(
        cell.text for table in document.tables
        for row in table.rows for cell in row.cells
    )

    assert "1. Technical Field" in paragraphs
    assert "2. Background" in paragraphs
    assert "Example 1 — CMP-0001" in paragraphs
    assert "Example 2 — CMP-0002" in paragraphs
    assert "SRC-001" in tables
    assert "PA-001" in tables
    assert "Example 1" in tables
