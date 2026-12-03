import pytest

pytest.importorskip("rdkit")

from modules.chemistry.markush_analysis import build_markush_proposal


def _compound(number, compound_id, smiles):
    return {
        "id": f"record-{number}",
        "project_id": "project-1",
        "compound_number": number,
        "compound_id": compound_id,
        "record": {
            "compound_id": compound_id,
            "original_ids": [f"SRC-{number}"],
            "structure": {
                "smiles": smiles,
                "canonical_smiles": smiles,
            },
        },
    }


def test_markush_proposal_extracts_common_aromatic_core_and_observed_r_groups():
    records = [
        _compound(1, "CMP-1", "COc1ccc(N)cc1"),
        _compound(2, "CMP-2", "CCc1ccc(Cl)cc1"),
        _compound(3, "CMP-3", "Fc1ccc(C)cc1"),
    ]

    result = build_markush_proposal(records)

    assert result["status"] == "draft_requires_expert_review"
    assert result["method"]["algorithm"] == "RDKit rdFMCS"
    assert result["method"]["mcs_atoms"] == 6
    assert len(result["r_group_options"]) == 2
    assert {item["r_group"] for item in result["r_group_options"]} == {"R1", "R2"}
    assert "[*:1]" in result["scaffold_smarts"]
    assert "[*:2]" in result["scaffold_smarts"]
    assert result["experimental_support"]["selected_compound_count"] == 3
    assert result["experimental_support"]["observed_pattern_count"] == 3

    scope_by_id = {item["id"]: item for item in result["scope_variants"]}
    assert scope_by_id["observed_combinations_only"]["combination_count"] == 3
    broad = scope_by_id["independent_observed_r_groups"]
    assert broad["combination_count"] == 9
    assert broad["directly_observed_combination_count"] == 3
    assert broad["unobserved_combination_count"] == 6
    assert broad["dataset_observation_fraction"] == pytest.approx(1 / 3)
    assert len(broad["unobserved_pattern_examples"]) == 6

    all_options = [
        option
        for group in result["r_group_options"]
        for option in group["observed_options"]
    ]
    assert any(option["smiles"] == "CO[*:1]" for option in all_options)
    assert any(option["smiles"] == "N[*:2]" for option in all_options)
    assert any(option["smiles"] == "CC[*:1]" for option in all_options)
    assert any(option["smiles"] == "Cl[*:2]" for option in all_options)

    represented = {
        item["supporting_compounds"][0]["compound_id"]
        for item in result["observed_compound_patterns"]
    }
    assert represented == {"CMP-1", "CMP-2", "CMP-3"}


def test_markush_proposal_records_hydrogen_as_observed_option():
    records = [
        _compound(1, "CMP-1", "c1ccccc1"),
        _compound(2, "CMP-2", "Cc1ccccc1"),
    ]

    result = build_markush_proposal(records)

    assert len(result["r_group_options"]) == 1
    options = result["r_group_options"][0]["observed_options"]
    hydrogen = [item for item in options if item["is_hydrogen"]]
    carbon_substituent = [item for item in options if not item["is_hydrogen"]]

    assert len(hydrogen) == 1
    assert hydrogen[0]["supporting_compounds"][0]["compound_id"] == "CMP-1"
    assert len(carbon_substituent) == 1
    assert carbon_substituent[0]["supporting_compounds"][0]["compound_id"] == "CMP-2"
    assert len(result["scope_variants"]) == 2
    broad = result["scope_variants"][1]
    assert broad["combination_count"] == 2
    assert broad["unobserved_combination_count"] == 0
    assert broad["dataset_observation_fraction"] == 1.0


def test_markush_rejects_identical_only_input():
    records = [
        _compound(1, "CMP-1", "CCO"),
        _compound(2, "CMP-2", "OCC"),
    ]

    with pytest.raises(ValueError, match="различных структур"):
        build_markush_proposal(records)


def test_markush_rejects_missing_or_invalid_smiles():
    with pytest.raises(ValueError, match="нет сохранённого SMILES"):
        build_markush_proposal([
            _compound(1, "CMP-1", "CCO"),
            {
                "id": "record-2",
                "compound_id": "CMP-2",
                "record": {"structure": {}},
            },
        ])

    with pytest.raises(ValueError, match="Не удалось прочитать SMILES"):
        build_markush_proposal([
            _compound(1, "CMP-1", "CCO"),
            _compound(2, "CMP-2", "not-a-smiles"),
        ])


def test_markush_rejects_too_many_selected_compounds():
    records = [
        _compound(index, f"CMP-{index}", "CCO" if index % 2 else "CCN")
        for index in range(1, 32)
    ]

    with pytest.raises(ValueError, match="не более 30"):
        build_markush_proposal(records)
