import pytest

from modules.chemistry.table_import import (
    _parse_activity_value,
    suggest_column,
    table_rows_to_compound_records,
)


def test_suggest_column_uses_exact_alias():
    assert suggest_column(["Sample_ID", "IC50"], "compound_id") == "Sample_ID"
    assert suggest_column(["sample", "potency"], "value") is None


@pytest.mark.parametrize(
    ("raw", "expected_value", "expected_qualifier"),
    [
        ("≤ 12,5", 12.5, "<="),
        (">= 4.2", 4.2, ">="),
        ("0.8e-3", 0.0008, None),
        ("inactive", None, None),
    ],
)
def test_parse_activity_value_preserves_numeric_semantics(raw, expected_value, expected_qualifier):
    value, qualifier = _parse_activity_value(raw)
    assert value == expected_value
    assert qualifier == expected_qualifier


def test_table_rows_keep_raw_activity_and_source_trace():
    pytest.importorskip("rdkit")
    records, skipped = table_rows_to_compound_records(
        [{
            "Sample_ID": "CMP-01",
            "SMILES": "CCO",
            "IC50": "≤ 12,5",
            "Unit": "uM",
            "Assay": "enzyme inhibition",
            "Protocol": "37 °C, 30 min",
        }],
        {
            "compound_id": "Sample_ID",
            "smiles": "SMILES",
            "assay": "Assay",
            "target": None,
            "endpoint": None,
            "value": "IC50",
            "unit": "Unit",
            "conditions": "Protocol",
        },
        source_file_id="file-1",
        source_file_name="activity.csv",
    )

    assert skipped == []
    record = records[0]
    assert record["original_ids"] == ["CMP-01"]
    assert record["structure"]["canonical_smiles"] == "CCO"
    activity = record["biological_activity"][0]
    assert activity["endpoint"] == "IC50"
    assert activity["value"] == 12.5
    assert activity["value_raw"] == "≤ 12,5"
    assert activity["qualifier"] == "<="
    assert activity["sources"][0]["file_id"] == "file-1"
    assert activity["sources"][0]["row"] == 2


def test_table_rows_skip_rows_without_identity_keys():
    records, skipped = table_rows_to_compound_records(
        [{"Result": "active"}],
        {"compound_id": None, "smiles": None, "value": "Result"},
        source_file_id="file-1",
        source_file_name="activity.csv",
    )
    assert records == []
    assert skipped[0]["row"] == 2



def test_table_activity_import_merges_into_existing_sdf_compound(tmp_path):
    pytest.importorskip("rdkit")
    from modules.projects.store import (
        add_project_file,
        create_project,
        init_db,
        list_compound_records,
        merge_compound_record,
        save_compound_records,
    )
    from modules.integration.matching import resolve_compound_match

    db_path = tmp_path / "test.sqlite3"
    storage_root = tmp_path / "uploads"
    init_db(db_path)
    project = create_project("SDF and table integration", db_path=db_path)
    sdf_file, _ = add_project_file(
        project["id"], "compounds.sdf", b"sdf content",
        db_path=db_path, storage_root=storage_root,
    )
    csv_file, _ = add_project_file(
        project["id"], "bioactivity.csv", b"csv content",
        db_path=db_path, storage_root=storage_root,
    )

    initial = save_compound_records(
        project["id"],
        [{
            "compound_id": "",
            "original_ids": ["CMP-01"],
            "structure": {"canonical_smiles": "CCO"},
            "sources": [{
                "file_id": sdf_file["id"],
                "file_name": "compounds.sdf",
                "record_index": 1,
            }],
        }],
        db_path=db_path,
    )[0]

    incoming, skipped = table_rows_to_compound_records(
        [{
            "Compound_ID": "CMP-01",
            "SMILES": "OCC",
            "IC50": "< 12.5",
            "Unit": "uM",
        }],
        {
            "compound_id": "Compound_ID",
            "smiles": "SMILES",
            "assay": None,
            "target": None,
            "endpoint": "IC50",
            "value": "IC50",
            "unit": "Unit",
            "conditions": None,
        },
        source_file_id=csv_file["id"],
        source_file_name="bioactivity.csv",
    )

    assert skipped == []
    existing = list_compound_records(project["id"], db_path=db_path)
    match = resolve_compound_match(incoming[0], existing)
    assert match["status"] == "matched"

    merge_compound_record(
        project["id"], initial["id"], incoming[0], db_path=db_path
    )
    records = list_compound_records(project["id"], db_path=db_path)

    assert len(records) == 1
    record = records[0]["record"]
    assert len(record["sources"]) == 2
    assert record["biological_activity"][0]["value"] == 12.5
    assert record["biological_activity"][0]["value_raw"] == "< 12.5"
    assert record["biological_activity"][0]["qualifier"] == "<"
