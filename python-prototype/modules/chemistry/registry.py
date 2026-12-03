from __future__ import annotations

from typing import Any


def sdf_records_to_compound_records(
    records: list[dict[str, Any]],
    source_file_id: str,
    source_file_name: str,
) -> list[dict[str, Any]]:
    """Convert RDKit SDF output into traceable CompoundRecord payloads."""
    compound_records = []
    for record in records:
        excerpt = (
            record.get("name")
            or record.get("source_properties", "")
        )
        compound_records.append(
            {
                "compound_id": "",
                "original_ids": record.get("original_ids", []),
                "structure": {
                    "smiles": record.get("smiles"),
                    "canonical_smiles": record.get("canonical_smiles"),
                    "inchi_key": record.get("inchi_key"),
                    "formula": record.get("formula"),
                    "molecular_weight": record.get("molecular_weight"),
                },
                "sources": [
                    {
                        "file_id": source_file_id,
                        "file_name": source_file_name,
                        "record_index": record.get("record_number"),
                        "excerpt": str(excerpt)[:500] or None,
                        "field_path": "structure",
                    }
                ],
            }
        )
    return compound_records
