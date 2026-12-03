from __future__ import annotations

import argparse
import csv
from pathlib import Path

from rdkit import Chem


COMPOUNDS = [
    {
        "sample_id": "SAMPLE-1",
        "smiles": "Fc1c(N)c(O)c(C)cc1",
        "value": "12.5",
    },
    {
        "sample_id": "SAMPLE-2",
        "smiles": "Fc1c(Cl)c(O)c(CC)cc1",
        "value": "34.0",
    },
    {
        "sample_id": "SAMPLE-3",
        "smiles": "Fc1c(Br)c(O)c(OC)cc1",
        "value": "> 100",
    },
]

SYNTHETIC_ASSAY = "SYNTHETIC DEMO ONLY - no assay was performed"
SYNTHETIC_TARGET = "DEMO-TARGET-NOT-REAL"
SYNTHETIC_CONDITIONS = "Fictional software fixture; no experiment was performed"


def build_sdf(path: Path) -> None:
    writer = Chem.SDWriter(str(path))
    try:
        for item in COMPOUNDS:
            molecule = Chem.MolFromSmiles(item["smiles"])
            if molecule is None:
                raise ValueError(f"Invalid demonstration SMILES for {item['sample_id']}")
            molecule.SetProp("_Name", item["sample_id"])
            molecule.SetProp("Compound_ID", item["sample_id"])
            molecule.SetProp("DEMO_STATUS", "SYNTHETIC FIXTURE - NOT EXPERIMENTAL DATA")
            writer.write(molecule)
    finally:
        writer.close()


def build_csv(path: Path) -> None:
    columns = [
        "Sample_ID",
        "SMILES",
        "Assay",
        "Target",
        "Endpoint",
        "Value",
        "Unit",
        "Conditions",
        "Record_Status",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for item in COMPOUNDS:
            writer.writerow(
                {
                    "Sample_ID": item["sample_id"],
                    "SMILES": item["smiles"],
                    "Assay": SYNTHETIC_ASSAY,
                    "Target": SYNTHETIC_TARGET,
                    "Endpoint": "IC50",
                    "Value": item["value"],
                    "Unit": "uM",
                    "Conditions": SYNTHETIC_CONDITIONS,
                    "Record_Status": "SYNTHETIC FIXTURE - NOT EXPERIMENTAL DATA",
                }
            )


def build_optional_llm_docx(path: Path) -> None:
    from docx import Document

    document = Document()
    document.add_heading("Synthetic software demo fixture", level=1)
    document.add_paragraph(
        "WARNING: Every name, procedure, measurement, and value in this file is "
        "fabricated solely to demonstrate document extraction. No synthesis, "
        "characterization, or biological assay was performed. These are not "
        "scientific results and must never be treated as laboratory evidence."
    )

    for index, item in enumerate(COMPOUNDS, start=1):
        sample_id = item["sample_id"]
        document.add_paragraph(
            f"SYNTHETIC DEMO ONLY — {sample_id}. Fictional synthesis fixture: "
            f"demo starting material {index}, fictional reagent {index}, "
            "ethanol, 60 C, 4 hours, fictional yield 75 percent. No reaction "
            "was performed; all details are invented software test values."
        )
        document.add_paragraph(
            f"SYNTHETIC DEMO ONLY — {sample_id}. Fictional characterization "
            f"fixture: demonstration LC-MS value {250 + index} [M+H]+. "
            "No measurement was performed; this value is invented."
        )
        document.add_paragraph(
            f"SYNTHETIC DEMO ONLY — {sample_id}. Fictional biological activity "
            f"fixture: {SYNTHETIC_ASSAY}; target {SYNTHETIC_TARGET}; endpoint "
            f"IC50; value {item['value']} uM; conditions: {SYNTHETIC_CONDITIONS}. "
            "No assay was performed; this value is invented."
        )

    document.save(path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate clearly labeled fictional files for a Patent AI UI demo."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/synthetic_demo"),
        help="Output directory (default: data/synthetic_demo).",
    )
    parser.add_argument(
        "--include-llm-fixture",
        action="store_true",
        help="Also create a fabricated DOCX for optional extraction with an external LLM.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace files with the same generated names in the output directory.",
    )
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    outputs = [
        args.output_dir / "SYNTHETIC_DEMO_compounds.sdf",
        args.output_dir / "SYNTHETIC_DEMO_activity.csv",
    ]
    if args.include_llm_fixture:
        outputs.append(args.output_dir / "SYNTHETIC_DEMO_lab_notes.docx")

    existing = [path for path in outputs if path.exists()]
    if existing and not args.force:
        names = ", ".join(path.name for path in existing)
        raise SystemExit(
            f"Refusing to overwrite existing files: {names}. "
            "Choose another --output-dir or pass --force."
        )

    build_sdf(outputs[0])
    build_csv(outputs[1])
    if args.include_llm_fixture:
        build_optional_llm_docx(outputs[2])

    print("Created fictional demo fixtures:")
    for path in outputs:
        print(f"- {path}")
    print("These files contain no real experimental data.")


if __name__ == "__main__":
    main()
