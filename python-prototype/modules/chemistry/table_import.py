from __future__ import annotations

import json
import math
import re
from typing import Any

from modules.schemas import CompoundRecord


COLUMN_ALIASES = {
    "compound_id": {
        "compound id", "compound_id", "compound", "molecule id", "molecule_id",
        "sample id", "sample_id", "structure id", "structure_id",
        "код соединения", "номер соединения", "соединение", "образец", "id",
    },
    "smiles": {
        "smiles", "canonical smiles", "canonical_smiles", "isomeric smiles",
        "isomeric_smiles",
    },
    "assay": {
        "assay", "test", "bioassay", "assay name", "биологический тест",
        "тест", "испытание", "метод",
    },
    "target": {
        "target", "protein", "enzyme", "receptor", "мишень", "белок",
        "фермент", "рецептор",
    },
    "endpoint": {
        "endpoint", "parameter", "activity type", "показатель", "параметр",
        "тип активности", "конечная точка",
    },
    "value": {
        "value", "result", "activity", "ic50", "ec50", "ki", "kd", "gi50",
        "mic", "значение", "результат", "активность",
    },
    "unit": {
        "unit", "units", "единица", "единицы", "ед. изм.", "ед изм",
    },
    "conditions": {
        "conditions", "assay conditions", "protocol", "условия",
        "условия эксперимента", "протокол",
    },
}


def _normalize_header(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().casefold().replace("_", " "))


def suggest_column(columns: list[str], field_name: str) -> str | None:
    """Suggest a column only when its header has a known exact alias."""
    aliases = COLUMN_ALIASES.get(field_name, set())
    normalized = {_normalize_header(column): column for column in columns}
    for alias in aliases:
        candidate = normalized.get(_normalize_header(alias))
        if candidate is not None:
            return candidate
    return None


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return not str(value).strip()


def _parse_activity_value(raw_value: Any) -> tuple[float | None, str | None]:
    """Parse a numeric prefix and comparison qualifier without changing raw data."""
    if _is_empty(raw_value):
        return None, None
    text = str(raw_value).strip()
    match = re.match(
        r"^\s*(<=|>=|≤|≥|<|>|~|≈)?\s*"
        r"(-?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?)",
        text,
    )
    if not match:
        return None, None
    number = float(match.group(2).replace(",", "."))
    qualifier = match.group(1)
    qualifier_map = {"≤": "<=", "≥": ">=", "≈": "~"}
    return number, qualifier_map.get(qualifier, qualifier)


def table_rows_to_compound_records(
    rows: list[dict[str, Any]],
    mapping: dict[str, str | None],
    source_file_id: str,
    source_file_name: str,
    first_data_row: int = 2,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Convert mapped table rows into validated, source-traceable compound records.

    Column mapping is explicitly supplied by the user. Rows without an exact
    identity key (compound ID or parseable SMILES) are skipped, not guessed.
    Original activity text is preserved even if numeric parsing fails.
    """
    compound_records: list[dict[str, Any]] = []
    skipped_rows: list[dict[str, Any]] = []

    for offset, row in enumerate(rows):
        row_number = first_data_row + offset
        original_id_value = row.get(mapping.get("compound_id")) if mapping.get("compound_id") else None
        smiles_value = row.get(mapping.get("smiles")) if mapping.get("smiles") else None

        original_ids = [] if _is_empty(original_id_value) else [str(original_id_value).strip()]
        raw_smiles = None if _is_empty(smiles_value) else str(smiles_value).strip()
        structure: dict[str, Any] = {}
        missing_fields: list[str] = []
        validation_status = "not_reviewed"

        if raw_smiles:
            try:
                from rdkit import Chem
                from rdkit.Chem import Descriptors, rdMolDescriptors
            except ImportError as exc:
                raise RuntimeError(
                    "Для импорта SMILES требуется RDKit. Установите его через conda-forge."
                ) from exc

            molecule = Chem.MolFromSmiles(raw_smiles)
            if molecule is None:
                missing_fields.append("invalid_smiles")
                validation_status = "in_review"
            else:
                canonical_smiles = Chem.MolToSmiles(molecule, canonical=True)
                try:
                    inchi_key = Chem.MolToInchiKey(molecule)
                except Exception:
                    inchi_key = None
                structure = {
                    "smiles": raw_smiles,
                    "canonical_smiles": canonical_smiles,
                    "inchi_key": inchi_key,
                    "formula": rdMolDescriptors.CalcMolFormula(molecule),
                    "molecular_weight": round(Descriptors.MolWt(molecule), 3),
                }

        if not original_ids and not structure.get("canonical_smiles"):
            skipped_rows.append({
                "row": row_number,
                "reason": "Нет исходного ID или корректного SMILES.",
            })
            continue

        source_excerpt = json.dumps(row, ensure_ascii=False, default=str)[:500]
        source = {
            "file_id": source_file_id,
            "file_name": source_file_name,
            "row": row_number,
            "excerpt": source_excerpt,
            "field_path": "table_row",
        }

        activity = None
        value_column = mapping.get("value")
        if value_column and not _is_empty(row.get(value_column)):
            raw_activity_value = str(row[value_column]).strip()
            numeric_value, qualifier = _parse_activity_value(raw_activity_value)
            endpoint_column = mapping.get("endpoint")
            endpoint = (
                str(row[endpoint_column]).strip()
                if endpoint_column and not _is_empty(row.get(endpoint_column))
                else str(value_column)
            )
            activity = {
                "assay": (
                    str(row[mapping["assay"]]).strip()
                    if mapping.get("assay") and not _is_empty(row.get(mapping["assay"]))
                    else None
                ),
                "target": (
                    str(row[mapping["target"]]).strip()
                    if mapping.get("target") and not _is_empty(row.get(mapping["target"]))
                    else None
                ),
                "endpoint": endpoint,
                "value": numeric_value,
                "value_raw": raw_activity_value,
                "qualifier": qualifier,
                "unit": (
                    str(row[mapping["unit"]]).strip()
                    if mapping.get("unit") and not _is_empty(row.get(mapping["unit"]))
                    else None
                ),
                "conditions": (
                    str(row[mapping["conditions"]]).strip()
                    if mapping.get("conditions") and not _is_empty(row.get(mapping["conditions"]))
                    else None
                ),
                "sources": [source],
            }

        record = {
            "compound_id": "",
            "original_ids": original_ids,
            "structure": structure,
            "sources": [source],
            "validation_status": validation_status,
            "missing_fields": missing_fields,
            "biological_activity": [activity] if activity else [],
        }
        validated = CompoundRecord.model_validate(record)
        compound_records.append(validated.model_dump(exclude_none=True, mode="json"))

    return compound_records, skipped_rows
