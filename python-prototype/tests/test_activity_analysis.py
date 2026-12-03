import copy

import pytest

from modules.chemistry.activity_analysis import (
    group_activity_records,
    list_activity_profiles,
    list_source_activity_labels,
)


def _compound(
    compound_number,
    compound_id,
    value,
    *,
    assay="enzyme inhibition",
    target="EGFR",
    endpoint="IC50",
    unit="nM",
    conditions="37 C, 30 min",
    qualifier=None,
    value_raw=None,
):
    return {
        "id": f"record-{compound_number}",
        "compound_number": compound_number,
        "compound_id": compound_id,
        "record": {
            "original_ids": [f"source-{compound_number}"],
            "biological_activity": [{
                "assay": assay,
                "target": target,
                "endpoint": endpoint,
                "unit": unit,
                "conditions": conditions,
                "value": value,
                "value_raw": value_raw or str(value),
                "qualifier": qualifier,
                "sources": [{
                    "file_name": "results.csv",
                    "row": compound_number + 1,
                }],
            }],
        },
    }


def test_profiles_are_separated_by_assay_target_endpoint_unit_and_conditions():
    records = [
        _compound(1, "CMP-1", 10),
        _compound(2, "CMP-2", 20, assay="cell viability"),
        _compound(3, "CMP-3", 30, target="VEGFR"),
        _compound(4, "CMP-4", 40, endpoint="EC50"),
        _compound(5, "CMP-5", 50, unit="uM"),
        _compound(6, "CMP-6", 60, conditions="25 C, 60 min"),
        _compound(7, "CMP-7", 70, assay="  ENZYME   INHIBITION  "),
    ]

    profiles = list_activity_profiles(records)

    assert len(profiles) == 6
    matching = next(
        item for item in profiles
        if item["key"][0] == "enzyme inhibition"
        and item["key"][1] == "egfr"
        and item["key"][2] == "ic50"
        and item["key"][3] == "nm"
        and item["key"][4] == "37 c, 30 min"
    )
    assert matching["measurement_count"] == 2
    assert matching["compound_count"] == 2


def test_lower_is_better_classifies_exact_values_only_and_preserves_input():
    records = [
        _compound(1, "CMP-1", 5),
        _compound(2, "CMP-2", 30),
        _compound(3, "CMP-3", 150),
        _compound(4, "CMP-4", 8, qualifier="<", value_raw="<8"),
        _compound(5, "CMP-5", None, value_raw="not determined"),
        _compound(6, "CMP-6", 99, unit="uM"),
    ]
    original = copy.deepcopy(records)
    profile = list_activity_profiles(records)[0]["key"]

    result = group_activity_records(
        records,
        selected_profile=profile,
        strong_cutoff=10,
        moderate_cutoff=100,
        direction="lower_is_better",
    )

    assert [item["compound_id"] for item in result["groups"]["strong_activity"]] == ["CMP-1"]
    assert [item["compound_id"] for item in result["groups"]["moderate_activity"]] == ["CMP-2"]
    assert [item["compound_id"] for item in result["groups"]["weak_activity"]] == ["CMP-3"]
    assert len(result["excluded"]) == 2
    assert result["other_profile_measurements"] == 1
    assert records == original


def test_range_and_uncertainty_strings_are_excluded_even_when_numeric_prefix_exists():
    records = [
        _compound(1, "CMP-1", 5, value_raw="5–10"),
        _compound(2, "CMP-2", 12.5, value_raw="12,5 ± 0,3"),
        _compound(3, "CMP-3", 15, value_raw="15"),
    ]
    profile = list_activity_profiles(records)[0]["key"]
    result = group_activity_records(
        records,
        selected_profile=profile,
        strong_cutoff=10,
        moderate_cutoff=20,
        direction="lower_is_better",
    )

    assert [item["compound_id"] for item in result["groups"]["moderate_activity"]] == ["CMP-3"]
    assert len(result["excluded"]) == 2
    assert all("диапазон" in item["reason"] for item in result["excluded"])


def test_higher_is_better_uses_reverse_threshold_direction():
    records = [
        _compound(1, "CMP-1", 90, endpoint="inhibition", unit="%"),
        _compound(2, "CMP-2", 60, endpoint="inhibition", unit="%"),
        _compound(3, "CMP-3", 20, endpoint="inhibition", unit="%"),
    ]
    profile = list_activity_profiles(records)[0]["key"]

    result = group_activity_records(
        records,
        selected_profile=profile,
        strong_cutoff=80,
        moderate_cutoff=50,
        direction="higher_is_better",
    )

    assert [item["compound_id"] for item in result["groups"]["strong_activity"]] == ["CMP-1"]
    assert [item["compound_id"] for item in result["groups"]["moderate_activity"]] == ["CMP-2"]
    assert [item["compound_id"] for item in result["groups"]["weak_activity"]] == ["CMP-3"]


@pytest.mark.parametrize(
    ("direction", "strong", "moderate"),
    [
        ("lower_is_better", 100, 10),
        ("higher_is_better", 10, 100),
    ],
)
def test_invalid_threshold_order_is_rejected(direction, strong, moderate):
    records = [_compound(1, "CMP-1", 5)]
    profile = list_activity_profiles(records)[0]["key"]

    with pytest.raises(ValueError, match="граница"):
        group_activity_records(
            records,
            selected_profile=profile,
            strong_cutoff=strong,
            moderate_cutoff=moderate,
            direction=direction,
        )


def test_profiles_without_required_metadata_are_not_offered_for_comparison():
    records = [
        _compound(1, "CMP-1", 5, target=None),
        _compound(2, "CMP-2", 10, assay=None),
        _compound(3, "CMP-3", 15),
    ]

    profiles = list_activity_profiles(records)

    assert len(profiles) == 1
    assert profiles[0]["measurement_count"] == 1


def test_source_reported_letter_labels_are_preserved_without_numeric_reclassification():
    records = [
        _compound(1, "CMP-1", None, value_raw="A"),
        _compound(2, "CMP-2", None, value_raw="B"),
        _compound(3, "CMP-3", None, value_raw="D"),
    ]
    profile = list_activity_profiles(records)[0]["key"]
    source_labels = list_source_activity_labels(records, profile)
    assert {label: len(items) for label, items in source_labels.items()} == {
        "A": 1,
        "B": 1,
        "D": 1,
    }

    result = group_activity_records(
        records,
        selected_profile=profile,
        strong_cutoff=50,
        moderate_cutoff=1000,
        direction="lower_is_better",
    )

    assert {label: len(items) for label, items in result["reported_labels"].items()} == {
        "A": 1,
        "B": 1,
        "D": 1,
    }
    assert not any(result["groups"].values())
    assert result["excluded"] == []
