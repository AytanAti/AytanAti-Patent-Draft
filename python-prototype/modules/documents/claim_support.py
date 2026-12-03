from __future__ import annotations

import re
from typing import Any


_CLAIM_START = re.compile(r"(?m)^\s*(\d+)\s*[.)]\s+")


def parse_claims(claims_text: str) -> list[dict[str, Any]]:
    """Parse explicitly numbered Claims without attempting legal interpretation."""
    text = str(claims_text or "").strip()
    matches = list(_CLAIM_START.finditer(text))
    claims: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        claim_body = text[match.end():end].strip()
        claim_number = int(match.group(1))
        claims.append({
            "claim_number": claim_number,
            "text": f"{claim_number}. {claim_body}".strip(),
        })
    return claims


def build_claim_support_matrix(
    application: dict[str, Any],
    claims_text: str,
    mappings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build an auditable, manually curated link from Claims to verified facts.

    This checks traceability and reference consistency only. It does not assess
    whether an example legally or scientifically supports a claim feature.
    """
    if not isinstance(application, dict) or not isinstance(application.get("sections"), list):
        raise ValueError("Некорректная структура документа для матрицы поддержки Claims.")

    claims = parse_claims(claims_text)
    examples_section = next(
        (item for item in application["sections"] if item.get("key") == "examples"),
        {},
    )
    example_items = list(examples_section.get("items") or [])
    examples_by_number = {
        int(item.get("example_number")): item
        for item in example_items
        if item.get("example_number") is not None
    }

    fact_catalog: dict[str, dict[str, Any]] = {}
    duplicate_fact_ids: set[str] = set()
    for example_number, example in examples_by_number.items():
        for fact_ref in example.get("verified_fact_refs") or []:
            fact_id = str(fact_ref.get("fact_id") or "").strip()
            if not fact_id:
                continue
            if fact_id in fact_catalog:
                duplicate_fact_ids.add(fact_id)
                continue
            fact_catalog[fact_id] = {
                "fact_id": fact_id,
                "category": fact_ref.get("category") or "unknown",
                "example_number": example_number,
                "compound_label": example.get("compound_label") or example.get("compound_id"),
                "compound_record_id": example.get("compound_record_id"),
                "source_ids": list(fact_ref.get("source_ids") or []),
                "source_references": list(fact_ref.get("source_references") or []),
            }

    incoming = mappings or []
    mapping_by_claim: dict[int, dict[str, Any]] = {}
    invalid_mapping_rows: list[str] = []
    for row in incoming:
        if not isinstance(row, dict):
            invalid_mapping_rows.append("Строка сопоставления имеет неверный формат.")
            continue
        try:
            number = int(row.get("claim_number"))
        except (TypeError, ValueError):
            invalid_mapping_rows.append("В сопоставлении указан некорректный номер Claims.")
            continue
        if number in mapping_by_claim:
            invalid_mapping_rows.append(f"Для Claim {number} сохранено несколько строк сопоставления.")
            continue
        mapping_by_claim[number] = row

    claim_numbers = [item["claim_number"] for item in claims]
    duplicate_claim_numbers = sorted({
        number for number in claim_numbers if claim_numbers.count(number) > 1
    })
    nonsequential = claim_numbers != list(range(1, len(claim_numbers) + 1))
    invalid_claim_numbers = sorted(set(mapping_by_claim) - set(claim_numbers))
    if invalid_claim_numbers:
        invalid_mapping_rows.append(
            "Сопоставления ссылаются на отсутствующие Claims: "
            + ", ".join(str(item) for item in invalid_claim_numbers) + "."
        )

    evaluated_claims: list[dict[str, Any]] = []
    for claim in claims:
        number = claim["claim_number"]
        mapping = mapping_by_claim.get(number) or {}
        selected_examples = []
        invalid_references: list[str] = []
        seen_examples: set[int] = set()
        for raw_number in mapping.get("example_numbers") or []:
            try:
                example_number = int(raw_number)
            except (TypeError, ValueError):
                invalid_references.append(f"Некорректный номер примера: {raw_number}.")
                continue
            if example_number in seen_examples:
                continue
            seen_examples.add(example_number)
            example = examples_by_number.get(example_number)
            if example is None:
                invalid_references.append(f"Example {example_number} отсутствует в документе.")
                continue
            selected_examples.append({
                "example_number": example_number,
                "compound_label": example.get("compound_label") or example.get("compound_id"),
                "compound_record_id": example.get("compound_record_id"),
            })

        selected_fact_ids = []
        evidence = []
        seen_facts: set[str] = set()
        for raw_fact_id in mapping.get("fact_ids") or []:
            fact_id = str(raw_fact_id).strip()
            if not fact_id or fact_id in seen_facts:
                continue
            seen_facts.add(fact_id)
            fact = fact_catalog.get(fact_id)
            if fact is None:
                invalid_references.append(f"Факт {fact_id or '[пустой ID]'} отсутствует среди verified-фактов.")
                continue
            selected_fact_ids.append(fact_id)
            if fact["example_number"] not in seen_examples:
                invalid_references.append(
                    f"Факт {fact_id} относится к Example {fact['example_number']}, "
                    "который не выбран для этого Claims."
                )
                continue
            evidence.append(fact)

        gaps = []
        if not selected_examples:
            gaps.append("Не выбран экспериментальный пример.")
        if not selected_fact_ids:
            gaps.append("Не выбраны подтверждённые экспериментальные факты.")
        if selected_examples and selected_fact_ids and not evidence:
            gaps.append("Выбранные факты не связаны с указанными примерами.")

        if invalid_references:
            status = "invalid_references"
        elif gaps:
            status = "evidence_gap"
        else:
            status = "mapped_to_verified_facts"

        evaluated_claims.append({
            "claim_number": number,
            "claim_text": claim["text"],
            "status": status,
            "supporting_examples": selected_examples,
            "evidence": evidence,
            "gaps": gaps,
            "invalid_references": invalid_references,
            "rationale": str(mapping.get("rationale") or "").strip(),
        })

    mapped_count = sum(
        1 for item in evaluated_claims
        if item["status"] == "mapped_to_verified_facts"
    )
    invalid_count = sum(len(item["invalid_references"]) for item in evaluated_claims)
    unlinked_claims = [
        item["claim_number"] for item in evaluated_claims
        if item["status"] != "mapped_to_verified_facts"
    ]
    warnings: list[str] = []
    if not claims:
        warnings.append("Текст Claims не содержит пунктов с нумерацией вида «1. ...» или «1) ...».")
    if nonsequential:
        warnings.append("Нумерация Claims не последовательна с единицы.")
    if duplicate_claim_numbers:
        warnings.append(
            "Номера Claims повторяются: " + ", ".join(map(str, duplicate_claim_numbers)) + "."
        )
    if duplicate_fact_ids:
        warnings.append(
            "ID verified-фактов повторяются в нескольких примерах: "
            + ", ".join(sorted(duplicate_fact_ids)) + "."
        )
    if unlinked_claims:
        warnings.append(
            "Нет полной явной цепочки от Claims к экспериментальному примеру и verified-факту "
            "для пунктов: " + ", ".join(map(str, unlinked_claims)) + "."
        )
    warnings.extend(invalid_mapping_rows)

    return {
        "schema_version": "1.0",
        "status": (
            "not_available" if not claims
            else ("complete_traceability" if mapped_count == len(claims) and not warnings
                  else "gaps_detected")
        ),
        "total_claims": len(claims),
        "mapped_claims": mapped_count,
        "unmapped_claims": len(unlinked_claims),
        "unlinked_claim_numbers": unlinked_claims,
        "invalid_reference_count": invalid_count + len(invalid_mapping_rows),
        "claims": evaluated_claims,
        "warnings": warnings,
        "scope_notice": (
            "Матрица проверяет прослеживаемость ссылок на экспериментальные записи. "
            "Статус mapped_to_verified_facts не означает, что сведения юридически или "
            "научно достаточны для поддержки всех признаков пункта Claims."
        ),
        "can_confirm_legal_support": False,
    }
