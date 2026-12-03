from collections import Counter
from io import BytesIO


def read_sdf(file):
    """Read valid SDF molecules and return deterministic RDKit descriptors."""
    try:
        from rdkit import Chem
        from rdkit.Chem import Descriptors, rdMolDescriptors
    except ImportError as exc:
        raise RuntimeError(
            "RDKit не установлен. Установите его через conda-forge "
            "или проверьте requirements.txt."
        ) from exc

    supplier = Chem.ForwardSDMolSupplier(
        BytesIO(file.getvalue()), sanitize=True, removeHs=False
    )
    molecules = list(supplier)
    valid_names = [
        mol.GetProp("_Name").strip()
        for mol in molecules
        if mol is not None and mol.HasProp("_Name") and mol.GetProp("_Name").strip()
    ]
    name_counts = Counter(valid_names)
    records = []
    identifier_keys = {
        "id", "compound_id", "compound id", "molecule_id",
        "molecule id", "sample_id", "sample id",
    }

    for index, mol in enumerate(molecules, start=1):
        if mol is None:
            continue

        properties = mol.GetPropsAsDict()
        name = mol.GetProp("_Name") if mol.HasProp("_Name") else ""
        original_ids = []
        # Repeated SDF titles are commonly file or drawing names, not compound
        # identifiers. Keeping them as IDs makes every record appear to match
        # every other record with the same generic title.
        if name.strip() and name_counts[name.strip()] == 1:
            original_ids.append(name.strip())
        for key, value in properties.items():
            if str(key).strip().lower() in identifier_keys and str(value).strip():
                original_ids.append(str(value).strip())

        try:
            inchi_key = Chem.MolToInchiKey(mol)
        except Exception:
            inchi_key = None

        canonical_smiles = Chem.MolToSmiles(mol, canonical=True)
        records.append({
            "record_number": index,
            "name": name,
            "original_ids": list(dict.fromkeys(original_ids)),
            "smiles": canonical_smiles,
            "canonical_smiles": canonical_smiles,
            "inchi_key": inchi_key,
            "formula": rdMolDescriptors.CalcMolFormula(mol),
            "molecular_weight": round(Descriptors.MolWt(mol), 3),
            "source_properties": str(properties),
        })
    return records
