from modules.documents.application_assembly import (
    assemble_patent_application,
    render_application_markdown,
)


def _draft():
    return {
        "schema_version": "1.0",
        "status": "draft_requires_expert_review",
        "created_at": "2026-12-02T08:00:00+00:00",
        "project_name": "Assembly test",
        "target_jurisdiction": "PCT / международная заявка",
        "source_policy": "Verified-only facts.",
        "sections": {
            "technical_field": {
                "title": "Technical Field",
                "paragraphs": ["Organic chemistry."],
            },
            "background": {
                "title": "Background",
                "paragraphs": [{
                    "text": "Related publication WO2026000001A1.",
                    "publication_number": "WO2026000001A1",
                }],
            },
            "summary": {
                "title": "Summary",
                "paragraphs": ["Summary text."],
            },
            "detailed_description": {
                "title": "Detailed Description",
                "paragraphs": ["Scaffold description."],
            },
            "examples": {
                "title": "Examples",
                "items": [
                    {
                        "compound_record_id": "record-1",
                        "compound_id": "CMP-1",
                        "compound_number": 1,
                        "original_ids": ["LAB-1"],
                        "title": "Old example title",
                        "paragraphs": ["Synthesis data from lab-notes.pdf, стр. 2, цитата: «made». "],
                        "source_citations": [
                            "lab-notes.pdf, стр. 2, цитата: «made»"
                        ],
                        "verified_fact_refs": [{
                            "fact_id": "fact-1",
                            "category": "synthesis",
                            "source_references": [{
                                "file_name": "lab-notes.pdf",
                                "page": 2,
                                "excerpt": "made",
                            }],
                        }],
                    },
                    {
                        "compound_record_id": "record-2",
                        "compound_id": "CMP-2",
                        "compound_number": 2,
                        "title": "Second example",
                        "paragraphs": ["Second synthesis."],
                        "source_citations": [],
                    },
                ],
            },
            "claims": {
                "title": "Claims — review template",
                "notice": "Patent attorney review required.",
                "template": "1. A compound of formula (I).",
                "variables": [{
                    "variable": "R1",
                    "observed_options": ["C[*:1]"],
                    "supporting_compound_ids": ["CMP-1"],
                }],
                "experimentally_supported_combinations": [{
                    "pattern": {"R1": "C[*:1]"},
                    "supporting_compounds": ["CMP-2"],
                }],
            },
        },
        "source_references": [{
            "file_name": "lab-notes.pdf",
            "page": 2,
            "excerpt": "made",
        }],
        "prior_art_references": [{
            "publication_number": "WO2026000001A1",
            "title": "Related disclosure",
            "publication_date": "2026-01-15",
            "source_url": "https://patents.example.org/WO2026000001A1",
            "disclosure_summary": "A related core is disclosed.",
            "relevance": "Relevant for comparison.",
            "review_status": "verified",
        }],
        "blocking_items": ["Claims need legal review."],
        "notices": ["Working draft only."],
    }


def test_assembly_creates_stable_section_order_and_sequential_examples():
    application = assemble_patent_application(_draft())

    assert application["section_order"] == [
        "technical_field",
        "background",
        "summary",
        "detailed_description",
        "examples",
        "claims",
    ]
    examples = next(
        item for item in application["sections"] if item["key"] == "examples"
    )["items"]
    assert [item["example_number"] for item in examples] == [1, 2]
    assert [item["compound_label"] for item in examples] == ["CMP-0001", "CMP-0002"]
    assert application["compound_index"][0]["example_number"] == 1
    assert application["validation"]["can_proceed_to_expert_review"] is True


def test_assembly_links_claim_support_to_example_numbers_and_sources():
    application = assemble_patent_application(_draft())
    claims = next(
        item for item in application["sections"] if item["key"] == "claims"
    )["content"]

    assert claims["variables"][0]["supporting_examples"] == ["Example 1"]
    assert claims["experimentally_supported_combinations"][0]["supporting_examples"] == ["Example 2"]
    assert "SRC-001" in next(
        item for item in application["sections"] if item["key"] == "examples"
    )["items"][0]["source_ids"]
    assert "SRC-001" in next(
        item for item in application["sections"] if item["key"] == "examples"
    )["items"][0]["verified_fact_refs"][0]["source_ids"]
    assert any(
        item["type"] == "background_to_prior_art" and item["to"] == "PA-001"
        for item in application["cross_references"]
    )


def test_assembly_reports_broken_compound_references_and_missing_sections():
    draft = _draft()
    del draft["sections"]["summary"]
    draft["sections"]["claims"]["variables"][0]["supporting_compound_ids"] = [
        "CMP-999"
    ]
    application = assemble_patent_application(draft)

    assert application["validation"]["can_proceed_to_expert_review"] is False
    assert any("Отсутствует обязательный раздел Summary" in item
               for item in application["validation"]["blockers"])
    assert any("CMP-999" in item for item in application["validation"]["warnings"])


def test_markdown_export_contains_sections_indexes_and_cross_references():
    application = assemble_patent_application(_draft())
    markdown = render_application_markdown(application)

    assert "## 1. Technical Field" in markdown
    assert "## 6. Claims — review template" in markdown
    assert "Example 1 — CMP-0001" in markdown
    assert "SRC-001" in markdown
    assert "PA-001" in markdown
