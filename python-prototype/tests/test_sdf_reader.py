from io import BytesIO

import pytest

from modules.chemistry.sdf_reader import read_sdf


def test_read_sdf_extracts_canonical_structure_and_descriptors():
    rdkit = pytest.importorskip("rdkit")
    from rdkit import Chem

    molecule = Chem.MolFromSmiles("CCO")
    molecule.SetProp("_Name", "ethanol")
    molecule.SetProp("Compound_ID", "ETH-01")
    mol_block = Chem.MolToMolBlock(molecule)
    sdf_text = (
        mol_block
        + "\n> <Compound_ID>\nETH-01\n\n$$$$\n"
    )

    records = read_sdf(BytesIO(sdf_text.encode("utf-8")))

    assert len(records) == 1
    assert records[0]["canonical_smiles"] == "CCO"
    assert records[0]["formula"] == "C2H6O"
    assert records[0]["inchi_key"]
    assert "ETH-01" in records[0]["original_ids"]


def test_repeated_sdf_titles_are_not_treated_as_compound_ids():
    pytest.importorskip("rdkit")
    from rdkit import Chem

    blocks = []
    for smiles in ("CCO", "CCN"):
        molecule = Chem.MolFromSmiles(smiles)
        molecule.SetProp("_Name", "organizer-molecules.sdf")
        blocks.append(Chem.MolToMolBlock(molecule))
    sdf_text = "$$$$\n".join(blocks) + "$$$$\n"

    records = read_sdf(BytesIO(sdf_text.encode("utf-8")))

    assert [record["record_number"] for record in records] == [1, 2]
    assert all(record["name"] == "organizer-molecules.sdf" for record in records)
    assert all(record["original_ids"] == [] for record in records)
