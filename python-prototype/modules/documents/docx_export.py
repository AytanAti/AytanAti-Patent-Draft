from __future__ import annotations

from io import BytesIO
from typing import Any


def _add_cell_text(cell, value: Any) -> None:
    cell.text = "" if value is None else str(value)


def _add_bullet_list(document, values: list[Any]) -> None:
    for value in values:
        document.add_paragraph(str(value), style="List Bullet")


def _add_source_table(document, sources: list[dict[str, Any]]) -> None:
    if not sources:
        document.add_paragraph("Подтверждённые ссылки на исходные материалы отсутствуют.")
        return

    table = document.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    headers = ("№", "Файл", "Расположение", "Цитата", "Field path")
    for cell, label in zip(table.rows[0].cells, headers):
        _add_cell_text(cell, label)

    for index, source in enumerate(sources, start=1):
        location = []
        if source.get("page") is not None:
            location.append(f"стр. {source['page']}")
        if source.get("sheet"):
            location.append(f"лист {source['sheet']}")
        if source.get("row") is not None:
            location.append(f"строка {source['row']}")
        if source.get("record_index") is not None:
            location.append(f"запись {source['record_index']}")
        row = table.add_row().cells
        values = (
            index,
            source.get("file_name", "—"),
            "; ".join(location) or "—",
            source.get("excerpt") or "—",
            source.get("field_path") or "—",
        )
        for cell, value in zip(row, values):
            _add_cell_text(cell, value)


def build_patent_docx(draft: dict[str, Any]) -> bytes:
    """Create an editable DOCX working draft; this is not a jurisdiction template."""
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Inches, Pt
    except ImportError as exc:
        raise RuntimeError(
            "Для экспорта DOCX установите зависимость python-docx."
        ) from exc

    if not isinstance(draft, dict) or not isinstance(draft.get("sections"), dict):
        raise ValueError("Некорректная структура черновика патентной заявки.")

    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.75)
    section.bottom_margin = Inches(0.75)
    section.left_margin = Inches(0.9)
    section.right_margin = Inches(0.9)

    normal = document.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10.5)

    title = document.add_heading("Черновик патентной заявки", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle = document.add_paragraph(
        "Рабочий документ. Не предназначен для подачи без проверки химиком "
        "и патентным специалистом."
    )
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER

    document.add_paragraph(f"Проект: {draft.get('project_name') or 'не указано'}")
    document.add_paragraph(f"Статус: {draft.get('status') or 'не указан'}")
    document.add_paragraph(f"Дата формирования: {draft.get('created_at') or 'не указана'}")
    document.add_paragraph(
        "Принцип включения данных: " + str(draft.get("source_policy") or "не указан")
    )

    coverage = draft.get("data_coverage") or {}
    document.add_heading("Покрытие исходными данными", level=1)
    coverage_table = document.add_table(rows=1, cols=2)
    coverage_table.style = "Table Grid"
    _add_cell_text(coverage_table.rows[0].cells[0], "Показатель")
    _add_cell_text(coverage_table.rows[0].cells[1], "Количество")
    coverage_labels = [
        ("Выбранные записи соединений", "selected_compounds"),
        ("Подтверждённые научные факты", "verified_research_facts"),
        ("Факты синтеза", "synthesis_facts"),
        ("Факты характеризации", "characterization_facts"),
        ("Факты биологической активности", "biological_activity_facts"),
        ("Табличные наблюдения, ожидающие проверки", "unreviewed_table_observations"),
        ("Соединения без подтверждённого описания синтеза", "compounds_without_verified_synthesis"),
        ("Ссылки на источники", "unique_source_references"),
    ]
    for label, key in coverage_labels:
        cells = coverage_table.add_row().cells
        _add_cell_text(cells[0], label)
        _add_cell_text(cells[1], coverage.get(key, 0))

    for section_key in ("summary", "detailed_description"):
        section_data = draft["sections"].get(section_key) or {}
        heading = section_data.get("title") or section_key.replace("_", " ").title()
        document.add_heading(heading, level=1)
        for item in section_data.get("paragraphs", []):
            if isinstance(item, dict):
                document.add_paragraph(str(item.get("text") or ""))
                if item.get("sources"):
                    document.add_paragraph(
                        "Источники: " + "; ".join(map(str, item["sources"]))
                    )
            else:
                document.add_paragraph(str(item))

    for section_key in ("technical_field", "background"):
        section_data = draft["sections"].get(section_key) or {}
        heading = section_data.get("title") or section_key.replace("_", " ").title()
        document.add_heading(heading, level=1)
        for item in section_data.get("paragraphs", []):
            if isinstance(item, dict):
                document.add_paragraph(str(item.get("text") or ""))
                if item.get("source_url"):
                    document.add_paragraph(
                        "Источник: " + str(item["source_url"])
                    )
            else:
                document.add_paragraph(str(item))

    prior_art = [
        item for item in (draft.get("prior_art_references") or [])
        if isinstance(item, dict)
    ]
    if prior_art:
        document.add_heading("Реестр публикаций уровня техники", level=1)
        table = document.add_table(rows=1, cols=6)
        table.style = "Table Grid"
        headers = (
            "Номер публикации", "Название", "Дата", "URL",
            "Раскрытие", "Релевантность",
        )
        for cell, label in zip(table.rows[0].cells, headers):
            _add_cell_text(cell, label)
        for item in prior_art:
            cells = table.add_row().cells
            values = (
                item.get("publication_number"),
                item.get("title"),
                item.get("publication_date"),
                item.get("source_url"),
                item.get("disclosure_summary"),
                item.get("relevance"),
            )
            for cell, value in zip(cells, values):
                _add_cell_text(cell, value)
            if item.get("review_status") != "verified":
                document.add_paragraph(
                    f"Не проверено: {item.get('publication_number') or item.get('title') or 'запись'}"
                )

    examples = (draft["sections"].get("examples") or {}).get("items") or []
    document.add_heading("Examples", level=1)
    if not examples:
        document.add_paragraph("[Экспериментальные примеры отсутствуют.]")
    for example in examples:
        document.add_heading(str(example.get("title") or "Экспериментальный пример"), level=2)
        for paragraph in example.get("paragraphs", []):
            document.add_paragraph(str(paragraph))
        if example.get("source_citations"):
            document.add_paragraph("Источники:")
            _add_bullet_list(document, example["source_citations"])

    claims = draft["sections"].get("claims") or {}
    document.add_heading("Claims — шаблон для патентного специалиста", level=1)
    warning = document.add_paragraph(str(claims.get("notice") or "Требуется правовая проверка."))
    if warning.runs:
        warning.runs[0].bold = True
    document.add_paragraph(str(claims.get("template") or "[Шаблон не сформирован.]"))

    scaffold = claims.get("scaffold_smarts_for_review")
    if scaffold:
        document.add_paragraph("SMARTS общего ядра для технической проверки:")
        code_paragraph = document.add_paragraph()
        run = code_paragraph.add_run(str(scaffold))
        run.font.name = "Consolas"
        run.font.size = Pt(9)

    variables = claims.get("variables") or []
    if variables:
        document.add_heading("Переменные и наблюдавшиеся варианты", level=2)
        table = document.add_table(rows=1, cols=3)
        table.style = "Table Grid"
        for cell, label in zip(
            table.rows[0].cells,
            ("Переменная", "Наблюдавшиеся заместители (SMILES)", "Поддерживающие соединения"),
        ):
            _add_cell_text(cell, label)
        for variable in variables:
            cells = table.add_row().cells
            _add_cell_text(cells[0], variable.get("variable"))
            _add_cell_text(cells[1], "; ".join(
                str(value) for value in variable.get("observed_options", [])
            ))
            _add_cell_text(cells[2], "; ".join(
                str(value) for value in variable.get("supporting_compound_ids", [])
            ))

    combinations = claims.get("experimentally_supported_combinations") or []
    document.add_heading("Экспериментально представленные комбинации", level=2)
    if combinations:
        table = document.add_table(rows=1, cols=2)
        table.style = "Table Grid"
        _add_cell_text(table.rows[0].cells[0], "Комбинация R-групп")
        _add_cell_text(table.rows[0].cells[1], "Поддерживающие соединения")
        for item in combinations:
            cells = table.add_row().cells
            pattern = item.get("pattern") or {}
            _add_cell_text(
                cells[0],
                "; ".join(f"{key} = {value}" for key, value in pattern.items()),
            )
            _add_cell_text(
                cells[1],
                "; ".join(str(value) for value in item.get("supporting_compounds", [])),
            )
    else:
        document.add_paragraph("[Экспериментально представленные комбинации отсутствуют.]")

    document.add_paragraph(
        "Ограничение: комбинации заместителей, отсутствующие в таблице выше, "
        "не считаются экспериментально подтверждёнными."
    )
    if claims.get("blocking_items"):
        document.add_heading("Пункты, требующие закрытия до подачи", level=2)
        _add_bullet_list(document, claims["blocking_items"])

    document.add_heading("Реестр ссылок на источники", level=1)
    _add_source_table(document, draft.get("source_references") or [])

    if draft.get("blocking_items"):
        document.add_heading("Общие замечания", level=1)
        _add_bullet_list(document, draft["blocking_items"])
    if draft.get("notices"):
        document.add_heading("Предупреждения", level=1)
        _add_bullet_list(document, draft["notices"])

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("Patent AI — рабочий черновик, не готовый к подаче документ.")

    output = BytesIO()
    document.save(output)
    return output.getvalue()



def build_patent_application_docx(application: dict[str, Any]) -> bytes:
    """Export the assembled universal patent-application content as editable DOCX."""
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Inches, Pt
    except ImportError as exc:
        raise RuntimeError(
            "Для экспорта DOCX установите зависимость python-docx."
        ) from exc

    if not isinstance(application, dict) or not isinstance(application.get("sections"), list):
        raise ValueError("Некорректная структура собранного документа.")

    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.75)
    section.bottom_margin = Inches(0.75)
    section.left_margin = Inches(0.9)
    section.right_margin = Inches(0.9)
    normal = document.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10.5)

    title = document.add_heading("Проект содержательной части патентной заявки", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle = document.add_paragraph(
        "Универсальный рабочий документ. Не является полным комплектом документов для подачи."
    )
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_paragraph(f"Проект: {application.get('project_name') or 'не указан'}")
    document.add_paragraph(
        f"Целевая юрисдикция: {application.get('target_jurisdiction') or 'не определена'}"
    )
    document.add_paragraph(f"Дата исходного черновика: {application.get('created_at') or 'не указана'}")
    document.add_paragraph(
        "Принцип включения данных: " + str(application.get("source_policy") or "не указан")
    )

    for section_data in application["sections"]:
        document.add_heading(
            f"{section_data['number']}. {section_data['title']}", level=1
        )
        key = section_data["key"]
        if key == "examples":
            items = section_data.get("items") or []
            if not items:
                document.add_paragraph("[Экспериментальные примеры отсутствуют.]")
            for example in items:
                document.add_heading(
                    f"Example {example['example_number']} — {example['compound_label']}",
                    level=2,
                )
                for paragraph in example.get("paragraphs") or []:
                    document.add_paragraph(str(paragraph))
                if example.get("source_ids"):
                    document.add_paragraph(
                        "Источники: " + "; ".join(example["source_ids"])
                    )
        elif key == "claims":
            content = section_data.get("content") or {}
            warning = document.add_paragraph(
                str(content.get("notice") or "Требуется юридическая проверка.")
            )
            if warning.runs:
                warning.runs[0].bold = True
            document.add_paragraph(
                str(content.get("template") or "[Шаблон Claims отсутствует.]")
            )
            variables = content.get("variables") or []
            if variables:
                document.add_heading("Переменные и поддерживающие примеры", level=2)
                table = document.add_table(rows=1, cols=4)
                table.style = "Table Grid"
                headers = ("Переменная", "Варианты", "Соединения", "Примеры")
                for cell, label in zip(table.rows[0].cells, headers):
                    _add_cell_text(cell, label)
                for variable in variables:
                    cells = table.add_row().cells
                    values = (
                        variable.get("variable"),
                        "; ".join(str(value) for value in variable.get("observed_options") or []),
                        "; ".join(str(value) for value in variable.get("supporting_compound_ids") or []),
                        "; ".join(variable.get("supporting_examples") or []),
                    )
                    for cell, value in zip(cells, values):
                        _add_cell_text(cell, value)
            combinations = content.get("experimentally_supported_combinations") or []
            if combinations:
                document.add_heading("Экспериментально представленные комбинации", level=2)
                table = document.add_table(rows=1, cols=3)
                table.style = "Table Grid"
                for cell, label in zip(
                    table.rows[0].cells,
                    ("Комбинация R-групп", "Поддерживающие соединения", "Примеры"),
                ):
                    _add_cell_text(cell, label)
                for item in combinations:
                    cells = table.add_row().cells
                    pattern = item.get("pattern") or {}
                    values = (
                        "; ".join(f"{name} = {value}" for name, value in pattern.items()),
                        "; ".join(str(value) for value in item.get("supporting_compounds") or []),
                        "; ".join(item.get("supporting_examples") or []),
                    )
                    for cell, value in zip(cells, values):
                        _add_cell_text(cell, value)
            if content.get("scaffold_smarts_for_review"):
                document.add_paragraph(
                    "SMARTS общего ядра для технической проверки: "
                    + str(content["scaffold_smarts_for_review"])
                )
        else:
            for paragraph in section_data.get("paragraphs") or []:
                if isinstance(paragraph, dict):
                    document.add_paragraph(str(paragraph.get("text") or ""))
                    if paragraph.get("reference_id"):
                        document.add_paragraph("Ссылка: " + str(paragraph["reference_id"]))
                else:
                    document.add_paragraph(str(paragraph))

    document.add_heading("Указатель соединений и примеров", level=1)
    compound_index = application.get("compound_index") or []
    if compound_index:
        table = document.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        for cell, label in zip(
            table.rows[0].cells,
            ("Номер соединения", "Исходный ID", "Внутренняя запись", "Пример"),
        ):
            _add_cell_text(cell, label)
        for item in compound_index:
            cells = table.add_row().cells
            values = (
                item.get("compound_label"),
                "; ".join(item.get("original_ids") or []) or "—",
                item.get("compound_record_id") or "—",
                f"Example {item.get('example_number')}",
            )
            for cell, value in zip(cells, values):
                _add_cell_text(cell, value)

    document.add_heading("Указатель источников", level=1)
    reference_index = application.get("reference_index") or []
    if reference_index:
        table = document.add_table(rows=1, cols=5)
        table.style = "Table Grid"
        for cell, label in zip(
            table.rows[0].cells,
            ("ID", "Тип", "Источник", "Ссылка / расположение", "Статус"),
        ):
            _add_cell_text(cell, label)
        for item in reference_index:
            location = []
            if item.get("page") is not None:
                location.append(f"стр. {item['page']}")
            if item.get("sheet"):
                location.append(f"лист {item['sheet']}")
            if item.get("row") is not None:
                location.append(f"строка {item['row']}")
            cells = table.add_row().cells
            values = (
                item.get("reference_id"),
                item.get("reference_type"),
                item.get("label"),
                item.get("url") or "; ".join(location) or "—",
                item.get("review_status"),
            )
            for cell, value in zip(cells, values):
                _add_cell_text(cell, value)
    else:
        document.add_paragraph("Источники не зарегистрированы.")

    document.add_heading("Перекрёстные ссылки", level=1)
    cross_references = application.get("cross_references") or []
    if cross_references:
        table = document.add_table(rows=1, cols=3)
        table.style = "Table Grid"
        for cell, label in zip(
            table.rows[0].cells, ("Тип связи", "Откуда", "Куда")
        ):
            _add_cell_text(cell, label)
        for item in cross_references:
            cells = table.add_row().cells
            target = item.get("to")
            if isinstance(target, list):
                target = "; ".join(target)
            values = (item.get("type"), item.get("from"), target)
            for cell, value in zip(cells, values):
                _add_cell_text(cell, value)

    validation = application.get("validation") or {}
    document.add_heading("Контроль сборки документа", level=1)
    for check in validation.get("checks") or []:
        document.add_paragraph(
            f"{check.get('status')}: {check.get('message')}",
            style="List Bullet",
        )
    for warning in validation.get("warnings") or []:
        document.add_paragraph("Предупреждение: " + str(warning), style="List Bullet")
    for blocker in validation.get("blockers") or []:
        document.add_paragraph("Требует закрытия: " + str(blocker), style="List Bullet")

    document.add_heading("Ограничения", level=1)
    for notice in application.get("notices") or []:
        document.add_paragraph(str(notice), style="List Bullet")

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("Patent AI — универсальная сборка рабочего черновика, не готовая к подаче заявка.")

    output = BytesIO()
    document.save(output)
    return output.getvalue()
