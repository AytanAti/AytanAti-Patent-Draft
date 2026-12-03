from modules.chemistry.registry import sdf_records_to_compound_records


def test_sdf_mapper_preserves_structure_identifiers_and_source():
    records = [{
        "record_number": 2,
        "name": "sample-B",
        "original_ids": ["SAMPLE-B"],
        "smiles": "CCO",
        "canonical_smiles": "CCO",
        "inchi_key": "LFQSCWFLJHTTHZ-UHFFFAOYSA-N",
        "formula": "C2H6O",
        "molecular_weight": 46.069,
        "source_properties": "{'Compound_ID': 'SAMPLE-B'}",
    }]

    result = sdf_records_to_compound_records(
        records,
        source_file_id="file-123",
        source_file_name="samples.sdf",
    )

    assert result[0]["original_ids"] == ["SAMPLE-B"]
    assert result[0]["structure"]["canonical_smiles"] == "CCO"
    assert result[0]["sources"][0]["file_id"] == "file-123"
    assert result[0]["sources"][0]["record_index"] == 2
    assert result[0]["sources"][0]["field_path"] == "structure"
