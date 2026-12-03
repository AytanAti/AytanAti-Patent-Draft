def normalize_identifier(value):
    if value is None:
        return ""
    return " ".join(str(value).strip().upper().split())


def match_by_identifier(left_records, right_records, left_key, right_key):
    """Точное нормализованное сопоставление идентификаторов."""
    index = {}
    for record in right_records:
        key = normalize_identifier(record.get(right_key, ""))
        if key:
            index.setdefault(key, []).append(record)

    matches = []
    for left in left_records:
        key = normalize_identifier(left.get(left_key, ""))
        if key and key in index:
            matches.append({
                "identifier": key,
                "left": left,
                "right_candidates": index[key],
                "match_type": "exact_identifier",
                "requires_review": len(index[key]) != 1,
            })
    return matches


def match_by_canonical_smiles(left_records, right_records):
    """Точное сопоставление только по canonical SMILES."""
    index = {}
    for record in right_records:
        smiles = record.get("canonical_smiles")
        if smiles:
            index.setdefault(str(smiles).strip(), []).append(record)

    matches = []
    for left in left_records:
        smiles = left.get("canonical_smiles")
        if smiles and str(smiles).strip() in index:
            key = str(smiles).strip()
            matches.append({
                "identifier": key,
                "left": left,
                "right_candidates": index[key],
                "match_type": "exact_smiles",
                "requires_review": len(index[key]) != 1,
            })
    return matches



def _record_payload(record):
    """Accept either a persisted registry wrapper or a CompoundRecord payload."""
    if isinstance(record, dict) and isinstance(record.get("record"), dict):
        return record["record"]
    return record if isinstance(record, dict) else {}


def _structure_keys(record):
    payload = _record_payload(record)
    structure = payload.get("structure") or {}
    return {
        "inchi_key": str(structure.get("inchi_key") or "").strip().upper(),
        "canonical_smiles": str(
            structure.get("canonical_smiles") or structure.get("smiles") or ""
        ).strip(),
    }


def _original_identifiers(record):
    payload = _record_payload(record)
    values = payload.get("original_ids") or []
    if isinstance(values, str):
        values = [values]
    return {normalize_identifier(value) for value in values if normalize_identifier(value)}


def resolve_compound_match(incoming, existing_records):
    """Resolve identity using exact keys only; never perform fuzzy matching.

    Returns one of:
      - unmatched: no shared exact identifier or structure key;
      - matched: one compatible registry record;
      - ambiguous: multiple possible records share an identity key;
      - conflict: identifiers and structure point to different records, or
        a shared identifier conflicts with a known structure.

    Existing records may be persisted wrappers returned by list_compound_records
    or plain CompoundRecord dictionaries.
    """
    incoming_payload = _record_payload(incoming)
    incoming_ids = _original_identifiers(incoming_payload)
    incoming_structure = _structure_keys(incoming_payload)

    by_identifier = set()
    by_inchi = set()
    by_smiles = set()

    for item in existing_records:
        payload = _record_payload(item)
        record_id = item.get("id") if isinstance(item, dict) else None
        if not record_id:
            record_id = payload.get("compound_id")
        existing_ids = _original_identifiers(payload)
        existing_structure = _structure_keys(payload)

        if incoming_ids & existing_ids:
            by_identifier.add(str(record_id))
        if incoming_structure["inchi_key"] and (
            incoming_structure["inchi_key"] == existing_structure["inchi_key"]
        ):
            by_inchi.add(str(record_id))
        if incoming_structure["canonical_smiles"] and (
            incoming_structure["canonical_smiles"]
            == existing_structure["canonical_smiles"]
        ):
            by_smiles.add(str(record_id))

    groups = [items for items in (by_identifier, by_inchi, by_smiles) if items]
    if not groups:
        return {
            "status": "unmatched",
            "candidate_id": None,
            "match_types": [],
            "reason": "Нет точного совпадения по исходному ID, InChIKey или canonical SMILES.",
        }

    intersection = set.intersection(*groups)
    union = set.union(*groups)

    if not intersection and len(groups) > 1:
        return {
            "status": "conflict",
            "candidate_id": None,
            "candidate_ids": sorted(union),
            "match_types": [
                name for name, group in (
                    ("exact_identifier", by_identifier),
                    ("exact_inchi_key", by_inchi),
                    ("exact_canonical_smiles", by_smiles),
                ) if group
            ],
            "reason": "Исходный ID и структурные ключи указывают на разные записи.",
        }

    candidates = intersection if len(groups) > 1 else union
    if len(candidates) != 1:
        return {
            "status": "ambiguous",
            "candidate_id": None,
            "candidate_ids": sorted(candidates),
            "match_types": [
                name for name, group in (
                    ("exact_identifier", by_identifier),
                    ("exact_inchi_key", by_inchi),
                    ("exact_canonical_smiles", by_smiles),
                ) if group
            ],
            "reason": "Точное совпадение соответствует нескольким записям.",
        }

    candidate_id = next(iter(candidates))
    candidate = next(
        (
            item for item in existing_records
            if isinstance(item, dict)
            and str(item.get("id") or _record_payload(item).get("compound_id")) == candidate_id
        ),
        None,
    )
    candidate_payload = _record_payload(candidate or {})
    candidate_keys = _structure_keys(candidate_payload)

    structure_conflicts = []
    for key in ("inchi_key", "canonical_smiles"):
        left = incoming_structure[key]
        right = candidate_keys[key]
        if left and right and left != right:
            structure_conflicts.append(key)

    if structure_conflicts:
        return {
            "status": "conflict",
            "candidate_id": candidate_id,
            "match_types": [
                name for name, group in (
                    ("exact_identifier", by_identifier),
                    ("exact_inchi_key", by_inchi),
                    ("exact_canonical_smiles", by_smiles),
                ) if group
            ],
            "reason": (
                "Совпавший идентификатор связан с различающимися структурными "
                "ключами: " + ", ".join(structure_conflicts)
            ),
        }

    return {
        "status": "matched",
        "candidate_id": candidate_id,
        "match_types": [
            name for name, group in (
                ("exact_identifier", by_identifier),
                ("exact_inchi_key", by_inchi),
                ("exact_canonical_smiles", by_smiles),
            ) if group
        ],
        "reason": "Найдено одно совместимое точное совпадение.",
    }
