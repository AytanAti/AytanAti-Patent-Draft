import pytest

from modules.projects.store import (
    add_extraction_result,
    add_project_file,
    create_project,
    get_project_file_path,
    get_project_stats,
    init_db,
    list_extraction_results,
    list_project_files,
    list_projects,
    list_research_facts,
    persist_research_facts,
    review_research_fact,
    save_compound_record,
    get_compound_record,
    update_project_file_status,
)


def test_create_and_list_projects(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)

    project = create_project("  Patent project  ", "description", db_path)
    projects = list_projects(db_path)

    assert project["name"] == "Patent project"
    assert len(projects) == 1
    assert projects[0]["id"] == project["id"]


def test_project_file_is_saved_and_duplicate_is_not_recreated(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("Test project", db_path=db_path)

    content = b"example source file"
    first, created_first = add_project_file(
        project["id"],
        "source.pdf",
        content,
        db_path=db_path,
        storage_root=storage_root,
    )
    second, created_second = add_project_file(
        project["id"],
        "renamed.pdf",
        content,
        db_path=db_path,
        storage_root=storage_root,
    )

    assert created_first is True
    assert created_second is False
    assert first["id"] == second["id"]
    assert get_project_file_path(
        first["id"], db_path=db_path, storage_root=storage_root
    ).read_bytes() == content
    assert len(list_project_files(project["id"], db_path)) == 1


def test_project_stats_reflect_saved_records_and_errors(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("Test project", db_path=db_path)

    sdf, _ = add_project_file(
        project["id"], "molecules.sdf", b"sdf content",
        db_path=db_path, storage_root=storage_root,
    )
    csv_file, _ = add_project_file(
        project["id"], "results.csv", b"a,b\n1,2",
        db_path=db_path, storage_root=storage_root,
    )

    update_project_file_status(sdf["id"], "processed", record_count=4, db_path=db_path)
    update_project_file_status(
        csv_file["id"], "failed", error_message="invalid csv", db_path=db_path
    )
    add_extraction_result(
        project["id"], sdf["id"], "sdf_records", {"record_count": 4}, db_path=db_path
    )

    stats = get_project_stats(project["id"], db_path=db_path)

    assert stats["file_count"] == 2
    assert stats["sdf_records"] == 4
    assert stats["table_rows"] == 0
    assert stats["processed_files"] == 1
    assert stats["failed_files"] == 1
    assert stats["successful_extractions"] == 1


def test_extraction_results_are_json_round_tripped(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)
    project = create_project("Test project", db_path=db_path)

    add_extraction_result(
        project["id"],
        None,
        "test",
        {"name": "соединение", "value": 1.25},
        db_path=db_path,
    )
    results = list_extraction_results(project["id"], db_path=db_path)

    assert results[0]["result"]["name"] == "соединение"
    assert results[0]["result"]["value"] == 1.25


def test_empty_project_name_is_rejected(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)

    with pytest.raises(ValueError, match="Название проекта"):
        create_project("   ", db_path=db_path)



def test_unsupported_file_extension_is_rejected(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("Test project", db_path=db_path)

    with pytest.raises(ValueError, match="Неподдерживаемый формат"):
        add_project_file(
            project["id"],
            "payload.exe",
            b"not an allowed input",
            db_path=db_path,
            storage_root=storage_root,
        )


def test_extraction_cannot_reference_file_from_another_project(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project_one = create_project("Project one", db_path=db_path)
    project_two = create_project("Project two", db_path=db_path)
    source_file, _ = add_project_file(
        project_one["id"],
        "source.pdf",
        b"pdf-like bytes",
        db_path=db_path,
        storage_root=storage_root,
    )

    with pytest.raises(ValueError, match="указанном проекте"):
        add_extraction_result(
            project_two["id"],
            source_file["id"],
            "document_text",
            {"text": "test"},
            db_path=db_path,
        )



def test_compound_records_receive_sequential_project_numbers(tmp_path):
    from modules.projects.store import save_compound_records, list_compound_records

    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)
    project = create_project("Chemistry project", db_path=db_path)

    first = save_compound_records(
        project["id"],
        [{"compound_id": "", "structure": {"canonical_smiles": "CCO"}}],
        db_path=db_path,
    )
    second = save_compound_records(
        project["id"],
        [{"compound_id": "", "structure": {"canonical_smiles": "CCN"}}],
        db_path=db_path,
    )
    saved = list_compound_records(project["id"], db_path=db_path)

    assert first[0]["compound_number"] == 1
    assert first[0]["compound_id"] == "CMP-0001"
    assert second[0]["compound_number"] == 2
    assert second[0]["compound_id"] == "CMP-0002"
    assert [item["compound_number"] for item in saved] == [1, 2]


def test_compound_record_source_must_belong_to_same_project(tmp_path):
    from modules.projects.store import save_compound_records

    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project_one = create_project("Project one", db_path=db_path)
    project_two = create_project("Project two", db_path=db_path)
    source_file, _ = add_project_file(
        project_one["id"], "molecules.sdf", b"sdf bytes",
        db_path=db_path, storage_root=storage_root,
    )

    with pytest.raises(ValueError, match="Источник соединения"):
        save_compound_records(
            project_two["id"],
            [{
                "compound_id": "",
                "sources": [{
                    "file_id": source_file["id"],
                    "file_name": "molecules.sdf",
                    "record_index": 1,
                }],
            }],
            db_path=db_path,
        )


def test_compound_review_status_is_persisted_and_counted(tmp_path):
    from modules.projects.store import (
        save_compound_records,
        update_compound_validation_status,
    )

    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)
    project = create_project("Review project", db_path=db_path)
    saved = save_compound_records(
        project["id"],
        [{"compound_id": "", "structure": {"canonical_smiles": "CCO"}}],
        db_path=db_path,
    )[0]

    updated = update_compound_validation_status(
        project["id"], saved["id"], "verified", db_path=db_path
    )
    stats = get_project_stats(project["id"], db_path=db_path)

    assert updated["record"]["validation_status"] == "verified"
    assert stats["compound_records"] == 1
    assert stats["compounds_pending_review"] == 0


def test_compound_record_batch_is_atomic_on_invalid_source(tmp_path):
    from modules.projects.store import save_compound_records, list_compound_records

    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)
    project = create_project("Atomic import", db_path=db_path)

    with pytest.raises(ValueError, match="Источник соединения"):
        save_compound_records(
            project["id"],
            [
                {"compound_id": "", "structure": {"canonical_smiles": "CCO"}},
                {
                    "compound_id": "",
                    "sources": [{
                        "file_id": "not-a-file",
                        "file_name": "missing.sdf",
                        "record_index": 2,
                    }],
                },
            ],
            db_path=db_path,
        )

    assert list_compound_records(project["id"], db_path=db_path) == []



def test_compound_source_reference_is_preserved_in_registry(tmp_path):
    from modules.projects.store import save_compound_records, list_compound_records

    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("Source traceability", db_path=db_path)
    source_file, _ = add_project_file(
        project["id"], "molecules.sdf", b"sdf bytes",
        db_path=db_path, storage_root=storage_root,
    )

    save_compound_records(
        project["id"],
        [{
            "compound_id": "",
            "structure": {"canonical_smiles": "CCO", "formula": "C2H6O"},
            "sources": [{
                "file_id": source_file["id"],
                "file_name": "molecules.sdf",
                "record_index": 3,
                "field_path": "structure.canonical_smiles",
                "excerpt": "ethanol",
            }],
        }],
        db_path=db_path,
    )
    saved = list_compound_records(project["id"], db_path=db_path)[0]
    source = saved["record"]["sources"][0]

    assert source["file_id"] == source_file["id"]
    assert source["record_index"] == 3
    assert source["field_path"] == "structure.canonical_smiles"



def test_merge_compound_record_appends_source_and_original_id(tmp_path):
    from modules.projects.store import (
        save_compound_records, merge_compound_record, list_compound_records
    )

    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("Merge project", db_path=db_path)
    file_one, _ = add_project_file(
        project["id"], "one.sdf", b"one", db_path=db_path, storage_root=storage_root
    )
    file_two, _ = add_project_file(
        project["id"], "two.sdf", b"two", db_path=db_path, storage_root=storage_root
    )

    saved = save_compound_records(
        project["id"],
        [{
            "compound_id": "",
            "original_ids": ["CMP-01"],
            "structure": {"canonical_smiles": "CCO"},
            "sources": [{"file_id": file_one["id"], "file_name": "one.sdf", "record_index": 1}],
        }],
        db_path=db_path,
    )[0]

    merged = merge_compound_record(
        project["id"],
        saved["id"],
        {
            "compound_id": "",
            "original_ids": ["CMP-01", "OLD-ETHANOL"],
            "structure": {"canonical_smiles": "CCO", "formula": "C2H6O"},
            "sources": [{"file_id": file_two["id"], "file_name": "two.sdf", "record_index": 4}],
        },
        db_path=db_path,
    )
    rows = list_compound_records(project["id"], db_path=db_path)

    assert len(rows) == 1
    assert merged["record"]["original_ids"] == ["CMP-01", "OLD-ETHANOL"]
    assert merged["record"]["structure"]["formula"] == "C2H6O"
    assert len(merged["record"]["sources"]) == 2


def test_merge_compound_record_rejects_conflicting_structure(tmp_path):
    from modules.projects.store import save_compound_records, merge_compound_record

    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)
    project = create_project("Conflict project", db_path=db_path)
    saved = save_compound_records(
        project["id"],
        [{"compound_id": "", "structure": {"canonical_smiles": "CCO"}}],
        db_path=db_path,
    )[0]

    with pytest.raises(ValueError, match="Конфликт структуры"):
        merge_compound_record(
            project["id"], saved["id"],
            {"compound_id": "", "structure": {"canonical_smiles": "CCN"}},
            db_path=db_path,
        )


def test_document_facts_are_saved_matched_and_verified_into_compound_record(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("Research project", db_path=db_path)
    source_file, _ = add_project_file(
        project["id"],
        "paper.pdf",
        b"source pdf bytes",
        db_path=db_path,
        storage_root=storage_root,
    )
    compound = save_compound_record(
        project["id"],
        {
            "compound_id": "CMP-0001",
            "original_ids": ["CPD-17"],
            "structure": {},
        },
        db_path=db_path,
    )
    extraction = add_extraction_result(
        project["id"],
        source_file["id"],
        "document_research",
        {
            "provider": "test-provider",
            "data": {
                "synthesis": [{
                    "compound_id": "cpd-17",
                    "description": "The material was crystallized.",
                    "sources": [{
                        "file_id": source_file["id"],
                        "file_name": "paper.pdf",
                        "page": 2,
                        "excerpt": "The material was crystallized.",
                    }],
                }],
                "characterization": [],
                "biological_activity": [],
            },
        },
        db_path=db_path,
    )

    facts = persist_research_facts(
        project["id"], extraction["id"], db_path=db_path
    )

    assert len(facts) == 1
    assert facts[0]["match_status"] == "matched"
    assert facts[0]["matched_compound_record_id"] == compound["id"]
    assert facts[0]["review_status"] == "pending"
    assert facts[0]["fact"]["sources"][0]["page"] == 2

    reviewed = review_research_fact(
        project["id"],
        facts[0]["id"],
        "verified",
        db_path=db_path,
    )
    updated_compound = get_compound_record(
        project["id"], compound["id"], db_path=db_path
    )

    assert reviewed["review_status"] == "verified"
    assert len(updated_compound["record"]["synthesis"]) == 1
    assert updated_compound["record"]["synthesis"][0]["compound_id"] == "cpd-17"


def test_research_fact_requires_compound_link_before_verification(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("Research project", db_path=db_path)
    source_file, _ = add_project_file(
        project["id"],
        "paper.docx",
        b"source docx bytes",
        db_path=db_path,
        storage_root=storage_root,
    )
    compound = save_compound_record(
        project["id"],
        {"compound_id": "CMP-0001", "original_ids": ["CPD-42"]},
        db_path=db_path,
    )
    extraction = add_extraction_result(
        project["id"],
        source_file["id"],
        "document_research",
        {
            "data": {
                "synthesis": [{
                    "description": "A reaction was performed.",
                    "sources": [{
                        "file_id": source_file["id"],
                        "file_name": "paper.docx",
                        "excerpt": "A reaction was performed.",
                    }],
                }],
                "characterization": [],
                "biological_activity": [],
            },
        },
        db_path=db_path,
    )
    fact = persist_research_facts(
        project["id"], extraction["id"], db_path=db_path
    )[0]

    assert fact["match_status"] == "unmatched"
    with pytest.raises(ValueError, match="сначала свяжите"):
        review_research_fact(
            project["id"], fact["id"], "verified", db_path=db_path
        )

    assigned = review_research_fact(
        project["id"],
        fact["id"],
        "pending",
        matched_compound_record_id=compound["id"],
        db_path=db_path,
    )
    assert assigned["match_status"] == "manual"
    verified = review_research_fact(
        project["id"],
        fact["id"],
        "verified",
        db_path=db_path,
    )
    assert verified["review_status"] == "verified"


def test_research_fact_matching_flags_ambiguous_and_conflicting_ids(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("Research project", db_path=db_path)
    source_file, _ = add_project_file(
        project["id"],
        "paper.pdf",
        b"source pdf bytes",
        db_path=db_path,
        storage_root=storage_root,
    )
    save_compound_record(
        project["id"],
        {"compound_id": "CMP-0001", "original_ids": ["CPD-17"]},
        db_path=db_path,
    )
    save_compound_record(
        project["id"],
        {"compound_id": "CMP-0002", "original_ids": ["CPD-17"]},
        db_path=db_path,
    )
    save_compound_record(
        project["id"],
        {"compound_id": "CMP-0003", "original_ids": ["CPD-22"]},
        db_path=db_path,
    )
    extraction = add_extraction_result(
        project["id"],
        source_file["id"],
        "document_research",
        {
            "data": {
                "synthesis": [
                    {
                        "compound_id": "CPD-17",
                        "description": "Ambiguous identity.",
                        "sources": [{
                            "file_id": source_file["id"],
                            "file_name": "paper.pdf",
                            "excerpt": "Ambiguous identity.",
                        }],
                    },
                    {
                        "compound_id": "CPD-17",
                        "compound_reference": "CPD-22",
                        "description": "Conflicting identity.",
                        "sources": [{
                            "file_id": source_file["id"],
                            "file_name": "paper.pdf",
                            "excerpt": "Conflicting identity.",
                        }],
                    },
                ],
                "characterization": [],
                "biological_activity": [],
            },
        },
        db_path=db_path,
    )

    facts = persist_research_facts(
        project["id"], extraction["id"], db_path=db_path
    )

    assert [item["match_status"] for item in facts] == ["ambiguous", "conflict"]
    assert all(item["matched_compound_record_id"] is None for item in facts)


def test_persist_research_facts_rejects_extraction_from_another_project(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)
    first_project = create_project("First", db_path=db_path)
    second_project = create_project("Second", db_path=db_path)
    extraction = add_extraction_result(
        first_project["id"],
        None,
        "document_research",
        {"data": {"synthesis": [], "characterization": [], "biological_activity": []}},
        db_path=db_path,
    )

    with pytest.raises(ValueError, match="не найден"):
        persist_research_facts(
            second_project["id"], extraction["id"], db_path=db_path
        )



def test_merge_compound_record_accepts_equivalent_smiles_notation(tmp_path):
    from modules.projects.store import (
        create_project,
        save_compound_record,
        merge_compound_record,
        list_compound_records,
    )

    db_path = tmp_path / "canonical-merge.sqlite3"
    init_db(db_path)
    project = create_project("Canonical SMILES merge", db_path=db_path)
    saved = save_compound_record(
        project["id"],
        {
            "compound_id": "CMP-0001",
            "original_ids": ["SAMPLE-1"],
            "structure": {
                "smiles": "COc1ccc(N)cc1",
                "canonical_smiles": "COc1ccc(N)cc1",
                "inchi_key": "BHAAPTBBJKJZER-UHFFFAOYSA-N",
                "formula": "C7H9NO",
            },
        },
        db_path=db_path,
    )

    merged = merge_compound_record(
        project["id"],
        saved["id"],
        {
            "compound_id": "",
            "original_ids": ["SAMPLE-1", "SECONDARY-01"],
            "structure": {
                "smiles": "Nc1ccc(OC)cc1",
                "canonical_smiles": "COc1ccc(N)cc1",
                "inchi_key": "BHAAPTBBJKJZER-UHFFFAOYSA-N",
                "formula": "C7H9NO",
            },
        },
        db_path=db_path,
    )

    records = list_compound_records(project["id"], db_path=db_path)
    assert len(records) == 1
    assert merged["record"]["structure"]["smiles"] == "COc1ccc(N)cc1"
    assert merged["record"]["structure"]["canonical_smiles"] == "COc1ccc(N)cc1"
    assert merged["record"]["original_ids"] == ["SAMPLE-1", "SECONDARY-01"]
