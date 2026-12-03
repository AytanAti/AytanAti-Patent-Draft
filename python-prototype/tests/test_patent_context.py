from modules.documents.patent_context import (
    append_prior_art_reference,
    normalize_patent_context,
)


def test_prior_art_is_pending_until_complete_and_explicitly_verified():
    context = append_prior_art_reference(
        {},
        {
            "publication_number": "WO2026000001A1",
            "title": "Example title",
            "publication_date": "2026-01-15",
            "source_url": "not-a-url",
            "disclosure_summary": "Disclosure",
            "relevance": "Relevance",
            "review_status": "verified",
        },
    )
    assert context["prior_art_references"][0]["review_status"] == "pending"


def test_prior_art_requires_explicit_review_and_http_source():
    context = normalize_patent_context({
        "prior_art_references": [{
            "publication_number": "WO2026000001A1",
            "title": "Example title",
            "publication_date": "2026-01-15",
            "source_url": "https://patents.example.org/doc",
            "disclosure_summary": "Disclosure",
            "relevance": "Relevance",
            "review_status": "pending",
        }]
    })
    assert context["prior_art_references"][0]["review_status"] == "pending"
