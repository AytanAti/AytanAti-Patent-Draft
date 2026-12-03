from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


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


def _fact_sources(fact: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        source for source in fact.get("sources", [])
        if isinstance(source, dict) and source.get("file_name")
    ]


def _compound_label(compound: dict[str, Any]) -> str:
    number = compound.get("compound_number")
    identifier = compound.get("compound_id") or "без ID"
    return f"CMP-{number:04d} ({identifier})" if number else str(identifier)


def _format_values(values: list[Any]) -> str:
    clean = [str(value) for value in values if value not in (None, "", [], {})]
    return "; ".join(clean) if clean else "[сведения отсутствуют в подтверждённых материалах]"


def _make_fact_paragraph(
    category: str,
    compound: dict[str, Any],
    fact: dict[str, Any],
    sources: list[dict[str, Any]],
) -> str:
    label = _compound_label(compound)
    if category == "synthesis":
        fields = []
        if fact.get("description"):
            fields.append(f"Описание: {fact['description']}")
        for key, title in (
            ("starting_materials", "Исходные вещества"),
            ("reagents", "Реагенты"),
            ("solvents", "Растворители"),
        ):
            if fact.get(key):
                fields.append(f"{title}: {_format_values(fact[key])}")
        for key, title in (
            ("temperature", "Температура"),
            ("reaction_time", "Продолжительность"),
        ):
            if fact.get(key) is not None:
                fields.append(f"{title}: {fact[key]}")
        if fact.get("yield_percent") is not None:
            fields.append(f"Выход: {fact['yield_percent']} %")
        return f"Для соединения {label}. " + ". ".join(fields) + "."

    if category == "characterization":
        details = f"Метод: {fact.get('method') or '[не указан]'}. "
        if fact.get("result"):
            details += f"Результат: {fact['result']}."
        else:
            details += "Результат в подтверждённых данных не указан."
        return f"Характеризация соединения {label}. {details}"

    fields = []
    for key, title in (
        ("assay", "Тест"),
        ("target", "Мишень"),
        ("endpoint", "Показатель"),
        ("value_raw", "Исходное значение"),
        ("unit", "Единица"),
        ("conditions", "Условия"),
    ):
        if fact.get(key) not in (None, ""):
            fields.append(f"{title}: {fact[key]}")
    if fact.get("value_raw") is None and fact.get("value") is not None:
        fields.append(f"Числовое значение: {fact['value']}")
    return (
        f"Результат биологического испытания соединения {label}. "
        + ". ".join(fields)
        + "."
    )


def build_patent_draft(
    project_name: str,
    compound_records: list[dict[str, Any]],
    research_facts: list[dict[str, Any]],
    markush_proposal: dict[str, Any],
    patent_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a traceable patent-application working draft from reviewed data only.

    This deterministic builder does not create missing chemistry, biological
    results, literature context, legal conclusions or unsupported Markush
    combinations. It deliberately labels claim wording as a review template.
    """
    if not isinstance(markush_proposal, dict) or not markush_proposal.get("scaffold_smarts"):
        raise ValueError("Для подготовки описания требуется сохранённое Markush-предложение.")

    records_by_id = {
        item.get("id"): item
        for item in compound_records
        if item.get("id")
    }
    selected = markush_proposal.get("selected_compounds") or []
    selected_ids = [
        item.get("record_id")
        for item in selected
        if item.get("record_id")
    ]
    if not selected_ids:
        raise ValueError(
            "В Markush-предложении отсутствует список связанных записей реестра."
        )

    selected_records = [
        records_by_id[record_id]
        for record_id in selected_ids
        if record_id in records_by_id
    ]
    missing_ids = sorted(set(selected_ids) - set(records_by_id))
    if not selected_records:
        raise ValueError(
            "Соединения из Markush-предложения не найдены в текущем реестре проекта."
        )

    selected_id_set = {item["id"] for item in selected_records}
    verified_facts = [
        item for item in research_facts
        if item.get("review_status") == "verified"
        and item.get("matched_compound_record_id") in selected_id_set
    ]
    facts_by_compound: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for item in verified_facts:
        compound_id = item.get("matched_compound_record_id")
        category = item.get("category")
        if category not in {"synthesis", "characterization", "biological_activity"}:
            continue
        facts_by_compound.setdefault(
            compound_id,
            {"synthesis": [], "characterization": [], "biological_activity": []},
        )[category].append(item)

    sources_used: list[dict[str, Any]] = []
    source_markers: set[str] = set()

    def register_sources(sources: list[dict[str, Any]]) -> list[str]:
        labels = []
        for source in sources:
            label = _source_label(source)
            labels.append(label)
            marker = repr(sorted(source.items()))
            if marker not in source_markers:
                source_markers.add(marker)
                sources_used.append(source)
        return labels

    patent_context = patent_context or {}
    invention_title = str(patent_context.get("invention_title") or "").strip()
    technical_field = str(patent_context.get("technical_field") or "").strip()
    technical_problem = str(patent_context.get("technical_problem") or "").strip()
    proposed_solution = str(patent_context.get("proposed_solution") or "").strip()
    intended_use = str(patent_context.get("intended_use") or "").strip()
    target_jurisdiction = str(patent_context.get("target_jurisdiction") or "").strip()
    prior_art_references = [
        item for item in (patent_context.get("prior_art_references") or [])
        if isinstance(item, dict)
    ]
    verified_prior_art = [
        item for item in prior_art_references
        if item.get("review_status") == "verified"
        and all(str(item.get(key) or "").strip() for key in (
            "publication_number", "title", "publication_date", "source_url",
            "disclosure_summary", "relevance",
        ))
    ]

    support = markush_proposal.get("experimental_support") or {}
    r_groups = markush_proposal.get("r_group_options") or []
    patterns = markush_proposal.get("observed_compound_patterns") or []
    scaffold = markush_proposal["scaffold_smarts"]

    unreviewed_compounds = [
        item for item in selected_records
        if item.get("validation_status") != "verified"
    ]

    summary_lines = [
        f"Рабочее название: {invention_title or '[требуется определить по объекту и назначению разработки]'}.",
        (
            f"Для проекта «{project_name or 'без названия'}» подготовлено "
            f"структурное предложение на основе {len(selected_records)} выбранных "
            f"записей соединений из реестра."
        ),
        (
            f"Алгоритм RDKit сформировал общее ядро SMARTS {scaffold} "
            f"({markush_proposal.get('method', {}).get('mcs_atoms', '—')} атомов и "
            f"{markush_proposal.get('method', {}).get('mcs_bonds', '—')} связей "
            "в результате поиска MCS)."
        ),
        (
            f"Выявлено точек вариации: {len(r_groups)}; "
            f"экспериментально представленных комбинаций заместителей: {len(patterns)}."
        ),
        *(
            [f"Техническая проблема по описанию команды: {technical_problem}."]
            if technical_problem else []
        ),
        *(
            [f"Предлагаемое решение по описанию команды: {proposed_solution}."]
            if proposed_solution else []
        ),
        (
            f"К подготовке включено подтверждённых экспертами фактов: "
            f"{len(verified_facts)}. Факты без статуса verified или без связи "
            "с выбранным соединением в разделы заявки не включались."
        ),
        (
            f"Структурных записей, которые ещё не имеют статуса экспертной проверки "
            f"verified: {len(unreviewed_compounds)}."
        ),
    ]

    description = [
        {
            "text": (
                "Общее структурное ядро и точки замещения в настоящем рабочем "
                "документе представлены в виде SMARTS. Это машинно-читаемое "
                "представление, которое должно быть проверено химиком и дополнено "
                "графическим изображением и химически корректным описанием."
            ),
            "sources": [],
        },
        {
            "text": f"SMARTS общего ядра с точками замещения: {scaffold}.",
            "sources": [],
        },
    ]

    for group in r_groups:
        options = group.get("observed_options") or []
        rendered_options = []
        for option in options:
            support_items = option.get("supporting_compounds") or []
            compound_labels = [
                str(item.get("compound_id") or item.get("record_id") or "без ID")
                for item in support_items
            ]
            rendered_options.append(
                f"{option.get('label')}: {option.get('smiles')} "
                f"(экспериментальная поддержка: {_format_values(compound_labels)})"
            )
        description.append({
            "text": (
                f"Для позиции {group.get('r_group')} (индекс атома общего ядра "
                f"{group.get('core_atom_index')}; тип связи {group.get('attachment_bond')}) "
                f"в выбранной выборке наблюдались следующие варианты: "
                f"{_format_values(rendered_options)}."
            ),
            "sources": [],
        })

    for pattern in patterns:
        support_items = pattern.get("supporting_compounds") or []
        labels = [
            str(item.get("compound_id") or item.get("record_id") or "без ID")
            for item in support_items
        ]
        pattern_text = "; ".join(
            f"{key} = {value}"
            for key, value in (pattern.get("pattern") or {}).items()
        )
        description.append({
            "text": (
                f"Экспериментально представленная комбинация: {pattern_text}. "
                f"Подтверждающие записи реестра: {_format_values(labels)}."
            ),
            "sources": [],
        })

    scope_variants = markush_proposal.get("scope_variants") or []
    for variant in scope_variants:
        direct_count = int(variant.get("directly_observed_combination_count") or 0)
        total_count = int(variant.get("combination_count") or 0)
        unobserved_count = int(variant.get("unobserved_combination_count") or 0)
        description.append({
            "text": (
                f"Вариант объёма Markush «{variant.get('title', 'без названия')}»: "
                f"{variant.get('scope_expression', '')}. В наборе прямо наблюдались "
                f"{direct_count} из {total_count} разрешённых комбинаций; "
                f"без прямого подтверждения остаются {unobserved_count}. "
                "Эта сводка описывает покрытие текущим набором и не оценивает "
                "юридическую достаточность притязаний."
            ),
            "sources": [],
        })

    examples = []
    unreviewed_table_observations = 0
    for compound in selected_records:
        compound_id = compound["id"]
        payload = compound.get("record") or {}
        structure = payload.get("structure") or {}
        record_facts = facts_by_compound.get(
            compound_id,
            {"synthesis": [], "characterization": [], "biological_activity": []},
        )
        paragraphs = []
        citations = []
        verified_fact_refs = []
        compound_sources = [
            source for source in payload.get("sources", [])
            if isinstance(source, dict) and source.get("file_name")
        ]
        if structure.get("canonical_smiles") or structure.get("smiles"):
            paragraphs.append(
                "Структура, импортированная в реестр (требует проверки): "
                + str(structure.get("canonical_smiles") or structure.get("smiles"))
                + "."
            )
        if compound_sources:
            paragraphs.append(
                "Источник структурной записи: "
                + "; ".join(register_sources(compound_sources))
                + "."
            )
        if structure.get("formula"):
            paragraphs.append(f"Указанная в реестре молекулярная формула: {structure['formula']}.")
        if structure.get("molecular_weight") is not None:
            paragraphs.append(
                f"Молекулярная масса, рассчитанная/сохранённая в реестре: "
                f"{structure['molecular_weight']}."
            )

        for category in ("synthesis", "characterization", "biological_activity"):
            for fact_row in record_facts[category]:
                fact = fact_row.get("fact") or {}
                sources = _fact_sources(fact)
                paragraphs.append(_make_fact_paragraph(category, compound, fact, sources))
                citations.extend(register_sources(sources))
                if fact_row.get("id"):
                    verified_fact_refs.append({
                        "fact_id": str(fact_row["id"]),
                        "category": category,
                        "source_references": sources,
                    })

        verified_activity_keys = {
            tuple(str(fact.get(field) or "").strip().casefold() for field in (
                "assay", "target", "endpoint", "value_raw", "unit", "conditions"
            ))
            for fact_row in record_facts["biological_activity"]
            for fact in [fact_row.get("fact") or {}]
        }
        pending_observations = []
        for activity in payload.get("biological_activity", []) or []:
            activity_key = tuple(
                str(activity.get(field) or "").strip().casefold()
                for field in ("assay", "target", "endpoint", "value_raw", "unit", "conditions")
            )
            if activity_key in verified_activity_keys:
                continue
            sources = activity.get("sources") or []
            paragraphs.append(
                "Табличное наблюдение — ожидает экспертного подтверждения: "
                + _make_fact_paragraph(
                    "biological_activity", compound, activity, sources
                )
            )
            citations.extend(register_sources(sources))
            pending_observations.append({
                "category": "biological_activity",
                "review_status": "pending",
                "value_raw": activity.get("value_raw"),
                "sources": sources,
            })
            unreviewed_table_observations += 1

        if not any(record_facts.values()):
            paragraphs.append(
                "[Подтверждённые сведения о синтезе, характеризации и биологической "
                "активности для этого соединения отсутствуют. Требуется внести "
                "проверенные экспериментальные данные.]"
            )
        has_reviewed_facts = any(record_facts.values())
        example_title = (
            f"Экспериментальный пример для {_compound_label(compound)}"
            if has_reviewed_facts
            else (
                f"Запись {_compound_label(compound)} — экспериментальный пример "
                "требует подтверждённых данных"
            )
        )
        examples.append({
            "compound_record_id": compound_id,
            "compound_id": compound.get("compound_id"),
            "compound_number": compound.get("compound_number"),
            "original_ids": list(payload.get("original_ids") or []),
            "title": example_title,
            "paragraphs": paragraphs,
            "source_citations": citations,
            "verified_fact_refs": verified_fact_refs,
            "unreviewed_source_observations": pending_observations,
            "review_status": "draft_requires_expert_review",
        })

    claim_variables = []
    for group in r_groups:
        claim_variables.append({
            "variable": group.get("r_group"),
            "observed_options": [
                option.get("smiles")
                for option in group.get("observed_options", [])
            ],
            "supporting_compound_ids": sorted({
                str(support_item.get("compound_id") or support_item.get("record_id"))
                for option in group.get("observed_options", [])
                for support_item in option.get("supporting_compounds", [])
            }),
        })

    observed_pattern_text = [
        {
            "pattern": pattern.get("pattern") or {},
            "supporting_compounds": [
                item.get("compound_id") or item.get("record_id")
                for item in pattern.get("supporting_compounds", [])
            ],
        }
        for pattern in patterns
    ]

    blocking_items = [
        "Не определено рабочее название изобретения." if not invention_title else
        "Рабочее название изобретения введено командой и требует финального согласования.",
        "Полнота поиска уровня техники и выводы о новизне/изобретательском уровне не оценивались.",
        "SMARTS необходимо преобразовать и проверить как химическое изображение/описание структуры.",
        "Сведения об известных публикациях включены только из записей, отмеченных пользователем как проверенные; полнота патентного поиска не подтверждается.",
        "Объём независимых и зависимых притязаний, терминология и юрисдикционная форма требуют решения патентного специалиста.",
        "Экспериментальная поддержка распространяется только на перечисленные соединения и комбинации заместителей; все возможные комбинации R-групп не подтверждены.",
    ]
    if not verified_facts:
        blocking_items.append(
            "Нет подтверждённых фактологических записей из документов, связанных с выбранными соединениями."
        )
    compounds_without_synthesis = [
        item for item in selected_records
        if not facts_by_compound.get(item["id"], {}).get("synthesis")
    ]
    if compounds_without_synthesis:
        blocking_items.append(
            f"Для {len(compounds_without_synthesis)} выбранных соединений отсутствует "
            "подтверждённое описание синтеза; соответствующие Examples нельзя считать полными."
        )
    if unreviewed_compounds:
        blocking_items.append(
            f"{len(unreviewed_compounds)} структурных записей из Markush-набора "
            "не имеют статуса verified и требуют проверки химиком."
        )
    if missing_ids:
        blocking_items.append(
            "Часть записей, использованных при расчёте Markush, отсутствует в текущем реестре: "
            + ", ".join(missing_ids)
        )
    if markush_proposal.get("mapping_warnings"):
        blocking_items.append(
            "Имеются предупреждения о симметрийно эквивалентном сопоставлении общего ядра; "
            "позиции заместителей требуют проверки."
        )

    technical_field_paragraphs = []
    if technical_field:
        technical_field_paragraphs.append(technical_field)
    else:
        technical_field_paragraphs.append(
            "[Не заполнено: требуется определить техническую область разработки.]"
        )
    if intended_use:
        technical_field_paragraphs.append("Указанное назначение разработки: " + intended_use)
    if target_jurisdiction:
        technical_field_paragraphs.append(
            "Целевая юрисдикция / маршрут подготовки: " + target_jurisdiction
        )

    background_paragraphs = []
    for reference in verified_prior_art:
        background_paragraphs.append({
            "text": (
                f"{reference['publication_number']} — {reference['title']} "
                f"({reference['publication_date']}). "
                f"Раскрытие по данным проверенной записи: {reference['disclosure_summary']} "
                f"Значение для рассматриваемой разработки: {reference['relevance']}"
            ),
            "source_url": reference["source_url"],
            "publication_number": reference["publication_number"],
        })
    if not background_paragraphs:
        background_paragraphs.append({
            "text": (
                "[Не сформировано: добавьте патентные публикации, проверьте их "
                "содержание и отметьте проверенные записи. Система не выполняет "
                "самостоятельный патентный поиск.]"
            ),
            "source_url": None,
        })

    claims = {
        "status": "claim_template_requires_patent_attorney",
        "template": (
            "1. Соединение, содержащее общее структурное ядро, представленное на "
            "формуле/рисунке (I), где R-группы выбраны из вариантов, перечисленных "
            "в описании, при этом объём сочетаний R-групп должен быть ограничен "
            "поддержанными материалами и отдельно проверен патентным специалистом."
        ),
        "scaffold_smarts_for_review": scaffold,
        "variables": claim_variables,
        "experimentally_supported_combinations": observed_pattern_text,
        "scope_variants": [
            {
                "id": item.get("id"),
                "title": item.get("title"),
                "scope_expression": item.get("scope_expression"),
                "combination_count": item.get("combination_count"),
                "directly_observed_combination_count": item.get(
                    "directly_observed_combination_count"
                ),
                "unobserved_combination_count": item.get(
                    "unobserved_combination_count"
                ),
                "dataset_observation_fraction": item.get(
                    "dataset_observation_fraction"
                ),
            }
            for item in scope_variants
        ],
        "not_supported_by_current_dataset": (
            "Любые перекрёстные комбинации заместителей, которые отсутствуют в "
            "перечне экспериментально представленных комбинаций, не подтверждены "
            "экспериментальными данными."
        ),
        "blocking_items": blocking_items,
        "notice": (
            "Текст является структурным шаблоном для обсуждения с патентным "
            "специалистом, а не готовым пунктом формулы изобретения."
        ),
    }

    return {
        "schema_version": "1.0",
        "status": "draft_requires_expert_review",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project_name": project_name,
        "invention_title": invention_title or None,
        "technical_problem": technical_problem or None,
        "proposed_solution": proposed_solution or None,
        "intended_use": intended_use or None,
        "source_policy": (
            "В утверждения о поддержке включены только research_facts со статусом "
            "verified, связанные с выбранными соединениями. Исходные табличные "
            "наблюдения без экспертного подтверждения показаны отдельно и помечены "
            "как ожидающие проверки; неизвестные сведения оставлены как заполнители. "
            "LLM и внешние источники при генерации не использовались."
        ),
        "data_coverage": {
            "selected_compounds": len(selected_records),
            "missing_compound_records": len(missing_ids),
            "verified_research_facts": len(verified_facts),
            "synthesis_facts": sum(
                1 for item in verified_facts if item.get("category") == "synthesis"
            ),
            "characterization_facts": sum(
                1 for item in verified_facts if item.get("category") == "characterization"
            ),
            "biological_activity_facts": sum(
                1 for item in verified_facts if item.get("category") == "biological_activity"
            ),
            "unreviewed_table_observations": unreviewed_table_observations,
            "compounds_without_verified_synthesis": len(compounds_without_synthesis),
            "unique_source_references": len(sources_used),
        },
        "target_jurisdiction": target_jurisdiction or None,
        "prior_art_references": prior_art_references,
        "verified_prior_art_count": len(verified_prior_art),
        "sections": {
            "technical_field": {
                "title": "Technical Field",
                "paragraphs": technical_field_paragraphs,
            },
            "background": {
                "title": "Background",
                "paragraphs": background_paragraphs,
            },
            "summary": {
                "title": "Summary",
                "paragraphs": summary_lines,
            },
            "detailed_description": {
                "title": "Detailed Description",
                "paragraphs": description,
            },
            "examples": {
                "title": "Examples",
                "items": examples,
            },
            "claims": {
                "title": "Claims — review template",
                **claims,
            },
        },
        "source_references": sources_used,
        "blocking_items": blocking_items,
        "notices": [
            "Документ является черновиком и не предназначен для подачи без проверки химиком и патентным специалистом.",
            "Маркуш-предложение и список фактов не подтверждают патентоспособность.",
            "Система не выполняет самостоятельный поиск патентов; полноту уровня техники и патентоспособность должен оценить специалист.",
        ],
    }
