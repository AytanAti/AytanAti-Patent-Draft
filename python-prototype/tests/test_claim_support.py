from modules.documents.claim_support import (
    build_claim_support_matrix,
    parse_claims,
)


def _application():
    return {
        "sections": [{
            "key": "examples",
            "items": [
                {
                    "example_number": 1,
                    "compound_label": "CMP-0001",
                    "compound_record_id": "record-1",
                    "verified_fact_refs": [{
                        "fact_id": "fact-syn-1",
                        "category": "synthesis",
                        "source_ids": ["SRC-001"],
                        "source_references": [{
                            "file_name": "lab-notes.pdf",
                            "page": 2,
                            "excerpt": "prepared at 25 C",
                        }],
                    }],
                },
                {
                    "example_number": 2,
                    "compound_label": "CMP-0002",
                    "compound_record_id": "record-2",
                    "verified_fact_refs": [{
                        "fact_id": "fact-ir-2",
                        "category": "characterization",
                        "source_ids": ["SRC-002"],
                        "source_references": [{
                            "file_name": "spectra.pdf",
                            "page": 4,
                            "excerpt": "IR band",
                        }],
                    }],
                },
            ],
        }],
    }


def test_parse_claims_keeps_multiline_claim_bodies():
    claims = parse_claims(
        "1. A compound of formula (I), wherein R1 is selected from A or B.\n"
        "   The compound has feature X.\n"
        "2) The compound according to claim 1, wherein R1 is A."
    )

    assert [item["claim_number"] for item in claims] == [1, 2]
    assert "feature X" in claims[0]["text"]
    assert "according to claim 1" in claims[1]["text"]


def test_claim_support_matrix_links_each_claim_to_matching_examples_and_verified_facts():
    matrix = build_claim_support_matrix(
        _application(),
        "1. A compound of formula (I).\n2. The compound of claim 1, wherein R1 is A.",
        [
            {
                "claim_number": 1,
                "example_numbers": [1],
                "fact_ids": ["fact-syn-1"],
                "rationale": "Synthesis and preparation are shown in Example 1.",
            },
            {
                "claim_number": 2,
                "example_numbers": [2],
                "fact_ids": ["fact-ir-2"],
            },
        ],
    )

    assert matrix["status"] == "complete_traceability"
    assert matrix["mapped_claims"] == 2
    assert matrix["unmapped_claims"] == 0
    assert matrix["claims"][0]["evidence"][0]["source_ids"] == ["SRC-001"]
    assert matrix["claims"][1]["supporting_examples"][0]["example_number"] == 2
    assert matrix["can_confirm_legal_support"] is False


def test_claim_support_matrix_detects_fact_from_an_unselected_example():
    matrix = build_claim_support_matrix(
        _application(),
        "1. A compound of formula (I).",
        [{
            "claim_number": 1,
            "example_numbers": [1],
            "fact_ids": ["fact-ir-2"],
        }],
    )

    assert matrix["status"] == "gaps_detected"
    assert matrix["claims"][0]["status"] == "invalid_references"
    assert any("относится к Example 2" in item
               for item in matrix["claims"][0]["invalid_references"])
    assert matrix["mapped_claims"] == 0


def test_claim_support_matrix_reports_missing_and_broken_references():
    matrix = build_claim_support_matrix(
        _application(),
        "1. A compound of formula (I).\n2. The compound of claim 1.",
        [
            {
                "claim_number": 1,
                "example_numbers": [],
                "fact_ids": [],
            },
            {
                "claim_number": 2,
                "example_numbers": [99],
                "fact_ids": ["unknown-fact"],
            },
        ],
    )

    assert matrix["unlinked_claim_numbers"] == [1, 2]
    assert matrix["invalid_reference_count"] == 2
    assert any("Example 99 отсутствует" in item
               for item in matrix["claims"][1]["invalid_references"])
    assert any("unknown-fact" in item
               for item in matrix["claims"][1]["invalid_references"])


def test_claim_support_matrix_rejects_mapping_for_unknown_claim_number():
    matrix = build_claim_support_matrix(
        _application(),
        "1. A compound of formula (I).",
        [{
            "claim_number": 3,
            "example_numbers": [1],
            "fact_ids": ["fact-syn-1"],
        }],
    )

    assert matrix["status"] == "gaps_detected"
    assert matrix["invalid_reference_count"] == 1
    assert any("отсутствующие Claims: 3" in item for item in matrix["warnings"])
