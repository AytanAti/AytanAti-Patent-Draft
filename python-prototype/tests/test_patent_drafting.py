from modules.documents.patent_drafting import build_patent_draft


def _registry_record(record_id, number, compound_id, smiles):
    return {
        "id": record_id,
        "compound_number": number,
        "compound_id": compound_id,
        "record": {
            "compound_id": compound_id,
            "original_ids": [f"LAB-{number}"],
            "structure": {
                "canonical_smiles": smiles,
                "formula": "C7H8",
                "molecular_weight": 92.14,
            },
        },
    }


def _fact(fact_id, record_id, status, category, payload):
    return {
        "id": fact_id,
        "matched_compound_record_id": record_id,
        "review_status": status,
        "category": category,
        "fact": payload,
    }


def _markush(record_ids):
    return {
        "status": "draft_requires_expert_review",
        "scaffold_smarts": "c1ccccc1[*:1]",
        "method": {"mcs_atoms": 6, "mcs_bonds": 6},
        "selected_compounds": [
            {
                "record_id": record_id,
                "compound_id": f"CMP-{index}",
                "compound_number": index,
                "original_ids": [f"LAB-{index}"],
                "canonical_smiles": "Cc1ccccc1",
            }
            for index, record_id in enumerate(record_ids, start=1)
        ],
        "r_group_options": [{
            "r_group": "R1",
            "core_atom_index": 0,
            "attachment_bond": "SINGLE",
            "observed_options": [
                {
                    "label": "R1-1",
                    "smiles": "C[*:1]",
                    "supporting_compounds": [
                        {"record_id": record_ids[0], "compound_id": "CMP-1"}
                    ],
                },
                {
                    "label": "R1-2",
                    "smiles": "N[*:1]",
                    "supporting_compounds": [
                        {"record_id": record_ids[1], "compound_id": "CMP-2"}
                    ],
                },
            ],
        }],
        "observed_compound_patterns": [
            {
                "pattern": {"R1": "C[*:1]"},
                "supporting_compounds": [{"record_id": record_ids[0], "compound_id": "CMP-1"}],
            },
            {
                "pattern": {"R1": "N[*:1]"},
                "supporting_compounds": [{"record_id": record_ids[1], "compound_id": "CMP-2"}],
            },
        ],
        "experimental_support": {
            "selected_compound_count": len(record_ids),
            "distinct_structure_count": len(record_ids),
            "observed_pattern_count": 2,
        },
        "mapping_warnings": [],
    }


def test_draft_uses_only_verified_facts_linked_to_selected_compounds():
    records = [
        _registry_record("record-1", 1, "CMP-1", "Cc1ccccc1"),
        _registry_record("record-2", 2, "CMP-2", "Nc1ccccc1"),
        _registry_record("record-3", 3, "CMP-3", "Fc1ccccc1"),
    ]
    facts = [
        _fact(
            "fact-1",
            "record-1",
            "verified",
            "synthesis",
            {
                "description": "Crystallized from ethanol.",
                "reagents": ["ethanol"],
                "temperature": "25 °C",
                "sources": [{
                    "file_name": "lab-notes.pdf",
                    "page": 3,
                    "excerpt": "Crystallized from ethanol at 25 °C.",
                }],
            },
        ),
        _fact(
            "fact-2",
            "record-2",
            "pending",
            "characterization",
            {
                "method": "IR",
                "result": "1700 cm-1",
                "sources": [{"file_name": "pending.pdf", "page": 1}],
            },
        ),
        _fact(
            "fact-3",
            "record-3",
            "verified",
            "biological_activity",
            {
                "assay": "enzyme inhibition",
                "target": "EGFR",
                "endpoint": "IC50",
                "value_raw": "12.5 nM",
                "unit": "nM",
                "sources": [{"file_name": "other.pdf", "page": 4}],
            },
        ),
    ]

    draft = build_patent_draft("Test project", records, facts, _markush(["record-1", "record-2"]))

    assert draft["status"] == "draft_requires_expert_review"
    assert draft["data_coverage"]["selected_compounds"] == 2
    assert draft["data_coverage"]["verified_research_facts"] == 1
    assert draft["data_coverage"]["synthesis_facts"] == 1
    assert draft["data_coverage"]["characterization_facts"] == 0
    assert draft["data_coverage"]["biological_activity_facts"] == 0
    assert len(draft["sections"]["examples"]["items"]) == 2
    assert any("Crystallized from ethanol" in line for line in draft["sections"]["examples"]["items"][0]["paragraphs"])
    assert "pending.pdf" not in str(draft)
    assert "other.pdf" not in str(draft)
    assert draft["source_references"][0]["file_name"] == "lab-notes.pdf"
    assert draft["sections"]["claims"]["status"] == "claim_template_requires_patent_attorney"
    example = draft["sections"]["examples"]["items"][0]
    assert example["verified_fact_refs"][0]["fact_id"] == "fact-1"
    assert example["verified_fact_refs"][0]["category"] == "synthesis"
    assert "cross" not in draft["sections"]["claims"]["notice"].lower()


def test_draft_marks_missing_experimental_facts_and_claim_limitations():
    records = [
        _registry_record("record-1", 1, "CMP-1", "Cc1ccccc1"),
        _registry_record("record-2", 2, "CMP-2", "Nc1ccccc1"),
    ]

    draft = build_patent_draft(
        "Empty project",
        records,
        [],
        _markush(["record-1", "record-2"]),
    )

    assert draft["data_coverage"]["verified_research_facts"] == 0
    assert any("Нет подтверждённых" in item for item in draft["blocking_items"])
    assert any("изобретения" in item for item in draft["blocking_items"])
    assert "не подтверждены" in draft["sections"]["claims"]["not_supported_by_current_dataset"]


def test_unreviewed_table_activity_is_shown_separately_and_not_as_claim_support():
    record = _registry_record("record-1", 1, "CMP-1", "Cc1ccccc1")
    record["record"]["biological_activity"] = [{
        "assay": "USP1/UAF1 enzyme inhibition",
        "target": "USP1/UAF1",
        "endpoint": "IC50 class",
        "value": None,
        "value_raw": "B",
        "unit": "nM",
        "conditions": "Source-reported class",
        "sources": [{"file_name": "patent-table.csv", "row": 2}],
    }]

    draft = build_patent_draft(
        "Case 1",
        [record, _registry_record("record-2", 2, "CMP-2", "Nc1ccccc1")],
        [],
        _markush(["record-1", "record-2"]),
    )

    example = draft["sections"]["examples"]["items"][0]
    assert draft["data_coverage"]["unreviewed_table_observations"] == 1
    assert example["unreviewed_source_observations"][0]["review_status"] == "pending"
    assert any("ожидает экспертного подтверждения" in text for text in example["paragraphs"])
    assert any("Исходное значение: B" in text for text in example["paragraphs"])
    assert example["verified_fact_refs"] == []
    assert "patent-table.csv" in str(example["source_citations"])
    assert draft["data_coverage"]["biological_activity_facts"] == 0


def test_draft_rejects_missing_markush_scaffold_or_registry_records():
    records = [
        _registry_record("record-1", 1, "CMP-1", "Cc1ccccc1"),
        _registry_record("record-2", 2, "CMP-2", "Nc1ccccc1"),
    ]

    import pytest

    with pytest.raises(ValueError, match="Markush-предложение"):
        build_patent_draft("Test", records, [], {})

    with pytest.raises(ValueError, match="не найдены"):
        build_patent_draft(
            "Test",
            records,
            [],
            _markush(["missing-1", "missing-2"]),
        )


def test_draft_keeps_sources_attached_to_experimental_facts():
    records = [
        _registry_record("record-1", 1, "CMP-1", "Cc1ccccc1"),
        _registry_record("record-2", 2, "CMP-2", "Nc1ccccc1"),
    ]
    facts = [
        _fact(
            "fact-ir",
            "record-1",
            "verified",
            "characterization",
            {
                "method": "IR",
                "result": "C=O band at 1700 cm-1",
                "sources": [{
                    "file_name": "spectra.docx",
                    "row": 7,
                    "field_path": "Table 2",
                    "excerpt": "IR: 1700 cm-1 (C=O).",
                }],
            },
        ),
        _fact(
            "fact-activity",
            "record-1",
            "verified",
            "biological_activity",
            {
                "assay": "enzyme inhibition",
                "target": "EGFR",
                "endpoint": "IC50",
                "value_raw": "12.5 nM",
                "unit": "nM",
                "conditions": "37 °C, 30 min",
                "sources": [{
                    "file_name": "activity.xlsx",
                    "sheet": "Results",
                    "row": 5,
                    "excerpt": "IC50 = 12.5 nM",
                }],
            },
        ),
    ]

    draft = build_patent_draft(
        "Test project", records, facts, _markush(["record-1", "record-2"])
    )

    example = draft["sections"]["examples"]["items"][0]
    assert any("Метод: IR" in paragraph for paragraph in example["paragraphs"])
    assert any("Исходное значение: 12.5 nM" in paragraph for paragraph in example["paragraphs"])
    assert any("spectra.docx" in source["file_name"] for source in draft["source_references"])
    assert any("activity.xlsx" in source["file_name"] for source in draft["source_references"])



def test_draft_includes_only_verified_prior_art_and_project_context():
    records = [
        _registry_record("record-1", 1, "CMP-1", "Cc1ccccc1"),
        _registry_record("record-2", 2, "CMP-2", "Nc1ccccc1"),
    ]
    context = {
        "invention_title": "Substituted aromatic compounds",
        "technical_field": "Organic chemistry and medicinal chemistry.",
        "technical_problem": "A test technical problem.",
        "proposed_solution": "A test proposed solution.",
        "intended_use": "A stated research use.",
        "target_jurisdiction": "PCT / международная заявка",
        "prior_art_references": [
            {
                "publication_number": "WO2026000001A1",
                "title": "Verified patent publication",
                "publication_date": "2026-01-15",
                "source_url": "https://patents.example.org/WO2026000001A1",
                "disclosure_summary": "Discloses a related heteroaromatic scaffold.",
                "relevance": "Relevant for comparison of the core scaffold.",
                "review_status": "verified",
            },
            {
                "publication_number": "US2026000002A1",
                "title": "Unreviewed patent publication",
                "publication_date": "2026-02-01",
                "source_url": "https://patents.example.org/US2026000002A1",
                "disclosure_summary": "This has not been reviewed.",
                "relevance": "Pending.",
                "review_status": "pending",
            },
        ],
    }

    draft = build_patent_draft(
        "Test project", records, [], _markush(["record-1", "record-2"]),
        patent_context=context,
    )

    assert draft["sections"]["technical_field"]["paragraphs"][0] == context["technical_field"]
    assert any("техническая проблема" in item.lower() for item in draft["sections"]["summary"]["paragraphs"])
    assert any("предлагаемое решение" in item.lower() for item in draft["sections"]["summary"]["paragraphs"])
    assert draft["target_jurisdiction"] == context["target_jurisdiction"]
    background = draft["sections"]["background"]["paragraphs"]
    assert len(background) == 1
    assert "WO2026000001A1" in background[0]["text"]
    assert "US2026000002A1" not in str(background)
    assert draft["verified_prior_art_count"] == 1
    assert "полнота поиска" in " ".join(draft["blocking_items"]).lower()
    assert "US2026000002A1" in str(draft["prior_art_references"])
