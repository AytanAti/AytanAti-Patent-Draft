from io import BytesIO

import pytest
from docx import Document
from docx.shared import Cm
from docx.oxml.ns import qn
from PIL import Image

from modules.documents.pct_template import (
    PCT_ORDER,
    PCT_DESCRIPTION_HEADINGS,
    build_pct_package,
    render_pct_markdown,
)
from modules.documents.pct_export import build_pct_working_docx
from modules.documents.pct_sequence_listing import validate_st26_xml_precheck


def _application():
    return {
        "project_name": "PCT project",
        "created_at": "2026-12-02T08:00:00+00:00",
        "reference_index": [{
            "reference_id": "PA-001",
            "reference_type": "patent_publication",
            "label": "WO2026000001A1 — related patent",
            "url": "https://patents.example.org/WO2026000001A1",
            "review_status": "verified",
        }],
        "cross_references": [],
        "sections": [
            {
                "key": "technical_field",
                "title": "Technical Field",
                "paragraphs": ["Organic chemistry and medicinal chemistry."],
            },
            {
                "key": "background",
                "title": "Background",
                "paragraphs": [{
                    "text": "WO2026000001A1 describes a related scaffold.",
                    "reference_id": "PA-001",
                }],
            },
            {
                "key": "summary",
                "title": "Summary",
                "paragraphs": ["The technical problem is described here."],
            },
            {
                "key": "detailed_description",
                "title": "Detailed Description",
                "paragraphs": ["The proposed compounds are disclosed here."],
            },
            {
                "key": "examples",
                "title": "Examples",
                "items": [{
                    "example_number": 1,
                    "compound_label": "CMP-0001",
                    "paragraphs": ["The compound was prepared according to the verified procedure."],
                    "source_citations": ["lab-notes.pdf, page 2"],
                }],
            },
            {
                "key": "claims",
                "title": "Claims — review template",
                "content": {
                    "template": "A structural review template only."
                },
            },
        ],
    }


def _metadata():
    return {
        "invention_title": "Substituted aromatic compounds",
        "receiving_office": "Example Receiving Office",
        "filing_language": "English",
        "abstract_language": "English",
        "international_searching_authority": "Example ISA",
        "applicants": [{
            "full_name": "Example Applicant Ltd.",
            "address": "1 Example Street, Example City",
            "nationality": "Example State",
            "residence": "Example State",
        }],
        "inventors": [{
            "full_name": "Inventor One",
            "address": "2 Example Street, Example City",
        }],
        "agent_name": "Patent Agent",
        "agent_address": "3 Example Street, Example City",
        "priority_claimed": False,
        "signer_name": "Authorized Signatory",
        "signature_confirmed": True,
        "best_mode": "The best mode is the verified preparation procedure described in the examples.",
        "industrial_applicability": "The compounds can be prepared using the disclosed process and assessed for the stated technical use.",
        "claims_text": (
            "1. A compound having the structure defined in formula (I).\n"
            "2. The compound of claim 1, wherein the substituent is selected from the disclosed alternatives."
        ),
        "abstract_language": "English",
        "abstract_text": " ".join(
            [
                "Substituted aromatic compounds are disclosed for use in a defined technical field.",
                "The description identifies the technical problem and presents a common structural core with experimentally observed substituent options.",
                "Preparation examples and characterization information are provided for selected compounds.",
                "The compounds may be prepared using the disclosed procedures and used for the stated technical purpose.",
            ]
        ),
        "drawings_required": False,
        "drawing_figures": "",
        "abstract_figure": "",
        "sequence_listing_required": False,
    }


def test_pct_package_uses_required_order_and_six_description_parts():
    package = build_pct_package(_application(), _metadata())

    assert package["filing_order"] == list(PCT_ORDER)
    assert [item["heading"] for item in package["description"]["parts"]] == list(
        PCT_DESCRIPTION_HEADINGS
    )
    assert package["description"]["title"] == package["request"]["title"]
    assert package["request"]["official_form_generated"] is False
    assert package["request"]["applicants"][0]["nationality"] == "Example State"
    assert package["claims"]["numbers"] == [1, 2]
    assert package["abstract"]["word_count"] >= 50
    assert package["validation"]["blockers"] == []
    assert package["validation"]["can_submit"] is False


def test_pct_package_flags_missing_request_claims_abstract_best_mode_and_required_drawings():
    metadata = _metadata()
    metadata["applicants"] = [{"full_name": "Only a name"}]
    metadata["claims_text"] = "2. A claim with a gap."
    metadata["abstract_text"] = ""
    metadata["best_mode"] = ""
    metadata["drawings_required"] = True
    metadata["sequence_listing_required"] = True
    metadata["sequence_listing_file"] = "listing.txt"

    package = build_pct_package(_application(), metadata)
    blockers = " ".join(package["validation"]["blockers"])

    assert "Заявитель 1" in blockers
    assert "нумерацией" in blockers or "Claims" in blockers
    assert "Abstract" in blockers
    assert "наилучшим" in blockers
    assert "чертежи необходимы" in blockers
    assert "ST.26" in blockers
    assert package["validation"]["can_submit"] is False


def test_pct_package_detects_nonconsecutive_claim_numbers():
    metadata = _metadata()
    metadata["claims_text"] = "1. First claim.\n3. Third claim."

    package = build_pct_package(_application(), metadata)

    assert any("нумерованы последовательно" in item
               for item in package["validation"]["blockers"])


def test_pct_package_checks_abstract_length_and_drawing_reference():
    metadata = _metadata()
    metadata["abstract_text"] = "A short abstract."
    metadata["drawings_required"] = True
    metadata["drawing_figures"] = "Fig. 1, Fig. 2"
    metadata["abstract_figure"] = "Fig. 3"

    package = build_pct_package(_application(), metadata)
    warnings = " ".join(package["validation"]["warnings"])
    blockers = " ".join(package["validation"]["blockers"])

    assert "рекомендованный диапазон" in warnings
    assert "отсутствует в перечне Drawings" in blockers


def test_pct_markdown_contains_request_description_claims_abstract_and_drawings():
    package = build_pct_package(_application(), _metadata())
    markdown = render_pct_markdown(package)

    assert "## 1. Request" in markdown
    assert "## 2. Description" in markdown
    assert "## 3. Claims" in markdown
    assert "## 4. Abstract" in markdown
    assert "## 5. Drawings" in markdown
    assert "PCT/RO/101" in markdown
    assert "official" in markdown.lower()


def test_pct_docx_uses_a4_minimum_text_margins_and_15_spacing():
    package = build_pct_package(_application(), _metadata())
    content = build_pct_working_docx(package)
    assert content.startswith(b"PK")

    document = Document(BytesIO(content))
    section = document.sections[0]

    assert abs(section.page_width - Cm(21.0)) < 1000
    assert abs(section.page_height - Cm(29.7)) < 1000
    assert abs(section.top_margin - Cm(2.0)) < 1000
    assert abs(section.left_margin - Cm(2.5)) < 1000
    assert abs(section.right_margin - Cm(2.0)) < 1000
    assert abs(section.bottom_margin - Cm(2.0)) < 1000

    paragraphs = [item for item in document.paragraphs if item.text.strip()]
    full_text = "\n".join(item.text for item in paragraphs)
    assert "1. Request — completion sheet" in full_text
    assert "2. Description" in full_text
    assert "3. Claims" in full_text
    assert "4. Abstract" in full_text
    assert "5. Drawings" in full_text
    assert any(
        item.paragraph_format.line_spacing == 1.5
        for item in paragraphs
        if "Organic chemistry" in item.text
    )
    assert "INTERNAL CLAIMS EVIDENCE TRACEABILITY MATRIX" in full_text or any(
        "INTERNAL CLAIMS EVIDENCE TRACEABILITY MATRIX" in item.text
        for item in document.paragraphs
    )

    assert len(document.sections) == 5
    starts = [
        section._sectPr.find(qn("w:pgNumType"))
        for section in document.sections
    ]
    assert starts[0].get(qn("w:start")) == "1"
    assert starts[1].get(qn("w:start")) == "1"
    assert starts[2] is None
    assert starts[3].get(qn("w:start")) == "1"
    assert starts[4] is None

    description_line_numbering = document.sections[1]._sectPr.find(qn("w:lnNumType"))
    abstract_line_numbering = document.sections[2]._sectPr.find(qn("w:lnNumType"))
    assert description_line_numbering.get(qn("w:countBy")) == "5"
    assert description_line_numbering.get(qn("w:restart")) == "newPage"
    assert abstract_line_numbering is None

    for section in document.sections[:4]:
        assert " PAGE " in section.footer._element.xml


def test_pct_package_includes_claim_support_traceability_matrix():
    metadata = _metadata()
    metadata["claim_support_matrix"] = {
        "status": "complete_traceability",
        "total_claims": 2,
        "mapped_claims": 2,
        "unmapped_claims": 0,
        "invalid_reference_count": 0,
        "claims": [{
            "claim_number": 1,
            "status": "mapped_to_verified_facts",
            "supporting_examples": [{
                "example_number": 1,
                "compound_label": "CMP-0001",
            }],
            "evidence": [{
                "fact_id": "fact-1",
                "category": "synthesis",
                "source_ids": ["SRC-001"],
            }],
            "gaps": [],
            "invalid_references": [],
        }],
        "warnings": [],
        "scope_notice": "Traceability only; no legal sufficiency conclusion.",
        "can_confirm_legal_support": False,
    }
    package = build_pct_package(_application(), metadata)

    assert package["claim_support_matrix"]["mapped_claims"] == 2
    assert any("не означает" not in item and "прослеживаемости" in item.lower()
               for item in package["validation"]["warnings"])
    markdown = render_pct_markdown(package)
    assert "Claims evidence traceability" in markdown
    assert "fact-1" in markdown


def test_pct_package_warns_when_claim_support_matrix_is_missing_or_incomplete():
    metadata = _metadata()
    metadata["claim_support_matrix"] = {
        "status": "gaps_detected",
        "total_claims": 2,
        "mapped_claims": 1,
        "unmapped_claims": 1,
        "invalid_reference_count": 0,
        "claims": [],
        "warnings": ["Claim 2 has no evidence map."],
        "scope_notice": "Traceability only.",
        "can_confirm_legal_support": False,
    }
    package = build_pct_package(_application(), metadata)

    assert any("1 из 2 пунктов" in item
               for item in package["validation"]["warnings"])


def test_pct_package_rejects_invalid_application():
    with pytest.raises(ValueError, match="Некорректная структура"):
        build_pct_package({"sections": {}}, {})



def _minimal_st26_xml(quantity: int = 1) -> bytes:
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE ST26SequenceListing PUBLIC "-//WIPO//DTD Sequence Listing 1.3//EN" "ST26SequenceListing_V1_3.dtd">
<ST26SequenceListing dtdVersion="V1_3">
  <ApplicantFileReference>TEST-001</ApplicantFileReference>
  <ApplicantName>Applicant</ApplicantName>
  <InventionTitle>Example invention</InventionTitle>
  <SequenceTotalQuantity>{quantity}</SequenceTotalQuantity>
  <SequenceData sequenceIDNumber="1"/>
</ST26SequenceListing>
'''.encode("utf-8")


def test_st26_xml_precheck_accepts_well_formed_v13_structure():
    result = validate_st26_xml_precheck(
        _minimal_st26_xml(),
        filename="sequences.xml",
    )

    assert result["status"] == "precheck_passed"
    assert result["sequence_count"] == 1
    assert result["errors"] == []
    assert any("полная проверка dtd" in item.lower() for item in result["warnings"])


def test_st26_xml_precheck_rejects_bad_encoding_doctype_and_quantity():
    result = validate_st26_xml_precheck(
        _minimal_st26_xml(quantity=2),
        filename="sequences.xml",
    )

    assert result["status"] == "failed"
    assert any("SequenceTotalQuantity" in item for item in result["errors"])

    bad_xml = validate_st26_xml_precheck(b"<not-xml>", filename="bad.xml")
    assert bad_xml["status"] == "failed"
    assert any("DOCTYPE" in item for item in bad_xml["errors"])


def test_pct_package_keeps_drawing_files_and_sequence_precheck():
    metadata = _metadata()
    metadata["drawing_figures"] = "Fig. 1"
    metadata["drawing_files"] = [{
        "file_id": "file-123",
        "filename": "figure-1.png",
    }]
    metadata["sequence_listing_required"] = True
    metadata["sequence_listing_file"] = "sequences.xml"
    metadata["sequence_listing_validation"] = {
        "status": "precheck_passed",
        "sequence_count": 1,
        "errors": [],
        "warnings": ["Structural precheck only."],
    }

    package = build_pct_package(_application(), metadata)

    assert package["drawings"]["files"][0]["file_id"] == "file-123"
    assert package["drawings"]["files"][0]["figure_label"] == "Fig. 1"
    assert package["sequence_listing"]["precheck"]["status"] == "precheck_passed"
    assert any("предварительную структурную проверку" in item
               for item in package["validation"]["warnings"])


def test_pct_docx_embeds_uploaded_drawing_image():
    metadata = _metadata()
    metadata["drawing_figures"] = "Fig. 1"
    metadata["drawings_required"] = True
    metadata["drawing_files"] = [{
        "file_id": "file-123",
        "filename": "figure-1.png",
        "figure_label": "Fig. 1",
    }]
    package = build_pct_package(_application(), metadata)

    image_buffer = BytesIO()
    Image.new("RGB", (400, 300), "white").save(image_buffer, format="PNG")
    content = build_pct_working_docx(
        package,
        drawing_images=[{
            "file_id": "file-123",
            "name": "figure-1.png",
            "figure_label": "Fig. 1",
            "content": image_buffer.getvalue(),
        }],
    )
    document = Document(BytesIO(content))

    assert len(document.inline_shapes) == 1
    assert any(item.text == "Fig. 1" for item in document.paragraphs)
