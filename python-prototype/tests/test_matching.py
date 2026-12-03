import pytest

from modules.integration.matching import (
    match_by_canonical_smiles,
    match_by_identifier,
)


def test_exact_identifier_match():
    left = [{"id": "cmp-01"}]
    right = [{"compound": "CMP-01", "value": 12}]
    result = match_by_identifier(left, right, "id", "compound")
    assert len(result) == 1
    assert result[0]["match_type"] == "exact_identifier"
    assert result[0]["requires_review"] is False


def test_identifier_does_not_fuzzy_match():
    left = [{"id": "CMP-1"}]
    right = [{"compound": "CMP-10"}]
    assert match_by_identifier(left, right, "id", "compound") == []


def test_duplicate_identifier_requires_review():
    left = [{"id": "CMP-01"}]
    right = [{"compound": "CMP-01", "source": "a"}, {"compound": "cmp-01", "source": "b"}]
    result = match_by_identifier(left, right, "id", "compound")
    assert result[0]["requires_review"] is True


def test_exact_smiles_match():
    left = [{"canonical_smiles": "CCO"}]
    right = [{"canonical_smiles": "CCO", "name": "ethanol"}]
    result = match_by_canonical_smiles(left, right)
    assert len(result) == 1
    assert result[0]["match_type"] == "exact_smiles"



def test_resolve_compound_match_by_exact_original_id():
    from modules.integration.matching import resolve_compound_match

    incoming = {
        "original_ids": ["cmp-01"],
        "structure": {},
    }
    existing = [{
        "id": "registry-1",
        "record": {"original_ids": ["CMP-01"], "structure": {}},
    }]
    result = resolve_compound_match(incoming, existing)

    assert result["status"] == "matched"
    assert result["candidate_id"] == "registry-1"
    assert "exact_identifier" in result["match_types"]


def test_resolve_compound_match_detects_identifier_structure_conflict():
    from modules.integration.matching import resolve_compound_match

    incoming = {
        "original_ids": ["CMP-01"],
        "structure": {"canonical_smiles": "CCN"},
    }
    existing = [{
        "id": "registry-1",
        "record": {
            "original_ids": ["CMP-01"],
            "structure": {"canonical_smiles": "CCO"},
        },
    }]
    result = resolve_compound_match(incoming, existing)

    assert result["status"] == "conflict"
    assert "canonical_smiles" in result["reason"]


def test_resolve_compound_match_detects_cross_key_conflict():
    from modules.integration.matching import resolve_compound_match

    incoming = {
        "original_ids": ["CMP-01"],
        "structure": {"canonical_smiles": "CCO"},
    }
    existing = [
        {"id": "registry-1", "record": {
            "original_ids": ["CMP-01"], "structure": {"canonical_smiles": "CCN"}
        }},
        {"id": "registry-2", "record": {
            "original_ids": ["OTHER"], "structure": {"canonical_smiles": "CCO"}
        }},
    ]
    result = resolve_compound_match(incoming, existing)

    assert result["status"] == "conflict"
    assert set(result["candidate_ids"]) == {"registry-1", "registry-2"}


def test_resolve_compound_match_marks_duplicate_identifier_ambiguous():
    from modules.integration.matching import resolve_compound_match

    incoming = {"original_ids": ["CMP-01"], "structure": {}}
    existing = [
        {"id": "registry-1", "record": {"original_ids": ["CMP-01"], "structure": {}}},
        {"id": "registry-2", "record": {"original_ids": ["CMP-01"], "structure": {}}},
    ]
    result = resolve_compound_match(incoming, existing)

    assert result["status"] == "ambiguous"
    assert len(result["candidate_ids"]) == 2


def test_resolve_compound_match_returns_unmatched_when_no_exact_key():
    from modules.integration.matching import resolve_compound_match

    incoming = {"original_ids": ["CMP-99"], "structure": {"canonical_smiles": "CCCC"}}
    existing = [{"id": "registry-1", "record": {
        "original_ids": ["CMP-01"], "structure": {"canonical_smiles": "CCO"}
    }}]
    assert resolve_compound_match(incoming, existing)["status"] == "unmatched"


def test_resolve_compound_match_by_exact_inchi_key():
    from modules.integration.matching import resolve_compound_match

    incoming = {"original_ids": [], "structure": {"inchi_key": "LFQSCWFLJHTTHZ-UHFFFAOYSA-N"}}
    existing = [{"id": "registry-1", "record": {
        "original_ids": [], "structure": {"inchi_key": "lfqscwfljhtthz-uhfffaoysa-n"}
    }}]
    result = resolve_compound_match(incoming, existing)

    assert result["status"] == "matched"
    assert result["match_types"] == ["exact_inchi_key"]


def test_resolve_compound_match_by_structure_when_source_ids_differ():
    from modules.integration.matching import resolve_compound_match

    incoming = {
        "original_ids": ["TABLE-ALIAS-9"],
        "structure": {"canonical_smiles": "CCO"},
    }
    existing = [{
        "id": "registry-1",
        "record": {
            "original_ids": ["SDF-COMPOUND-1"],
            "structure": {"canonical_smiles": "CCO"},
        },
    }]

    result = resolve_compound_match(incoming, existing)

    assert result["status"] == "matched"
    assert result["candidate_id"] == "registry-1"
    assert result["match_types"] == ["exact_canonical_smiles"]
