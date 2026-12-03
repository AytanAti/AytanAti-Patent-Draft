from __future__ import annotations

import json
from io import BytesIO, StringIO

import pandas as pd
import pytest
from docx import Document


rdkit = pytest.importorskip("rdkit")
from rdkit import Chem

from modules.chemistry.activity_analysis import (
    group_activity_records,
    list_activity_profiles,
)
from modules.chemistry.markush_analysis import build_markush_proposal
from modules.chemistry.registry import sdf_records_to_compound_records
from modules.chemistry.sdf_reader import read_sdf
from modules.chemistry.table_import import table_rows_to_compound_records
from modules.documents.application_assembly import assemble_patent_application
from modules.documents.claim_support import build_claim_support_matrix
from modules.documents.docx_export import build_patent_application_docx
from modules.documents.patent_drafting import build_patent_draft
from modules.documents.pct_export import build_pct_working_docx
from modules.documents.pct_template import build_pct_package, render_pct_markdown
from modules.documents.tabular_reader import read_table
from modules.documents.text_reader import read_document_segments
from modules.integration.matching import resolve_compound_match
from modules.llm.document_extraction import extract_document_research
from modules.projects.store import (
    add_extraction_result,
    add_project_file,
    create_project,
    init_db,
    list_compound_records,
    list_extraction_results,
    list_research_facts,
    merge_compound_record,
    persist_research_facts,
    review_research_fact,
    save_compound_records,
    update_compound_validation_status,
)


def _build_sdf(tmp_path) -> bytes:
    compounds = [
        ("SAMPLE-1", "COc1ccc(N)cc1"),
        ("SAMPLE-2", "CCc1ccc(Cl)cc1"),
        ("SAMPLE-3", "Fc1ccc(C)cc1"),
    ]
    path = tmp_path / "synthetic_demo_compounds.sdf"
    writer = Chem.SDWriter(str(path))
    for sample_id, smiles in compounds:
        molecule = Chem.MolFromSmiles(smiles)
        assert molecule is not None
        molecule.SetProp("_Name", sample_id)
        molecule.SetProp("Compound_ID", sample_id)
        writer.write(molecule)
    writer.close()
    return path.read_bytes()


def _build_lab_docx() -> tuple[bytes, list[str]]:
    """Create explicitly synthetic text fixtures, not experimental results."""
    paragraphs = [
        "DEMO FIXTURE ONLY — SAMPLE-1: synthetic preparation record for pipeline testing; no real experiment.",
        "DEMO FIXTURE ONLY — SAMPLE-2: synthetic preparation record for pipeline testing; no real experiment.",
        "DEMO FIXTURE ONLY — SAMPLE-3: synthetic preparation record for pipeline testing; no real experiment.",
        "DEMO FIXTURE ONLY — SAMPLE-1: synthetic activity record; IC50 12.5 uM in the test fixture.",
        "DEMO FIXTURE ONLY — SAMPLE-2: synthetic activity record; IC50 34.0 uM in the test fixture.",
        "DEMO FIXTURE ONLY — SAMPLE-3: synthetic activity record; IC50 > 100 uM in the test fixture.",
    ]
    document = Document()
    document.add_heading("Synthetic end-to-end test fixture", level=1)
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue(), paragraphs


def _fake_extraction_payload(paragraphs: list[str]) -> dict:
    synthesis = []
    activity = []
    for index, sample_id in enumerate(("SAMPLE-1", "SAMPLE-2", "SAMPLE-3"), start=1):
        synthesis.append({
            "compound_id": sample_id,
            "description": "Synthetic test fixture only; not a laboratory synthesis result.",
            "evidence": [{
                "segment_id": f"para_{index + 1:04d}",
                "quote": paragraphs[index - 1],
            }],
        })
        activity_index = index + 3
        value = (12.5, 34.0, 100.0)[index - 1]
        qualifier = (None, None, ">")[index - 1]
        value_raw = ("12.5", "34.0", "> 100")[index - 1]
        activity.append({
            "compound_id": sample_id,
            "assay": "enzyme inhibition",
            "target": "EGFR",
            "endpoint": "IC50",
            "value": value,
            "value_raw": value_raw,
            "qualifier": qualifier,
            "unit": "uM",
            "conditions": "37 C, 30 min",
            "evidence": [{
                "segment_id": f"para_{activity_index + 1:04d}",
                "quote": paragraphs[activity_index - 1],
            }],
        })
    return {
        "synthesis": synthesis,
        "characterization": [],
        "biological_activity": activity,
    }


def _pct_metadata(claims_text: str, support_matrix: dict) -> dict:
    return {
        "invention_title": "Substituted Aromatic Compounds",
        "receiving_office": "Synthetic Test Receiving Office",
        "filing_language": "English",
        "abstract_language": "English",
        "international_searching_authority": "Synthetic Test ISA",
        "applicants": [{
            "full_name": "Synthetic Test Applicant Ltd.",
            "address": "1 Test Street, Test City",
            "nationality": "Test State",
            "residence": "Test State",
        }],
        "inventors": [{
            "full_name": "Synthetic Inventor",
            "address": "2 Test Street, Test City",
        }],
        "agent_name": "Synthetic Test Agent",
        "agent_address": "3 Test Street, Test City",
        "priority_claimed": False,
        "signer_name": "Synthetic Test Signatory",
        "signature_confirmed": True,
        "best_mode": (
            "For this synthetic software fixture, the selected example records "
            "are used only to exercise document assembly; no laboratory method is asserted."
        ),
        "industrial_applicability": (
            "The synthetic fixture exercises document preparation only and does not "
            "assert any real industrial application or technical effect."
        ),
        "claims_text": claims_text,
        "abstract_text": (
            "This synthetic test document describes a software workflow for collecting "
            "chemical structure records, linking biological activity tables, extracting "
            "source-referenced laboratory statements, and assembling a traceable patent "
            "application working draft. Demonstration structures and measurements are "
            "fictional fixtures and are not experimental evidence. The workflow retains "
            "compound identifiers, source locations, expert review states, and explicit "
            "links between claim text, examples, and verified records. The output is "
            "intended solely for automated integration testing and does not represent "
            "a patentable invention, validated assay, or scientific conclusion."
        ),
        "drawings_required": False,
        "drawing_figures": "",
        "abstract_figure": "",
        "sequence_listing_required": False,
        "claim_support_matrix": support_matrix,
    }


def test_synthetic_dataset_runs_from_sdf_and_csv_to_pct_docx(tmp_path, monkeypatch):
    """Exercise the integrated data path with valid structures and synthetic evidence."""
    db_path = tmp_path / "workflow.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project(
        "Synthetic end-to-end workflow",
        "Automated integration test only; contains no real experimental results.",
        db_path=db_path,
    )

    # 1. Upload and parse valid SDF structures into the project registry.
    sdf_bytes = _build_sdf(tmp_path)
    sdf_file, sdf_created = add_project_file(
        project["id"],
        "synthetic_demo_compounds.sdf",
        sdf_bytes,
        mime_type="chemical/x-mdl-sdfile",
        db_path=db_path,
        storage_root=storage_root,
    )
    assert sdf_created is True
    sdf_records = read_sdf(BytesIO(sdf_bytes))
    assert len(sdf_records) == 3
    registry_payloads = sdf_records_to_compound_records(
        sdf_records,
        source_file_id=sdf_file["id"],
        source_file_name=sdf_file["original_name"],
    )
    saved_records = save_compound_records(
        project["id"], registry_payloads, db_path=db_path
    )
    assert [item["compound_id"] for item in saved_records] == [
        "CMP-0001", "CMP-0002", "CMP-0003"
    ]
    assert all(item["record"]["structure"]["inchi_key"] for item in saved_records)

    # 2. Upload and map the activity table; exact identity must merge into SDF records.
    csv_payload = (
        "Sample_ID,SMILES,Assay,Target,Endpoint,Value,Unit,Conditions\n"
        "SAMPLE-1,Nc1ccc(OC)cc1,enzyme inhibition,EGFR,IC50,12.5,uM,37 C 30 min\n"
        "SAMPLE-2,Clc1ccc(CC)cc1,enzyme inhibition,EGFR,IC50,34.0,uM,37 C 30 min\n"
        "SAMPLE-3,Cc1ccc(F)cc1,enzyme inhibition,EGFR,IC50,> 100,uM,37 C 30 min\n"
    ).encode("utf-8")
    csv_file, csv_created = add_project_file(
        project["id"],
        "synthetic_demo_activity.csv",
        csv_payload,
        mime_type="text/csv",
        db_path=db_path,
        storage_root=storage_root,
    )
    assert csv_created is True
    dataframe = read_table(BytesIO(csv_payload), "csv")
    incoming, skipped_rows = table_rows_to_compound_records(
        dataframe.to_dict(orient="records"),
        {
            "compound_id": "Sample_ID",
            "smiles": "SMILES",
            "assay": "Assay",
            "target": "Target",
            "endpoint": "Endpoint",
            "value": "Value",
            "unit": "Unit",
            "conditions": "Conditions",
        },
        source_file_id=csv_file["id"],
        source_file_name=csv_file["original_name"],
    )
    assert skipped_rows == []
    assert len(incoming) == 3

    before_merge = list_compound_records(project["id"], db_path=db_path)
    match_results = []
    for item in incoming:
        match = resolve_compound_match(item, before_merge)
        match_results.append(match["status"])
        assert match["status"] == "matched"
        merge_compound_record(
            project["id"], match["candidate_id"], item, db_path=db_path
        )
    assert match_results == ["matched", "matched", "matched"]

    # A shared ID with a different structure must not be silently merged.
    conflict_candidate = dict(incoming[0])
    conflict_candidate["structure"] = {
        **incoming[0]["structure"],
        "canonical_smiles": "CCO",
        "inchi_key": "LFQSCWFLJHTTHZ-UHFFFAOYSA-N",
    }
    assert resolve_compound_match(conflict_candidate, before_merge)["status"] == "conflict"

    records = list_compound_records(project["id"], db_path=db_path)
    assert len(records) == 3
    assert all(len(item["record"]["biological_activity"]) == 1 for item in records)
    for record in records:
        update_compound_validation_status(
            project["id"], record["id"], "verified", db_path=db_path
        )
    records = list_compound_records(project["id"], db_path=db_path)

    # 3. Run strict-profile activity analysis; the censored result is not classified.
    profiles = list_activity_profiles(records)
    assert len(profiles) == 1
    activity_result = group_activity_records(
        records,
        profiles[0]["key"],
        strong_cutoff=20,
        moderate_cutoff=50,
        direction="lower_is_better",
    )
    assert len(activity_result["groups"]["strong_activity"]) == 1
    assert len(activity_result["groups"]["moderate_activity"]) == 1
    assert len(activity_result["excluded"]) == 1

    # 4. Extract source-traceable facts from a DOCX fixture using a deterministic client.
    lab_docx_bytes, paragraphs = _build_lab_docx()
    lab_file, lab_created = add_project_file(
        project["id"],
        "synthetic_demo_lab_notes.docx",
        lab_docx_bytes,
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        db_path=db_path,
        storage_root=storage_root,
    )
    assert lab_created is True
    segments = read_document_segments(BytesIO(lab_docx_bytes), "docx")
    assert len(segments) == 7  # heading + six source paragraphs

    class FakeClient:
        def generate(self, prompt: str) -> str:
            return json.dumps(
                _fake_extraction_payload(paragraphs),
                ensure_ascii=False,
            )

    monkeypatch.setattr(
        "modules.llm.document_extraction.create_llm_client",
        lambda: (FakeClient(), "synthetic-test-provider"),
    )
    extracted = extract_document_research(
        segments,
        source_file_id=lab_file["id"],
        source_file_name=lab_file["original_name"],
    )
    assert extracted["status"] == "extracted"
    assert extracted["rejected_claims"] == 0
    assert len(extracted["data"]["synthesis"]) == 3
    assert len(extracted["data"]["biological_activity"]) == 3

    extraction_record = add_extraction_result(
        project["id"],
        lab_file["id"],
        "document_research",
        extracted,
        db_path=db_path,
    )
    persisted_facts = persist_research_facts(
        project["id"], extraction_record["id"], db_path=db_path
    )
    assert len(persisted_facts) == 6
    assert all(item["match_status"] == "matched" for item in persisted_facts)
    assert all(item["review_status"] == "pending" for item in persisted_facts)

    verified_facts = [
        review_research_fact(
            project["id"],
            item["id"],
            "verified",
            db_path=db_path,
        )
        for item in persisted_facts
    ]
    assert all(item["review_status"] == "verified" for item in verified_facts)
    assert all(item["fact"]["sources"][0]["file_id"] == lab_file["id"]
               for item in verified_facts)

    # 5. Generate and store an evidence-bounded Markush proposal.
    records = list_compound_records(project["id"], db_path=db_path)
    markush = build_markush_proposal(records)
    assert len(markush["selected_compounds"]) == 3
    assert markush["experimental_support"]["observed_pattern_count"] == 3
    scope_options = {item["id"]: item for item in markush["scope_variants"]}
    assert scope_options["observed_combinations_only"]["combination_count"] == 3
    assert scope_options["independent_observed_r_groups"]["combination_count"] == 9
    assert scope_options["independent_observed_r_groups"]["unobserved_combination_count"] == 6
    markush_record = add_extraction_result(
        project["id"], None, "markush_proposal", markush, db_path=db_path
    )
    restored_markush = list_extraction_results(
        project["id"],
        extraction_type="markush_proposal",
        db_path=db_path,
    )[0]["result"]
    assert restored_markush["scaffold_smarts"] == markush["scaffold_smarts"]

    # 6. Build patent draft and assemble indexed Examples and references.
    patent_context = {
        "invention_title": "Substituted Aromatic Compounds",
        "technical_field": "Synthetic software fixture for a chemistry patent workflow.",
        "technical_problem": "Demonstrate end-to-end traceability of structured chemistry records.",
        "proposed_solution": "Connect identifiers, source documents, examples and review states.",
        "intended_use": "Automated integration testing only.",
        "target_jurisdiction": "PCT",
        "prior_art_references": [],
    }
    facts = list_research_facts(project["id"], db_path=db_path, limit=20000)
    patent_draft = build_patent_draft(
        project_name=project["name"],
        compound_records=records,
        research_facts=facts,
        markush_proposal=restored_markush,
        patent_context=patent_context,
    )
    assert patent_draft["data_coverage"]["selected_compounds"] == 3
    assert patent_draft["data_coverage"]["verified_research_facts"] == 6
    assert len(patent_draft["sections"]["examples"]["items"]) == 3
    assert all(item["verified_fact_refs"] for item in patent_draft["sections"]["examples"]["items"])
    assert len(patent_draft["sections"]["claims"]["scope_variants"]) == 2
    description_text = " ".join(
        item["text"] for item in patent_draft["sections"]["detailed_description"]["paragraphs"]
    )
    assert "Вариант объёма Markush" in description_text
    assert "без прямого подтверждения остаются 6" in description_text

    saved_draft = add_extraction_result(
        project["id"], None, "patent_draft", patent_draft, db_path=db_path
    )
    assert saved_draft["status"] == "success"
    application = assemble_patent_application(patent_draft)
    assert len(application["compound_index"]) == 3
    assert all(item["source_ids"] for item in next(
        section for section in application["sections"] if section["key"] == "examples"
    )["items"])

    # 7. Tie two applicant-entered Claims to their exact Examples and verified facts.
    claims_text = (
        "1. A substituted aromatic compound represented by formula (I), "
        "wherein substituents are selected from the observed examples.\n"
        "2. The compound of claim 1, wherein the selected substituent pattern "
        "corresponds to a specifically prepared example."
    )
    example_items = next(
        section for section in application["sections"] if section["key"] == "examples"
    )["items"]
    mappings = []
    for claim_number, example in enumerate(example_items[:2], start=1):
        mappings.append({
            "claim_number": claim_number,
            "example_numbers": [example["example_number"]],
            "fact_ids": [example["verified_fact_refs"][0]["fact_id"]],
            "rationale": "Synthetic test mapping for traceability validation only.",
        })
    support_matrix = build_claim_support_matrix(
        application,
        claims_text,
        mappings,
    )
    assert support_matrix["status"] == "complete_traceability"
    assert support_matrix["mapped_claims"] == 2

    mapping_record = add_extraction_result(
        project["id"],
        None,
        "pct_claim_support_mapping",
        {"claims_text": claims_text, "mappings": mappings},
        status="success",
        db_path=db_path,
    )
    assert mapping_record["result"]["mappings"] == mappings

    # 8. Build PCT working package and inspect Markdown + editable DOCX outputs.
    metadata = _pct_metadata(claims_text, support_matrix)
    pct_package = build_pct_package(application, metadata)
    assert pct_package["claims"]["numbers"] == [1, 2]
    assert pct_package["claim_support_matrix"]["mapped_claims"] == 2
    assert pct_package["validation"]["can_submit"] is False
    pct_record = add_extraction_result(
        project["id"],
        None,
        "pct_package",
        pct_package,
        status=pct_package["validation"]["status"],
        db_path=db_path,
    )
    restored_pct_package = list_extraction_results(
        project["id"],
        extraction_type="pct_package",
        db_path=db_path,
    )[0]["result"]
    assert restored_pct_package["claim_support_matrix"]["mapped_claims"] == 2
    assert pct_record["result"]["claims"]["numbers"] == [1, 2]

    pct_markdown = render_pct_markdown(pct_package)
    assert "Claims evidence traceability" in pct_markdown
    assert "mapped_to_verified_facts" in pct_markdown
    assert "Вариант объёма Markush" in pct_markdown
    pct_docx_bytes = build_pct_working_docx(pct_package)
    pct_document = Document(BytesIO(pct_docx_bytes))
    pct_text = "\n".join(paragraph.text for paragraph in pct_document.paragraphs)
    assert "Description" in pct_text
    assert "Claim 1: mapped_to_verified_facts" in pct_text
    assert "Вариант объёма Markush" in pct_text
    assert "fact" in pct_text.lower()
    assert len(pct_docx_bytes) > 5000

    # 9. Also ensure the universal application DOCX is readable.
    universal_docx = build_patent_application_docx(application)
    universal_document = Document(BytesIO(universal_docx))
    universal_text = "\n".join(paragraph.text for paragraph in universal_document.paragraphs)
    universal_tables = "\n".join(
        cell.text
        for table in universal_document.tables
        for row in table.rows
        for cell in row.cells
    )
    assert "Example 1 — CMP-0001" in universal_text
    assert "Вариант объёма Markush" in universal_text
    assert "SRC-001" in universal_text + "\n" + universal_tables

    # 10. Verify the expected project artefacts survived persistence.
    assert len(list_research_facts(project["id"], review_status="verified", db_path=db_path)) == 6
    assert list_extraction_results(
        project["id"], extraction_type="patent_draft", db_path=db_path
    )
    assert list_extraction_results(
        project["id"], extraction_type="pct_package", db_path=db_path
    )
    assert markush_record["extraction_type"] == "markush_proposal"
