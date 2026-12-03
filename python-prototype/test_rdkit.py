from rdkit import Chem
from rdkit.Chem import Descriptors, rdMolDescriptors

smiles = "CCO"
mol = Chem.MolFromSmiles(smiles)

if mol is not None:
    print("SMILES:", Chem.MolToSmiles(mol))
    print("Формула:", rdMolDescriptors.CalcMolFormula(mol))
    print("Молекулярная масса:", Descriptors.MolWt(mol))
    print("Количество атомов:", mol.GetNumAtoms())
    print("Количество связей:", mol.GetNumBonds())
