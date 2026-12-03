from __future__ import annotations

import re
from typing import Any


SECTION_ORDER = (
    ("technical_field", "Technical Field"),
    ("background", "Background"),
    ("summary", "Summary"),
    ("detailed_description", "Detailed Description"),
    ("examples", "Examples"),
    ("claims", "Claims — review template"),
)
REQUIRED_SECTIONS = {"summary", "detailed_description", "examples", "claims"}


def _source_label(source: dict[str, Any]) -> str:
    location = []
    if source.get("page") is not None:
        location.append(f"стр. {source['page']}")
    if source.get("sheet"):
        location.append(f"лист {source['sheet']}")
    if source.get("row") is not None:
        location.append(f"строка {source['row']}")
    if source.get("record_index") is not None:
        location.append(f"запись {source['record_index']}")
    if source.get("field_path"):
        location.append(str(source["field_path"]))
    label = source.get("file_name") or "исходный файл"
    if location:
        label += ", " + ", ".join(location)
    if source.get("excerpt"):
        label += f'; цитата: «{source["excerpt"]}»'
    return label


def _normalize_compound_alias(value: Any) -> str:
    text = str(value or "").strip()
    match = re.fullmatch(r"CMP-(\d+)", text, flags=re.IGNORECASE)
    if match:
        return f"CMP-{int(match.group(1)):04d}"
    return text.casefold()


def _compound_label(example: dict[str, Any]) -> str:
    number = example.get("compound_number")
    if isinstance(number, int) and number > 0:
        return f"CMP-{number:04d}"
    return str(example.get("compound_id") or example.get("compound_record_id") or "без ID")


def assemble_patent_application(draft: dict[str, Any]) -> dict[str, Any]:
    """Assemble a universal, traceable content document from an approved draft.

    The output has a stable section order, normalized example/compound numbering,
    an indexed source register, explicit cross-references, and validation findings.
    It is not a jurisdiction-specific filing package.
    """
    if not isinstance(draft, dict) or not isinstance(draft.get("sections"), dict):
        raise ValueError("Некорректная структура черновика для сборки документа.")

    draft_sections = draft["sections"]
    sections: list[dict[str, Any]] = []
    validation_warnings: list[str] = []
    validation_blockers: list[str] = []
    checks: list[dict[str, Any]] = []

    for key, default_title in SECTION_ORDER:
        section_data = draft_sections.get(key)
        if section_data is None:
            if key in REQUIRED_SECTIONS:
                validation_blockers.append(f"Отсутствует обязательный раздел {default_title}.")
            else:
                checks.append({
                    "check": f"section:{key}",
                    "status": "not_included",
                    "message": f"Необязательный раздел {default_title} не включён.",
                })
            continue

        section = {
            "number": len(sections) + 1,
            "key": key,
            "title": section_data.get("title") or default_title,
        }
        if key == "examples":
            raw_examples = section_data.get("items") or []
            numbered_examples = []
            seen_record_ids: set[str] = set()
            for index, item in enumerate(raw_examples, start=1):
                record_id = str(item.get("compound_record_id") or "")
                if record_id and record_id in seen_record_ids:
                    validation_blockers.append(
                        f"Запись {record_id} повторяется в разделе Examples."
                    )
                if record_id:
                    seen_record_ids.add(record_id)
                numbered_examples.append({
                    **item,
                    "example_number": index,
                    "compound_label": _compound_label(item),
                    "source_ids": [],
                    "source_citations": list(item.get("source_citations") or []),
                })
            section["items"] = numbered_examples
            if not numbered_examples:
                validation_warnings.append("Раздел Examples не содержит экспериментальных примеров.")
        elif key == "claims":
            section["content"] = dict(section_data)
        else:
            section["paragraphs"] = list(section_data.get("paragraphs") or [])
        sections.append(section)

    source_index: list[dict[str, Any]] = []
    source_key_to_id: dict[str, str] = {}
    source_label_to_id: dict[str, str] = {}
    for source in draft.get("source_references") or []:
        if not isinstance(source, dict):
            continue
        label = _source_label(source)
        marker = repr(sorted(source.items()))
        if marker in source_key_to_id:
            continue
        source_id = f"SRC-{len(source_index) + 1:03d}"
        source_key_to_id[marker] = source_id
        source_label_to_id[label] = source_id
        source_index.append({
            "reference_id": source_id,
            "reference_type": "experimental_source",
            "label": label,
            "file_name": source.get("file_name"),
            "page": source.get("page"),
            "sheet": source.get("sheet"),
            "row": source.get("row"),
            "record_index": source.get("record_index"),
            "field_path": source.get("field_path"),
            "excerpt": source.get("excerpt"),
            "url": None,
            "review_status": "verified",
        })

    prior_art_index: dict[str, str] = {}
    for reference in draft.get("prior_art_references") or []:
        if not isinstance(reference, dict):
            continue
        reference_id = f"PA-{len(prior_art_index) + 1:03d}"
        publication_number = str(reference.get("publication_number") or "").strip()
        prior_art_index[publication_number] = reference_id
        source_index.append({
            "reference_id": reference_id,
            "reference_type": "patent_publication",
            "label": (
                f"{publication_number} — {reference.get('title') or 'без названия'}"
            ),
            "publication_number": publication_number,
            "title": reference.get("title"),
            "publication_date": reference.get("publication_date"),
            "url": reference.get("source_url"),
            "disclosure_summary": reference.get("disclosure_summary"),
            "relevance": reference.get("relevance"),
            "review_status": reference.get("review_status") or "pending",
        })

    example_by_record: dict[str, int] = {}
    aliases: dict[str, int] = {}
    compound_index: list[dict[str, Any]] = []
    cross_references: list[dict[str, Any]] = []
    examples_section = next(
        (item for item in sections if item["key"] == "examples"), None
    )
    if examples_section:
        for example in examples_section["items"]:
            number = example["example_number"]
            record_id = str(example.get("compound_record_id") or "")
            if record_id:
                example_by_record[record_id] = number
                aliases[record_id] = number
            compound_id = example.get("compound_id")
            if compound_id:
                aliases[_normalize_compound_alias(compound_id)] = number
            for original_id in example.get("original_ids") or []:
                aliases[_normalize_compound_alias(original_id)] = number
            compound_label = example["compound_label"]
            aliases[_normalize_compound_alias(compound_label)] = number
            compound_index.append({
                "compound_label": compound_label,
                "compound_id": compound_id,
                "compound_record_id": record_id or None,
                "example_number": number,
                "original_ids": list(example.get("original_ids") or []),
            })
            cross_references.append({
                "type": "example_to_compound",
                "from": f"Example {number}",
                "to": compound_label,
                "record_id": record_id or None,
            })

            related_source_ids = []
            all_text = " ".join(
                [str(text) for text in example.get("paragraphs") or []]
                + [str(text) for text in example.get("source_citations") or []]
            )
            for entry in source_index:
                if entry["reference_type"] != "experimental_source":
                    continue
                file_name = str(entry.get("file_name") or "")
                excerpt = str(entry.get("excerpt") or "")
                exact_label_match = bool(entry["label"] and entry["label"] in all_text)
                evidence_match = bool(
                    file_name
                    and file_name in all_text
                    and (not excerpt or excerpt in all_text)
                )
                if exact_label_match or evidence_match:
                    related_source_ids.append(entry["reference_id"])
            example["source_ids"] = sorted(set(related_source_ids))
            for fact_ref in example.get("verified_fact_refs") or []:
                fact_source_ids = []
                for source in fact_ref.get("source_references") or []:
                    marker = repr(sorted(source.items()))
                    source_id = source_key_to_id.get(marker)
                    if source_id:
                        fact_source_ids.append(source_id)
                fact_ref["source_ids"] = sorted(set(fact_source_ids))
            if example["source_ids"]:
                cross_references.append({
                    "type": "example_to_sources",
                    "from": f"Example {number}",
                    "to": example["source_ids"],
                })

    # Attach a numbered patent-publication reference to each Background paragraph.
    background = next(
        (item for item in sections if item["key"] == "background"), None
    )
    if background:
        for paragraph in background.get("paragraphs", []):
            if not isinstance(paragraph, dict):
                continue
            publication_number = str(paragraph.get("publication_number") or "").strip()
            reference_id = prior_art_index.get(publication_number)
            if reference_id:
                paragraph["reference_id"] = reference_id
                cross_references.append({
                    "type": "background_to_prior_art",
                    "from": "Background",
                    "to": reference_id,
                    "publication_number": publication_number,
                })

    # Validate that all compound references in Markush/Claims resolve to an example.
    claims = next((item for item in sections if item["key"] == "claims"), None)
    if claims:
        content = claims.get("content") or {}
        for variable in content.get("variables") or []:
            resolved = []
            missing = []
            for alias in variable.get("supporting_compound_ids") or []:
                normalized = _normalize_compound_alias(alias)
                number = aliases.get(normalized)
                if number is None:
                    missing.append(str(alias))
                elif number not in resolved:
                    resolved.append(number)
            variable["supporting_examples"] = [
                f"Example {number}" for number in sorted(resolved)
            ]
            if missing:
                validation_warnings.append(
                    f"{variable.get('variable')}: ссылки на неизвестные соединения: "
                    + ", ".join(missing)
                )
            if resolved:
                cross_references.append({
                    "type": "claim_variable_to_examples",
                    "from": str(variable.get("variable") or "R-group"),
                    "to": [f"Example {number}" for number in sorted(resolved)],
                })

        for combination in content.get("experimentally_supported_combinations") or []:
            resolved = []
            missing = []
            for alias in combination.get("supporting_compounds") or []:
                normalized = _normalize_compound_alias(alias)
                number = aliases.get(normalized)
                if number is None:
                    missing.append(str(alias))
                elif number not in resolved:
                    resolved.append(number)
            combination["supporting_examples"] = [
                f"Example {number}" for number in sorted(resolved)
            ]
            if missing:
                validation_warnings.append(
                    "Комбинация R-групп ссылается на неизвестные соединения: "
                    + ", ".join(missing)
                )
            if resolved:
                cross_references.append({
                    "type": "supported_combination_to_examples",
                    "from": "Claims / experimentally supported combination",
                    "to": [f"Example {number}" for number in sorted(resolved)],
                })

    for required in sorted(REQUIRED_SECTIONS):
        exists = any(section["key"] == required for section in sections)
        checks.append({
            "check": f"section:{required}",
            "status": "passed" if exists else "failed",
            "message": (
                "Раздел включён."
                if exists else "Раздел отсутствует."
            ),
        })

    expected_examples = len((draft_sections.get("examples") or {}).get("items") or [])
    resolved_examples = len(example_by_record)
    checks.append({
        "check": "example_compound_linkage",
        "status": "passed" if resolved_examples == expected_examples else "warning",
        "message": (
            f"Связано примеров с записями соединений: {resolved_examples}/{expected_examples}."
        ),
    })
    if resolved_examples != expected_examples:
        validation_warnings.append(
            "Не для каждого примера задан уникальный ID записи соединения."
        )

    if not any(item["reference_type"] == "patent_publication" and
               item["review_status"] == "verified" for item in source_index):
        validation_warnings.append(
            "В реестре документа нет проверенных патентных публикаций уровня техники."
        )

    application = {
        "schema_version": "1.0",
        "document_type": "universal_patent_application_content_draft",
        "status": "assembled_working_draft",
        "title": str(
            draft.get("invention_title")
            or (draft.get("sections", {}).get("summary", {}).get("paragraphs") or [""])[0]
        ),
        "project_name": draft.get("project_name"),
        "target_jurisdiction": draft.get("target_jurisdiction"),
        "created_at": draft.get("created_at"),
        "source_policy": draft.get("source_policy"),
        "section_order": [section["key"] for section in sections],
        "sections": sections,
        "compound_index": compound_index,
        "reference_index": source_index,
        "cross_references": cross_references,
        "validation": {
            "status": "review_required",
            "checks": checks,
            "warnings": validation_warnings,
            "blockers": validation_blockers + list(draft.get("blocking_items") or []),
            "can_proceed_to_expert_review": not validation_blockers,
        },
        "notices": [
            "Универсальная сборка содержательной части патентной заявки; не полный комплект документов для подачи.",
            "Структура и формальные требования должны быть адаптированы к выбранной юрисдикции и актуальным правилам подачи.",
            "Claims остаётся шаблоном для патентного специалиста; нумерация и перекрёстные ссылки не подтверждают патентоспособность.",
        ],
    }
    return application


def render_application_markdown(application: dict[str, Any]) -> str:
    """Render the assembled application into a stable Markdown document."""
    if not isinstance(application, dict) or not isinstance(application.get("sections"), list):
        raise ValueError("Некорректная структура собранной заявки.")

    lines = [
        "# Проект содержательной части патентной заявки",
        "",
        f"Проект: {application.get('project_name') or 'не указан'}",
        f"Целевая юрисдикция: {application.get('target_jurisdiction') or 'не определена'}",
        f"Статус: {application.get('status') or 'не указан'}",
        "",
        "> Универсальный рабочий документ. Не является полным комплектом для подачи.",
        "",
    ]
    for section in application["sections"]:
        lines.extend([f"## {section['number']}. {section['title']}", ""])
        key = section["key"]
        if key == "examples":
            for example in section.get("items") or []:
                lines.extend([
                    f"### Example {example['example_number']} — {example['compound_label']}",
                    "",
                ])
                lines.extend(str(paragraph) + "\n" for paragraph in example.get("paragraphs") or [])
                if example.get("source_ids"):
                    lines.extend([f"Источники: {', '.join(example['source_ids'])}", ""])
        elif key == "claims":
            content = section.get("content") or {}
            lines.extend([
                str(content.get("notice") or ""),
                "",
                str(content.get("template") or "[Шаблон Claims отсутствует.]"),
                "",
                "Экспериментально представленные комбинации:",
                "",
            ])
            for combination in content.get("experimentally_supported_combinations") or []:
                pattern = combination.get("pattern") or {}
                rendered = "; ".join(f"{name} = {value}" for name, value in pattern.items())
                support = ", ".join(combination.get("supporting_examples") or [])
                lines.append(f"- {rendered or 'комбинация не описана'}; {support or 'пример не найден'}")
            lines.append("")
        else:
            for paragraph in section.get("paragraphs") or []:
                if isinstance(paragraph, dict):
                    lines.append(str(paragraph.get("text") or ""))
                    if paragraph.get("reference_id"):
                        lines.append(f"Ссылка: {paragraph['reference_id']}")
                else:
                    lines.append(str(paragraph))
                lines.append("")
    lines.extend(["## Указатель соединений", ""])
    for item in application.get("compound_index") or []:
        lines.append(
            f"- {item['compound_label']} — Example {item['example_number']}"
        )
    lines.extend(["", "## Указатель источников", ""])
    for item in application.get("reference_index") or []:
        lines.append(
            f"- {item['reference_id']} [{item['review_status']}]: {item['label']}"
            + (f" — {item['url']}" if item.get("url") else "")
        )
    lines.extend(["", "## Перекрёстные ссылки", ""])
    for item in application.get("cross_references") or []:
        lines.append(f"- {item['from']} → {', '.join(item['to']) if isinstance(item['to'], list) else item['to']}")
    validation = application.get("validation") or {}
    lines.extend(["", "## Проверки документа", ""])
    for check in validation.get("checks") or []:
        lines.append(f"- {check['status']}: {check['message']}")
    for warning in validation.get("warnings") or []:
        lines.append(f"- Предупреждение: {warning}")
    for blocker in validation.get("blockers") or []:
        lines.append(f"- Требует закрытия: {blocker}")
    lines.extend(["", "## Ограничения", ""])
    lines.extend(f"- {notice}" for notice in application.get("notices") or [])
    return "\n".join(lines)
