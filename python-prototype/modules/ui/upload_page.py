from __future__ import annotations

import hashlib
import io
import json

import pandas as pd
import streamlit as st

from modules.chemistry.sdf_reader import read_sdf
from modules.chemistry.registry import sdf_records_to_compound_records
from modules.chemistry.table_import import suggest_column, table_rows_to_compound_records
from modules.chemistry.markush_analysis import build_markush_proposal
from modules.documents.patent_drafting import build_patent_draft
from modules.documents.docx_export import (
    build_patent_docx,
    build_patent_application_docx,
)
from modules.documents.application_assembly import (
    assemble_patent_application,
    render_application_markdown,
)
from modules.documents.patent_context import (
    append_prior_art_reference,
    normalize_patent_context,
)
from modules.documents.pct_template import build_pct_package, render_pct_markdown
from modules.documents.pct_export import build_pct_working_docx
from modules.documents.pct_sequence_listing import validate_st26_xml_precheck
from modules.documents.claim_support import parse_claims, build_claim_support_matrix
from modules.chemistry.activity_analysis import (
    group_activity_records,
    list_activity_profiles,
    list_source_activity_labels,
)
from modules.integration.matching import resolve_compound_match
from modules.documents.tabular_reader import read_table
from modules.documents.text_reader import read_document_segments
from modules.llm.document_extraction import extract_document_research
from modules.llm.llm_client import (
    get_llm_request_info,
    is_llm_processing_allowed,
)
from modules.projects.store import (
    add_extraction_result,
    save_compound_records,
    add_project_file,
    get_project_file_path,
    list_compound_records,
    list_research_facts,
    persist_research_facts,
    review_research_fact,
    merge_compound_record,
    list_extraction_results,
    list_project_files,
    update_project_file_status,
)


SUPPORTED_TYPES = ["sdf", "csv", "xlsx", "pdf", "docx"]


def _render_document_llm_consent(selected_file_id, request_info):
    """Show the destination and require consent before external document processing."""
    if request_info["is_external"]:
        st.warning(
            "При извлечении полный текст этого документа будет отправлен "
            "настроенному внешнему LLM-сервису. Отправка начинается только "
            "после нажатия кнопки ниже."
        )
        st.caption(
            f"Провайдер: {request_info['provider']} · "
            f"модель: {request_info['model'] or 'не задана'} · "
            f"сервер: {request_info['endpoint_host']}."
        )
        fingerprint = request_info["consent_fingerprint"] or "unknown"
        external_consent = st.checkbox(
            "Разрешаю отправить текст этого файла указанному LLM-сервису",
            key=f"external_llm_consent_{selected_file_id}_{fingerprint}",
        )
    else:
        external_consent = False
        st.info(
            "Используется Mock-режим: документ не отправляется во внешний сервис; "
            "Mock не извлекает факты."
        )

    return is_llm_processing_allowed(request_info, external_consent)


def _process_file(project_id: str, uploaded_file) -> tuple[bool, str]:
    payload = uploaded_file.getvalue()
    file_record, created = add_project_file(
        project_id=project_id,
        original_name=uploaded_file.name,
        content=payload,
        mime_type=getattr(uploaded_file, "type", None),
    )
    if not created:
        return False, f"{uploaded_file.name}: такой файл уже есть в проекте"

    file_id = file_record["id"]
    extension = file_record["extension"]

    try:
        update_project_file_status(file_id, "processing")

        if extension == "sdf":
            records = read_sdf(io.BytesIO(payload))
            registry_records = sdf_records_to_compound_records(
                records,
                source_file_id=file_id,
                source_file_name=file_record["original_name"],
            )
            existing_records = list_compound_records(project_id)
            records_to_create = []
            identity_report = {
                "matched_and_merged": 0,
                "new_records": 0,
                "ambiguous": 0,
                "conflicts": 0,
                "items": [],
            }

            for incoming_record in registry_records:
                match = resolve_compound_match(incoming_record, existing_records)
                identity_report["items"].append({
                    "record_index": incoming_record["sources"][0]["record_index"],
                    "status": match["status"],
                    "match_types": match.get("match_types", []),
                    "reason": match["reason"],
                })

                if match["status"] == "matched":
                    merged = merge_compound_record(
                        project_id,
                        match["candidate_id"],
                        incoming_record,
                    )
                    existing_records = [
                        item for item in existing_records
                        if item.get("id") != match["candidate_id"]
                    ] + [merged]
                    identity_report["matched_and_merged"] += 1
                else:
                    if match["status"] in {"ambiguous", "conflict"}:
                        incoming_record["validation_status"] = "in_review"
                        if match["status"] == "ambiguous":
                            identity_report["ambiguous"] += 1
                        else:
                            identity_report["conflicts"] += 1
                    else:
                        identity_report["new_records"] += 1
                    records_to_create.append(incoming_record)

            created_records = save_compound_records(project_id, records_to_create)
            existing_records.extend(created_records)
            add_extraction_result(
                project_id,
                file_id,
                "compound_identity_resolution",
                identity_report,
            )
            add_extraction_result(
                project_id,
                file_id,
                "sdf_records",
                {"records": records, "record_count": len(records)},
            )
            record_count = len(records)

        elif extension in {"csv", "xlsx"}:
            dataframe = read_table(io.BytesIO(payload), extension)
            records = json.loads(
                dataframe.to_json(orient="records", date_format="iso")
            )
            add_extraction_result(
                project_id,
                file_id,
                "tabular_data",
                {
                    "columns": [str(column) for column in dataframe.columns],
                    "records": records,
                    "row_count": len(dataframe),
                },
            )
            record_count = len(dataframe)

        elif extension in {"pdf", "docx"}:
            segments = read_document_segments(io.BytesIO(payload), extension)
            text = "\\n".join(segment["text"] for segment in segments)
            add_extraction_result(
                project_id,
                file_id,
                "document_text",
                {
                    "text": text,
                    "character_count": len(text),
                    "segments": segments,
                    "segment_count": len(segments),
                    "text_extraction_status": "text_found" if text.strip() else "no_text_found",
                },
            )
            record_count = len(segments)

        else:
            raise ValueError(f"Неподдерживаемый формат: {extension}")

        update_project_file_status(
            file_id,
            "processed",
            record_count=record_count,
        )
        return True, f"{uploaded_file.name}: обработан"

    except Exception as exc:
        update_project_file_status(
            file_id,
            "failed",
            error_message=str(exc),
        )
        return False, f"{uploaded_file.name}: ошибка обработки — {exc}"



def _render_table_registry_import(project_id: str, selected_file: dict, result: dict) -> None:
    """Render explicit column mapping and import table facts into the compound registry."""
    notice_key = f"table_registry_import_notice_{selected_file['id']}"
    import_notice = st.session_state.pop(notice_key, None)
    if import_notice:
        st.success(import_notice)

    columns = result.get("columns", [])
    rows = result.get("records", [])
    if not columns or not rows:
        st.info("В таблице нет строк или заголовков для импорта в реестр.")
        return

    st.subheader("Сопоставление колонок с полями реестра")
    st.caption(
        "Выберите, какие столбцы содержат идентификатор соединения, структуру "
        "и биологические результаты. Предлагаемые варианты определяются по "
        "названиям столбцов, но перед импортом их можно изменить."
    )

    field_specs = [
        ("compound_id", "Исходный ID соединения", True),
        ("smiles", "SMILES структуры", False),
        ("assay", "Метод / assay", False),
        ("target", "Биологическая мишень", False),
        ("endpoint", "Показатель активности", False),
        ("value", "Значение активности", False),
        ("unit", "Единица измерения", False),
        ("conditions", "Условия эксперимента", False),
    ]
    mapping: dict[str, str | None] = {}
    unused = "— Не использовать —"

    left, right = st.columns(2)
    for index, (field_name, label, required) in enumerate(field_specs):
        container = left if index % 2 == 0 else right
        with container:
            suggestion = suggest_column(columns, field_name)
            options = [unused] + columns
            default_index = options.index(suggestion) if suggestion in options else 0
            selected = st.selectbox(
                label + (" *" if required else ""),
                options=options,
                index=default_index,
                key=f"tablemap_{project_id}_{selected_file['id']}_{field_name}",
            )
            mapping[field_name] = None if selected == unused else selected

    st.caption("* Требуется указать исходный ID или SMILES. Без ключа идентификации строка не попадёт в реестр.")

    if st.button(
        "Импортировать строки в реестр соединений",
        type="primary",
        key=f"import_table_registry_{selected_file['id']}",
    ):
        if not mapping["compound_id"] and not mapping["smiles"]:
            st.error("Выберите колонку с исходным ID или SMILES.")
            return

        try:
            incoming_records, skipped_rows = table_rows_to_compound_records(
                rows,
                mapping,
                source_file_id=selected_file["id"],
                source_file_name=selected_file["original_name"],
            )
            existing_records = list_compound_records(project_id)
            report = {
                "rows_read": len(rows),
                "records_created": 0,
                "records_matched_and_merged": 0,
                "ambiguous": 0,
                "conflicts": 0,
                "skipped": skipped_rows,
                "items": [],
            }

            for incoming_record in incoming_records:
                match = resolve_compound_match(incoming_record, existing_records)
                source_row = incoming_record["sources"][0]["row"]

                if match["status"] == "matched":
                    merged = merge_compound_record(
                        project_id, match["candidate_id"], incoming_record
                    )
                    existing_records = [
                        item for item in existing_records
                        if item.get("id") != match["candidate_id"]
                    ] + [merged]
                    report["records_matched_and_merged"] += 1
                else:
                    if match["status"] in {"ambiguous", "conflict"}:
                        incoming_record["validation_status"] = "in_review"
                        if match["status"] == "ambiguous":
                            report["ambiguous"] += 1
                        else:
                            report["conflicts"] += 1
                    saved = save_compound_records(project_id, [incoming_record])[0]
                    existing_records.append(saved)
                    report["records_created"] += 1

                report["items"].append({
                    "row": source_row,
                    "identity_status": match["status"],
                    "match_types": match.get("match_types", []),
                    "reason": match["reason"],
                })

            add_extraction_result(
                project_id,
                selected_file["id"],
                "tabular_registry_import",
                report,
            )
            st.session_state[notice_key] = (
                "Импорт завершён. "
                f"Новых записей: {report['records_created']}; "
                f"объединено с существующими: {report['records_matched_and_merged']}; "
                f"неоднозначных: {report['ambiguous']}; "
                f"конфликтов: {report['conflicts']}; "
                f"пропущено строк: {len(skipped_rows)}."
            )
            st.rerun()
        except Exception as exc:
            st.error(f"Ошибка импорта таблицы в реестр: {exc}")

    saved_reports = list_extraction_results(
        project_id,
        file_id=selected_file["id"],
        extraction_type="tabular_registry_import",
        limit=1,
    )
    if saved_reports:
        report = saved_reports[0]["result"]
        with st.expander("Последний отчёт импорта таблицы", expanded=False):
            st.json(report)


def _status_label(status: str) -> str:
    return {
        "uploaded": "Загружен",
        "processing": "Обрабатывается",
        "processed": "Обработан",
        "failed": "Ошибка",
    }.get(status, status)


def render_upload_page(project: dict) -> None:
    """Upload, persist, parse and preview source files for one project."""
    project_id = project["id"]
    st.title("Материалы проекта")
    st.caption(
        "Загрузите научные документы и таблицы. Файлы сохраняются локально "
        "и связываются с выбранным проектом."
    )

    uploaded_files = st.file_uploader(
        "Исходные материалы",
        type=SUPPORTED_TYPES,
        accept_multiple_files=True,
        key=f"project_upload_{project_id}",
        help="Поддерживаются SDF, CSV, XLSX, PDF и DOCX.",
    )

    if uploaded_files and st.button(
        "Сохранить и обработать материалы",
        type="primary",
        key=f"save_project_files_{project_id}",
    ):
        for uploaded_file in uploaded_files:
            success, message = _process_file(project_id, uploaded_file)
            if success:
                st.success(message)
            else:
                st.warning(message)

    files = list_project_files(project_id)
    st.divider()
    st.subheader("Файлы проекта")

    if not files:
        st.info("Загруженных материалов пока нет.")
        return

    file_rows = [
        {
            "Файл": item["original_name"],
            "Формат": item["extension"].upper() or "—",
            "Размер, КБ": round(item["size_bytes"] / 1024, 1),
            "Статус": _status_label(item["processing_status"]),
            "Добавлен": item["uploaded_at"],
        }
        for item in files
    ]
    st.dataframe(
        pd.DataFrame(file_rows),
        use_container_width=True,
        hide_index=True,
    )

    st.divider()
    st.subheader("Реестр соединений")
    st.caption(
        "Реестр объединяет записи из поддерживаемых структурных и табличных источников. "
        "Совпадения проверяются по точным идентификаторам и структурным ключам."
    )
    compound_records = list_compound_records(project_id)
    if compound_records:
        compound_rows = []
        for item in compound_records:
            record = item["record"]
            structure = record.get("structure", {})
            source_labels = [
                f'{source.get("file_name", "источник")} '
                f'(запись {source["record_index"]})'
                if source.get("record_index") is not None
                else source.get("file_name", "источник")
                for source in record.get("sources", [])
            ]
            compound_rows.append(
                {
                    "№": item["compound_number"],
                    "ID Patent AI": item["compound_id"],
                    "Исходные ID": ", ".join(record.get("original_ids", [])) or "—",
                    "Формула": structure.get("formula") or "—",
                    "Мол. масса": structure.get("molecular_weight"),
                    "Canonical SMILES": structure.get("canonical_smiles") or "—",
                    "Проверка": item["validation_status"],
                    "Источник": "; ".join(source_labels) or "—",
                }
            )
        st.dataframe(
            pd.DataFrame(compound_rows),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info(
            "Реестр пока пуст. Загрузите файл SDF или таблицу с ID/SMILES, чтобы создать записи соединений."
        )

    st.divider()
    st.subheader("Сравнение биологической активности")
    st.caption(
        "Сравниваются только измерения с одинаковыми assay, target, endpoint, "
        "единицей и записанными условиями. Автоматической конвертации единиц нет. "
        "Значения с операторами <, >, ≤, ≥ и приблизительные значения не классифицируются."
    )

    activity_profiles = list_activity_profiles(compound_records)
    if not activity_profiles:
        st.info(
            "Для сравнения пока недостаточно данных. Нужны биологические измерения "
            "с заполненными assay, target, endpoint и unit."
        )
    else:
        profile_by_key = {
            item["key"]: item for item in activity_profiles
        }

        def _profile_label(key):
            profile = profile_by_key[key]
            conditions = profile.get("conditions") or "условия не указаны"
            return (
                f"{profile['endpoint']} · {profile['target']} · "
                f"{profile['assay']} · {profile['unit']} · {conditions} "
                f"({profile['compound_count']} соедин., "
                f"{profile['measurement_count']} изм.)"
            )

        selected_profile_key = st.selectbox(
            "Профиль для сравнения",
            options=[item["key"] for item in activity_profiles],
            format_func=_profile_label,
            key=f"activity_profile_{project_id}",
        )
        source_labels = list_source_activity_labels(
            compound_records, selected_profile_key
        )
        if source_labels:
            st.info(
                "В источнике уже указаны текстовые метки. Они показаны отдельно; "
                "числовые пороги к ним не применяются."
            )
            st.dataframe(
                pd.DataFrame([
                    {
                        "Метка источника": source_label,
                        "Записей": len(items),
                        "№ Patent AI": ", ".join(
                            str(item.get("compound_number"))
                            for item in items
                            if item.get("compound_number") is not None
                        ),
                        "Исходные значения": ", ".join(
                            str(item.get("value_raw")) for item in items
                        ),
                    }
                    for source_label, items in source_labels.items()
                ]),
                use_container_width=True,
                hide_index=True,
            )
        direction = st.radio(
            "Как интерпретировать числовое значение?",
            options=["lower_is_better", "higher_is_better"],
            format_func=lambda value: (
                "Меньшее значение соответствует более высокой активности"
                if value == "lower_is_better"
                else "Большее значение соответствует более высокой активности"
            ),
            horizontal=True,
            key=f"activity_direction_{project_id}",
            help=(
                "Выбирайте направление согласно биологическому смыслу endpoint. "
                "Например, для IC50 обычно используют меньшее значение как более высокую активность."
            ),
        )

        strong_col, moderate_col = st.columns(2)
        with strong_col:
            strong_cutoff = st.number_input(
                "Граница высокой активности",
                value=0.0,
                step=1.0,
                format="%.8g",
                key=f"activity_strong_cutoff_{project_id}",
            )
        with moderate_col:
            moderate_cutoff = st.number_input(
                "Граница умеренной активности",
                value=0.0,
                step=1.0,
                format="%.8g",
                key=f"activity_moderate_cutoff_{project_id}",
            )

        valid_thresholds = (
            strong_cutoff < moderate_cutoff
            if direction == "lower_is_better"
            else strong_cutoff > moderate_cutoff
        )
        if not valid_thresholds:
            st.warning(
                "Укажите две различные границы в правильном порядке. "
                "Для «меньшее лучше» граница высокой активности должна быть меньше "
                "границы умеренной; для «большее лучше» — больше."
            )
        else:
            analysis = group_activity_records(
                compound_records,
                selected_profile=selected_profile_key,
                strong_cutoff=strong_cutoff,
                moderate_cutoff=moderate_cutoff,
                direction=direction,
            )
            group_titles = {
                "strong_activity": "Высокая активность",
                "moderate_activity": "Умеренная активность",
                "weak_activity": "Низкая активность",
            }
            group_cols = st.columns(3)
            for column, group_key in zip(
                group_cols,
                ("strong_activity", "moderate_activity", "weak_activity"),
            ):
                with column:
                    st.metric(
                        group_titles[group_key],
                        len(analysis["groups"][group_key]),
                    )

            for group_key in (
                "strong_activity",
                "moderate_activity",
                "weak_activity",
            ):
                members = analysis["groups"][group_key]
                with st.expander(
                    f"{group_titles[group_key]} — {len(members)} соединений",
                    expanded=bool(members),
                ):
                    if members:
                        rows = []
                        for item in members:
                            source_labels = [
                                (
                                    f"{source.get('file_name', 'источник')} "
                                    f"(стр. {source['page']})"
                                    if source.get("page") is not None
                                    else (
                                        f"{source.get('file_name', 'источник')} "
                                        f"(строка {source['row']})"
                                        if source.get("row") is not None
                                        else source.get("file_name", "источник")
                                    )
                                )
                                for source in item.get("sources", [])
                            ]
                            rows.append({
                                "№": item.get("compound_number"),
                                "ID Patent AI": item.get("compound_id"),
                                "Исходные ID": ", ".join(item.get("original_ids", [])) or "—",
                                "Значение": item.get("value_raw") or item.get("value"),
                                "Единица": item.get("unit"),
                                "Условия": item.get("conditions") or "не указаны",
                                "Источник": "; ".join(source_labels) or "—",
                            })
                        st.dataframe(
                            pd.DataFrame(rows),
                            use_container_width=True,
                            hide_index=True,
                        )
                    else:
                        st.caption("Соединений в этой категории нет.")

            st.caption(
                f"Измерений в других профилях, не включённых в это сравнение: "
                f"{analysis['other_profile_measurements']}."
            )
            if analysis["excluded"]:
                st.warning(
                    f"Исключено из классификации измерений: {len(analysis['excluded'])}. "
                    "Причины приведены ниже."
                )
                st.dataframe(
                    pd.DataFrame([
                        {
                            "ID Patent AI": item.get("compound_id"),
                            "Исходное значение": item.get("value_raw"),
                            "Причина исключения": item["reason"],
                        }
                        for item in analysis["excluded"]
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )
            st.caption(
                "Категории рассчитываются по введённым границам только для этого "
                "профиля. Исходные значения, записи и единицы измерения не изменяются."
            )

    st.divider()
    st.subheader("Черновик общей структуры и R-групп (Markush)")
    st.caption(
        "Выберите экспериментальные соединения. RDKit найдёт максимальное общее "
        "ядро и перечислит только наблюдавшиеся заместители. Это вычислительное "
        "предложение для экспертной проверки, а не готовая патентная формула."
    )

    if len(compound_records) < 2:
        st.info("Для расчёта Markush требуется не менее двух соединений в реестре.")
    else:
        compound_by_id = {item["id"]: item for item in compound_records}

        def _markush_compound_label(record_id):
            item = compound_by_id[record_id]
            return (
                f"CMP-{item['compound_number']:04d} · {item['compound_id']}"
            )

        selected_markush_ids = st.multiselect(
            "Набор соединений для поиска общего ядра",
            options=list(compound_by_id),
            format_func=_markush_compound_label,
            max_selections=30,
            key=f"markush_compounds_{project_id}",
            help=(
                "Выбирайте структурно близкие экспериментальные соединения. "
                "До 30 молекул за один расчёт."
            ),
        )
        if st.button(
            "Построить черновик Markush",
            type="primary",
            disabled=len(selected_markush_ids) < 2,
            key=f"build_markush_{project_id}",
        ):
            try:
                selected_records = [
                    compound_by_id[record_id]
                    for record_id in selected_markush_ids
                ]
                proposal = build_markush_proposal(selected_records)
                add_extraction_result(
                    project_id,
                    None,
                    "markush_proposal",
                    proposal,
                    status=proposal["status"],
                )
                st.success("Черновик общего ядра и наблюдавшихся R-групп сохранён.")
                st.rerun()
            except Exception as exc:
                st.error(f"Не удалось построить Markush-предложение: {exc}")

    saved_markush = list_extraction_results(
        project_id,
        extraction_type="markush_proposal",
        limit=1,
    )
    if saved_markush:
        proposal = saved_markush[0]["result"]
        with st.expander("Последний расчёт Markush", expanded=True):
            st.caption(
                f"Статус: {proposal.get('status', '—')}. "
                f"RDKit: {proposal.get('rdkit_version', '—')}. "
                f"Выбрано соединений: "
                f"{proposal.get('experimental_support', {}).get('selected_compound_count', 0)}."
            )
            st.markdown("**Общее ядро с точками замещения**")
            st.code(proposal.get("scaffold_smarts", ""), language="text")
            st.caption(
                "Метки [*:1], [*:2] и т. д. обозначают точки присоединения "
                "соответствующих R-групп в SMARTS-представлении."
            )

            r_group_rows = []
            for group in proposal.get("r_group_options", []):
                observed = group.get("observed_options", [])
                r_group_rows.append({
                    "R-группа": group["r_group"],
                    "Точка общего ядра": group["core_atom_index"],
                    "Тип связи": group["attachment_bond"],
                    "Наблюдавшиеся варианты": "; ".join(
                        f"{option['label']}: {option['smiles']} "
                        f"(поддержка: {len(option['supporting_compounds'])})"
                        for option in observed
                    ),
                })
            if r_group_rows:
                st.markdown("**Наблюдавшиеся заместители**")
                st.dataframe(
                    pd.DataFrame(r_group_rows),
                    use_container_width=True,
                    hide_index=True,
                )

            pattern_rows = []
            for pattern in proposal.get("observed_compound_patterns", []):
                supported = pattern.get("supporting_compounds", [])
                pattern_rows.append({
                    "Наблюдавшаяся комбинация": "; ".join(
                        f"{r_group} = {value}"
                        for r_group, value in pattern.get("pattern", {}).items()
                    ),
                    "Экспериментальные соединения": ", ".join(
                        item.get("compound_id") or item.get("record_id") or "без ID"
                        for item in supported
                    ),
                    "Число соединений": len(supported),
                })
            if pattern_rows:
                st.markdown("**Экспериментально представленные комбинации**")
                st.dataframe(
                    pd.DataFrame(pattern_rows),
                    use_container_width=True,
                    hide_index=True,
                )

            support = proposal.get("experimental_support", {})
            st.caption(
                f"Различных структур: {support.get('distinct_structure_count', 0)}. "
                f"Наблюдавшихся комбинаций: {support.get('observed_pattern_count', 0)}."
            )
            scope_variants = proposal.get("scope_variants", [])
            if scope_variants:
                st.markdown("**Сравнение вариантов ширины формулы и поддержки набором**")
                scope_rows = []
                for variant in scope_variants:
                    total = variant.get("combination_count", 0)
                    observed = variant.get("directly_observed_combination_count", 0)
                    fraction = variant.get("dataset_observation_fraction", 0.0)
                    scope_rows.append({
                        "Вариант": variant.get("title"),
                        "Комбинаций в объёме": total,
                        "Прямо наблюдались": observed,
                        "Без прямой поддержки": variant.get("unobserved_combination_count", 0),
                        "Покрытие текущим набором": f"{fraction:.1%}",
                    })
                st.dataframe(
                    pd.DataFrame(scope_rows),
                    use_container_width=True,
                    hide_index=True,
                )
                for variant in scope_variants:
                    unsupported_examples = variant.get("unobserved_pattern_examples") or []
                    if unsupported_examples:
                        st.warning(
                            f"Для варианта «{variant.get('title')}» эти комбинации "
                            "не представлены совместно в выбранном наборе. "
                            "Это не оценка юридической достаточности."
                        )
                        st.dataframe(
                            pd.DataFrame(unsupported_examples),
                            use_container_width=True,
                            hide_index=True,
                        )
                        if variant.get("unobserved_examples_truncated"):
                            st.caption(
                                "Показаны только первые 100 непредставленных комбинаций."
                            )
            if proposal.get("mapping_warnings"):
                st.warning(
                    "Есть неоднозначность симметрийного сопоставления ядра. "
                    "Проверьте положения R-групп по исходным структурам."
                )
                st.json(proposal["mapping_warnings"])
            if proposal.get("warnings"):
                st.info("\n".join(proposal["warnings"]))
            st.download_button(
                "Скачать Markush-предложение JSON",
                data=json.dumps(proposal, ensure_ascii=False, indent=2),
                file_name=f"markush_proposal_{project_id[:8]}.json",
                mime="application/json",
                key=f"download_markush_{project_id}",
            )

    st.divider()
    st.subheader("Контекст изобретения и уровень техники")
    st.caption(
        "Эти сведения задаёт команда. Patent AI не выводит техническую область, "
        "назначение или известные аналоги из структуры молекул без подтверждения."
    )

    context_results = list_extraction_results(
        project_id,
        extraction_type="patent_context",
        limit=1,
    )
    patent_context = (
        normalize_patent_context(context_results[0]["result"])
        if context_results else normalize_patent_context({})
    )

    with st.form(f"patent_context_form_{project_id}"):
        invention_title = st.text_input(
            "Рабочее название изобретения",
            value=patent_context.get("invention_title", ""),
        )
        technical_field = st.text_area(
            "Technical Field — техническая область",
            value=patent_context.get("technical_field", ""),
            help="Опишите техническую область своими словами. Не указывайте эффект или назначение, если они ещё не подтверждены.",
        )
        technical_problem = st.text_area(
            "Техническая проблема / недостаток известных решений",
            value=patent_context.get("technical_problem", ""),
        )
        proposed_solution = st.text_area(
            "Предлагаемое техническое решение",
            value=patent_context.get("proposed_solution", ""),
        )
        intended_use = st.text_area(
            "Назначение и предполагаемая область применения",
            value=patent_context.get("intended_use", ""),
        )
        target_jurisdiction = st.selectbox(
            "Целевая юрисдикция / маршрут",
            options=[
                "Пока не определена",
                "PCT / международная заявка",
                "EPO / European Patent",
                "USPTO / США",
                "Россия / национальная заявка",
                "Другая / требуется уточнить",
            ],
            index=(
                [
                    "Пока не определена",
                    "PCT / международная заявка",
                    "EPO / European Patent",
                    "USPTO / США",
                    "Россия / национальная заявка",
                    "Другая / требуется уточнить",
                ].index(patent_context["target_jurisdiction"])
                if patent_context.get("target_jurisdiction") in [
                    "Пока не определена",
                    "PCT / международная заявка",
                    "EPO / European Patent",
                    "USPTO / США",
                    "Россия / национальная заявка",
                    "Другая / требуется уточнить",
                ] else 0
            ),
        )
        save_context = st.form_submit_button(
            "Сохранить контекст изобретения",
            type="primary",
        )
    if save_context:
        updated_context = normalize_patent_context({
            **patent_context,
            "invention_title": invention_title,
            "technical_field": technical_field,
            "technical_problem": technical_problem,
            "proposed_solution": proposed_solution,
            "intended_use": intended_use,
            "target_jurisdiction": (
                "" if target_jurisdiction == "Пока не определена"
                else target_jurisdiction
            ),
        })
        add_extraction_result(
            project_id, None, "patent_context", updated_context,
            status="draft",
        )
        st.success("Контекст изобретения сохранён.")
        st.rerun()

    st.markdown("**Добавить публикацию уровня техники**")
    with st.form(f"prior_art_form_{project_id}"):
        publication_number = st.text_input("Номер публикации / заявки")
        publication_title = st.text_input("Название публикации")
        publication_date = st.text_input("Дата публикации", placeholder="YYYY-MM-DD")
        source_url = st.text_input("Ссылка на публикацию", placeholder="https://...")
        disclosure_summary = st.text_area(
            "Что именно раскрывает публикация",
            help="Краткое содержание по тексту самой публикации, не по одному заголовку.",
        )
        relevance = st.text_area(
            "Почему публикация релевантна рассматриваемому изобретению",
        )
        reference_verified = st.checkbox(
            "Я проверил(а) публикацию и точность приведённого содержания",
            value=False,
        )
        add_reference = st.form_submit_button("Добавить публикацию")
    if add_reference:
        updated_context = append_prior_art_reference(
            patent_context,
            {
                "publication_number": publication_number,
                "title": publication_title,
                "publication_date": publication_date,
                "source_url": source_url,
                "disclosure_summary": disclosure_summary,
                "relevance": relevance,
                "review_status": "verified" if reference_verified else "pending",
            },
        )
        last_reference = updated_context["prior_art_references"][-1]
        add_extraction_result(
            project_id, None, "patent_context", updated_context,
            status="draft",
        )
        if reference_verified and last_reference["review_status"] != "verified":
            st.warning(
                "Запись сохранена как pending: для verified нужны номер, название, "
                "дата, корректная HTTP(S)-ссылка, описание раскрытия и обоснование релевантности."
            )
        else:
            st.success("Публикация добавлена в реестр уровня техники.")
        st.rerun()

    if patent_context.get("prior_art_references"):
        with st.expander(
            f"Сохранённые публикации уровня техники ({len(patent_context['prior_art_references'])})",
            expanded=True,
        ):
            for index, reference in enumerate(patent_context["prior_art_references"], start=1):
                status_label = (
                    "проверена пользователем"
                    if reference.get("review_status") == "verified"
                    else "ожидает проверки"
                )
                st.markdown(
                    f"**{index}. {reference.get('publication_number') or 'без номера'} — "
                    f"{reference.get('title') or 'без названия'}**"
                )
                st.caption(
                    f"{reference.get('publication_date') or 'дата не указана'} · "
                    f"{status_label} · {reference.get('source_url') or 'ссылка отсутствует'}"
                )
                if reference.get("disclosure_summary"):
                    st.write(reference["disclosure_summary"])
                if reference.get("relevance"):
                    st.write("Релевантность: " + reference["relevance"])

    st.divider()
    st.subheader("PCT: данные Request и формирование элементов")
    st.caption(
        "Заполните сведения, необходимые для PCT-ориентированной сборки. "
        "Это вспомогательная форма, а не официальный PCT/RO/101."
    )
    pct_metadata_results = list_extraction_results(
        project_id,
        extraction_type="pct_metadata",
        limit=1,
    )
    pct_metadata = pct_metadata_results[0]["result"] if pct_metadata_results else {}
    default_applicants = pct_metadata.get("applicants") or [
        {"full_name": "", "address": "", "nationality": "", "residence": ""}
    ]
    default_inventors = pct_metadata.get("inventors") or [
        {"full_name": "", "address": ""}
    ]

    with st.expander("Профиль международной заявки PCT", expanded=False):
        with st.form(f"pct_metadata_form_{project_id}"):
            st.markdown("**Request: заявители**")
            applicant_frame = st.data_editor(
                pd.DataFrame(default_applicants, columns=[
                    "full_name", "address", "nationality", "residence"
                ]),
                num_rows="dynamic",
                use_container_width=True,
                hide_index=True,
                key=f"pct_applicants_{project_id}",
                column_config={
                    "full_name": "Полное имя / официальное наименование",
                    "address": "Полный почтовый адрес",
                    "nationality": "Гражданство / государство",
                    "residence": "Государство проживания",
                },
            )
            st.markdown("**Request: изобретатели**")
            inventor_frame = st.data_editor(
                pd.DataFrame(default_inventors, columns=["full_name", "address"]),
                num_rows="dynamic",
                use_container_width=True,
                hide_index=True,
                key=f"pct_inventors_{project_id}",
                column_config={
                    "full_name": "Полное имя изобретателя",
                    "address": "Адрес (если требуется)",
                },
            )

            pct_col1, pct_col2 = st.columns(2)
            with pct_col1:
                pct_agent_name = st.text_input(
                    "Представитель / агент — имя или организация",
                    value=pct_metadata.get("agent_name", ""),
                )
                pct_agent_address = st.text_input(
                    "Адрес представителя",
                    value=pct_metadata.get("agent_address", ""),
                )
                receiving_office = st.text_input(
                    "Receiving Office",
                    value=pct_metadata.get("receiving_office", ""),
                )
                filing_language = st.text_input(
                    "Язык подачи",
                    value=pct_metadata.get("filing_language", "English"),
                )
                isa = st.text_input(
                    "International Searching Authority (ISA)",
                    value=pct_metadata.get("international_searching_authority", ""),
                )
            with pct_col2:
                priority_claimed = st.checkbox(
                    "Заявляется приоритет более ранней заявки",
                    value=bool(pct_metadata.get("priority_claimed", False)),
                )
                priority_date = st.text_input(
                    "Дата более ранней заявки",
                    value=pct_metadata.get("priority_date", ""),
                    placeholder="YYYY-MM-DD",
                )
                priority_number = st.text_input(
                    "Номер более ранней заявки",
                    value=pct_metadata.get("priority_number", ""),
                )
                priority_country = st.text_input(
                    "Страна / ведомство более ранней заявки",
                    value=pct_metadata.get("priority_country", ""),
                )
                signer_name = st.text_input(
                    "Уполномоченный подписант",
                    value=pct_metadata.get("signer_name", ""),
                )
                signature_confirmed = st.checkbox(
                    "Проверено право подписи и наличие подписи в официальном Request",
                    value=bool(pct_metadata.get("signature_confirmed", False)),
                )

            st.markdown("**Description: дополнительные сведения**")
            best_mode = st.text_area(
                "Best Mode for Carrying Out the Invention",
                value=pct_metadata.get("best_mode", ""),
                help="Укажите наиболее предпочтительный способ осуществления, подтверждённый материалами заявителя.",
            )
            industrial_applicability = st.text_area(
                "Industrial Applicability",
                value=pct_metadata.get("industrial_applicability", ""),
            )
            brief_drawing_description = st.text_area(
                "Brief Description of Drawings",
                value=pct_metadata.get("brief_drawing_description", ""),
            )

            st.markdown("**Claims и Abstract — вводимый заявителем текст**")
            claims_text = st.text_area(
                "Фактический текст Claims",
                value=pct_metadata.get("claims_text", ""),
                height=180,
                help="Вводите пункты с последовательной нумерацией: 1. ..., 2. ... . Markush-шаблон не является готовой формулой.",
            )
            abstract_language = st.text_input(
                "Язык Abstract",
                value=pct_metadata.get("abstract_language", filing_language or "English"),
            )
            abstract_text = st.text_area(
                "Abstract — отдельный реферат",
                value=pct_metadata.get("abstract_text", ""),
                height=140,
                help="Кратко отразите техническую область, проблему, сущность решения и основное применение. Не указывайте оценочные достоинства или спекулятивное применение.",
            )

            st.markdown("**Drawings и sequence listing**")
            drawings_required = st.checkbox(
                "Чертежи необходимы для понимания изобретения",
                value=bool(pct_metadata.get("drawings_required", False)),
            )
            drawing_figures = st.text_input(
                "Фигуры (через запятую)",
                value=pct_metadata.get("drawing_figures", ""),
                placeholder="Fig. 1, Fig. 2",
            )
            abstract_figure = st.text_input(
                "Фигура, предлагаемая для публикации с Abstract",
                value=pct_metadata.get("abstract_figure", ""),
            )
            sequence_listing_required = st.checkbox(
                "В заявке раскрываются нуклеотидные/аминокислотные последовательности, для которых нужен ST.26",
                value=bool(pct_metadata.get("sequence_listing_required", False)),
                help="Обычно это последовательности из 10 или более определённых нуклеотидов либо 4 или более определённых аминокислот при соблюдении критериев ST.26.",
            )
            sequence_listing_file = st.text_input(
                "Имя отдельного XML-файла ST.26",
                value=pct_metadata.get("sequence_listing_file", ""),
                placeholder="sequence_listing.xml",
            )
            save_pct_metadata = st.form_submit_button(
                "Сохранить профиль PCT",
                type="primary",
            )

        if save_pct_metadata:
            saved_pct_metadata = {
                "applicants": applicant_frame.fillna("").to_dict(orient="records"),
                "inventors": inventor_frame.fillna("").to_dict(orient="records"),
                "agent_name": pct_agent_name,
                "agent_address": pct_agent_address,
                "receiving_office": receiving_office,
                "filing_language": filing_language,
                "international_searching_authority": isa,
                "priority_claimed": priority_claimed,
                "priority_date": priority_date,
                "priority_number": priority_number,
                "priority_country": priority_country,
                "signer_name": signer_name,
                "signature_confirmed": signature_confirmed,
                "best_mode": best_mode,
                "industrial_applicability": industrial_applicability,
                "brief_drawing_description": brief_drawing_description,
                "claims_text": claims_text,
                "abstract_language": abstract_language,
                "abstract_text": abstract_text,
                "drawings_required": drawings_required,
                "drawing_figures": drawing_figures,
                "abstract_figure": abstract_figure,
                "sequence_listing_required": sequence_listing_required,
                "sequence_listing_file": sequence_listing_file,
                "invention_title": patent_context.get("invention_title", ""),
            }
            add_extraction_result(
                project_id, None, "pct_metadata", saved_pct_metadata,
                status="draft",
            )
            st.success("Профиль PCT сохранён.")
            st.rerun()

    with st.expander("Файлы чертежей и ST.26 XML", expanded=False):
        st.caption(
            "PNG/JPG-файлы будут прикреплены к проекту и встроены в отдельные листы PCT DOCX. "
            "Проверьте качество линий, обозначения и поля вручную."
        )
        drawing_uploads = st.file_uploader(
            "Загрузить листы чертежей (PNG/JPG)",
            type=["png", "jpg", "jpeg"],
            accept_multiple_files=True,
            key=f"pct_drawings_{project_id}",
        )
        existing_drawing_result = list_extraction_results(
            project_id, extraction_type="pct_drawing_files", limit=1
        )
        drawing_refs = (
            list(existing_drawing_result[0]["result"].get("files") or [])
            if existing_drawing_result else []
        )
        known_drawing_ids = {item.get("file_id") for item in drawing_refs}
        new_drawing_refs = list(drawing_refs)
        for drawing_upload in drawing_uploads or []:
            try:
                file_record, _created = add_project_file(
                    project_id=project_id,
                    original_name=drawing_upload.name,
                    content=drawing_upload.getvalue(),
                    mime_type=getattr(drawing_upload, "type", None),
                )
                if file_record["id"] not in known_drawing_ids:
                    new_drawing_refs.append({
                        "file_id": file_record["id"],
                        "filename": file_record["original_name"],
                    })
                    known_drawing_ids.add(file_record["id"])
            except Exception as exc:
                st.error(f"Не удалось сохранить чертёж {drawing_upload.name}: {exc}")
        if new_drawing_refs != drawing_refs:
            add_extraction_result(
                project_id, None, "pct_drawing_files",
                {"files": new_drawing_refs}, status="success",
            )
            drawing_refs = new_drawing_refs
        if drawing_refs:
            st.write("Чертежи проекта:")
            for item in drawing_refs:
                st.write(f"{item.get('filename')} — {item.get('figure_label') or 'метка будет назначена по порядку фигур'}")

        st.divider()
        st.caption(
            "Загрузите отдельный XML sequence listing, если в заявке есть последовательности, "
            "подпадающие под ST.26. Предварительная проверка не заменяет WIPO Sequence Validator."
        )
        sequence_upload = st.file_uploader(
            "ST.26 Sequence Listing (.xml)",
            type=["xml"],
            accept_multiple_files=False,
            key=f"pct_sequence_xml_{project_id}",
        )
        existing_sequence_results = list_extraction_results(
            project_id, extraction_type="pct_sequence_listing", limit=1
        )
        sequence_result = existing_sequence_results[0]["result"] if existing_sequence_results else {}
        if sequence_upload is not None:
            try:
                sequence_record, _created = add_project_file(
                    project_id=project_id,
                    original_name=sequence_upload.name,
                    content=sequence_upload.getvalue(),
                    mime_type=getattr(sequence_upload, "type", None) or "application/xml",
                )
                if sequence_result.get("file_id") != sequence_record["id"]:
                    precheck = validate_st26_xml_precheck(
                        get_project_file_path(sequence_record["id"]).read_bytes(),
                        filename=sequence_record["original_name"],
                    )
                    sequence_result = {
                        "file_id": sequence_record["id"],
                        "filename": sequence_record["original_name"],
                        "validation": precheck,
                    }
                    add_extraction_result(
                        project_id, sequence_record["id"], "pct_sequence_listing",
                        sequence_result, status=precheck["status"],
                    )
            except Exception as exc:
                st.error(f"Не удалось проверить ST.26 XML: {exc}")
        if sequence_result:
            validation = sequence_result.get("validation") or {}
            st.write(f"Файл: {sequence_result.get('filename')}")
            if validation.get("status") == "precheck_passed":
                st.success(
                    f"Предварительная проверка пройдена. Найдено последовательностей: "
                    f"{validation.get('sequence_count', 0)}."
                )
            elif validation.get("status") == "failed":
                st.error("Предварительная проверка ST.26 XML выявила ошибки.")
                for item in validation.get("errors") or []:
                    st.write("- " + str(item))
            for item in validation.get("warnings") or []:
                st.warning(item)

    if not pct_metadata_results:
        st.info("Сначала заполните профиль PCT; после этого можно собирать PCT-ориентированный комплект.")

    st.divider()
    st.subheader("Черновик патентной заявки")
    st.caption(
        "Подтверждённые факты связываются с выбранными соединениями. Импортированные "
        "табличные наблюдения без подтверждения показываются отдельно с пометкой "
        "о необходимости проверки. Claims пока представлены как ограниченный шаблон."
    )

    markush_results = list_extraction_results(
        project_id,
        extraction_type="markush_proposal",
        limit=1,
    )
    if not markush_results:
        st.info("Сначала постройте и сохраните Markush-предложение.")
    else:
        latest_markush = markush_results[0]["result"]
        selected_for_draft = latest_markush.get("selected_compounds") or []
        st.caption(
            f"Основа черновика: {len(selected_for_draft)} соединений из последнего "
            "сохранённого Markush-расчёта."
        )
        if st.button(
            "Сформировать черновик патентной заявки",
            type="primary",
            key=f"build_patent_draft_{project_id}",
        ):
            try:
                all_research_facts = list_research_facts(
                    project_id,
                    limit=20000,
                )
                draft = build_patent_draft(
                    project_name=project.get("name", ""),
                    compound_records=compound_records,
                    research_facts=all_research_facts,
                    markush_proposal=latest_markush,
                    patent_context=patent_context,
                )
                add_extraction_result(
                    project_id,
                    None,
                    "patent_draft",
                    draft,
                    status=draft["status"],
                )
                st.success("Черновик сформирован и сохранён.")
                st.rerun()
            except Exception as exc:
                st.error(f"Не удалось сформировать черновик: {exc}")

    saved_patent_drafts = list_extraction_results(
        project_id,
        extraction_type="patent_draft",
        limit=1,
    )
    if saved_patent_drafts:
        patent_draft = saved_patent_drafts[0]["result"]
        coverage = patent_draft.get("data_coverage", {})
        st.markdown("**Покрытие исходными данными**")
        coverage_cols = st.columns(4)
        coverage_cols[0].metric("Соединений", coverage.get("selected_compounds", 0))
        coverage_cols[1].metric("Подтверждённых фактов", coverage.get("verified_research_facts", 0))
        coverage_cols[2].metric("Источников", coverage.get("unique_source_references", 0))
        coverage_cols[3].metric("Фактов синтеза", coverage.get("synthesis_facts", 0))

        for section_key in (
            "technical_field", "background", "summary", "detailed_description"
        ):
            section = patent_draft.get("sections", {}).get(section_key, {})
            with st.expander(section.get("title", section_key), expanded=True):
                for paragraph in section.get("paragraphs", []):
                    if isinstance(paragraph, dict):
                        st.write(paragraph.get("text", ""))
                    else:
                        st.write(paragraph)

        examples_section = patent_draft.get("sections", {}).get("examples", {})
        with st.expander("Examples", expanded=False):
            for example in examples_section.get("items", []):
                st.markdown(f"**{example.get('title', 'Пример')}**")
                for paragraph in example.get("paragraphs", []):
                    st.write(paragraph)
                for citation in example.get("source_citations", []):
                    st.caption(f"Источник: {citation}")

        claims_section = patent_draft.get("sections", {}).get("claims", {})
        with st.expander("Claims — шаблон для патентного специалиста", expanded=True):
            st.warning(claims_section.get("notice", "Требуется юридическая и химическая проверка."))
            st.write(claims_section.get("template", ""))
            st.markdown("**Экспериментально представленные сочетания**")
            st.json(claims_section.get("experimentally_supported_combinations", []))
            st.markdown("**Переменные и наблюдавшиеся варианты**")
            st.json(claims_section.get("variables", []))
            st.markdown("**Что требуется закрыть до юридической редакции**")
            for item in claims_section.get("blocking_items", []):
                st.write(f"- {item}")

        if patent_draft.get("blocking_items"):
            with st.expander("Замечания и незаполненные разделы", expanded=True):
                for item in patent_draft["blocking_items"]:
                    st.warning(item)
        for notice in patent_draft.get("notices", []):
            st.caption(notice)

        application = assemble_patent_application(patent_draft)
        validation = application.get("validation", {})

        # Manual evidence-traceability matrix: actual Claims -> Examples -> verified facts.
        pct_profile_results = list_extraction_results(
            project_id, extraction_type="pct_metadata", limit=1
        )
        pct_profile = pct_profile_results[0]["result"] if pct_profile_results else {}
        actual_claims_text = str(pct_profile.get("claims_text") or "").strip()
        claim_entries = parse_claims(actual_claims_text)
        claims_fingerprint = (
            hashlib.sha256(actual_claims_text.encode("utf-8")).hexdigest()[:12]
            if actual_claims_text else "no-claims"
        )
        saved_support_results = list_extraction_results(
            project_id, extraction_type="pct_claim_support_mapping", limit=1
        )
        saved_support = (
            saved_support_results[0]["result"]
            if saved_support_results else {}
        )
        saved_mappings = (
            saved_support.get("mappings") or []
            if saved_support.get("claims_text") == actual_claims_text else []
        )
        saved_by_claim = {
            int(item.get("claim_number")): item
            for item in saved_mappings
            if str(item.get("claim_number", "")).isdigit()
        }
        example_section = next(
            (item for item in application.get("sections", []) if item.get("key") == "examples"),
            {},
        )
        example_items = list(example_section.get("items") or [])
        example_numbers = [
            int(item["example_number"])
            for item in example_items
            if item.get("example_number") is not None
        ]
        example_labels = {
            int(item["example_number"]): (
                f"Example {item['example_number']} — "
                f"{item.get('compound_label') or item.get('compound_id') or 'соединение'}"
            )
            for item in example_items
            if item.get("example_number") is not None
        }
        fact_labels = {}
        for example in example_items:
            example_number = int(example.get("example_number") or 0)
            for fact_ref in example.get("verified_fact_refs") or []:
                fact_id = str(fact_ref.get("fact_id") or "").strip()
                if fact_id:
                    source_ids = ", ".join(fact_ref.get("source_ids") or [])
                    fact_labels[fact_id] = (
                        f"Example {example_number} · {fact_ref.get('category') or 'fact'} · "
                        f"{source_ids or 'источник не индексирован'} · {fact_id[:8]}"
                    )

        if claim_entries and not fact_labels:
            st.info(
                "В текущей сборке Examples не найдены ID подтверждённых фактов. "
                "Пересформируйте черновик патентной заявки после проверки и привязки фактов, "
                "чтобы обновить связи с реестром."
            )

        support_mappings = []
        claim_support_matrix = None
        st.divider()
        st.subheader("Матрица доказательной поддержки Claims")
        st.caption(
            "Свяжите каждый фактический пункт Claims с примерами и конкретными verified-фактами. "
            "Проверяется прослеживаемость ссылок, а не научная или юридическая достаточность доказательств."
        )
        if not claim_entries:
            st.warning(
                "Сначала внесите в профиль PCT реальный текст Claims с нумерацией "
                "«1. ...», «2. ...». Шаблон Markush не считается текстом Claims."
            )
        else:
            for index, claim in enumerate(claim_entries):
                number = claim["claim_number"]
                previous = saved_by_claim.get(number) or {}
                with st.expander(f"Claim {number}", expanded=True):
                    st.write(claim["text"])
                    selected_examples = st.multiselect(
                        "Экспериментальные примеры",
                        options=example_numbers,
                        default=[
                            int(item) for item in previous.get("example_numbers", [])
                            if str(item).isdigit() and int(item) in example_numbers
                        ],
                        format_func=lambda value: example_labels.get(value, f"Example {value}"),
                        key=f"claim_support_examples_{project_id}_{claims_fingerprint}_{index}_{number}",
                    )
                    selected_facts = st.multiselect(
                        "Подтверждённые экспериментальные факты",
                        options=list(fact_labels),
                        default=[
                            str(item) for item in previous.get("fact_ids", [])
                            if str(item) in fact_labels
                        ],
                        format_func=lambda value: fact_labels.get(value, value),
                        key=f"claim_support_facts_{project_id}_{claims_fingerprint}_{index}_{number}",
                    )
                    rationale = st.text_area(
                        "Комментарий эксперта: какие признаки Claims подтверждает выбранный материал",
                        value=str(previous.get("rationale") or ""),
                        key=f"claim_support_rationale_{project_id}_{claims_fingerprint}_{index}_{number}",
                        height=72,
                    )
                    support_mappings.append({
                        "claim_number": number,
                        "example_numbers": selected_examples,
                        "fact_ids": selected_facts,
                        "rationale": rationale,
                    })

            claim_support_matrix = build_claim_support_matrix(
                application, actual_claims_text, support_mappings
            )
            st.metric(
                "Claims с полной цепочкой ссылок",
                f"{claim_support_matrix['mapped_claims']} / {claim_support_matrix['total_claims']}",
            )
            for claim_result in claim_support_matrix.get("claims") or []:
                st.markdown(
                    f"**Claim {claim_result['claim_number']} — {claim_result['status']}**"
                )
                if claim_result.get("supporting_examples"):
                    st.write(
                        "Примеры: " + "; ".join(
                            f"Example {item['example_number']} ({item.get('compound_label') or 'соединение'})"
                            for item in claim_result["supporting_examples"]
                        )
                    )
                if claim_result.get("evidence"):
                    for evidence in claim_result["evidence"]:
                        source_text = ", ".join(evidence.get("source_ids") or []) or "источник не индексирован"
                        st.caption(
                            f"{evidence['fact_id']} · {evidence['category']} · "
                            f"{evidence.get('compound_label') or 'соединение'} · {source_text}"
                        )
                for gap in claim_result.get("gaps") or []:
                    st.warning(gap)
                for issue in claim_result.get("invalid_references") or []:
                    st.error(issue)
            for warning in claim_support_matrix.get("warnings") or []:
                st.warning(warning)

            if st.button(
                "Сохранить матрицу поддержки Claims",
                key=f"save_claim_support_{project_id}",
                type="primary",
            ):
                add_extraction_result(
                    project_id,
                    None,
                    "pct_claim_support_mapping",
                    {
                        "claims_text": actual_claims_text,
                        "mappings": support_mappings,
                    },
                    status="draft",
                )
                st.success("Матрица доказательной поддержки Claims сохранена.")
                st.rerun()

        st.markdown("**Структура собранного документа**")
        st.caption(
            "Разделы: " + " → ".join(
                f"{item['number']}. {item['title']}"
                for item in application.get("sections", [])
            )
        )
        validation_cols = st.columns(3)
        validation_cols[0].metric(
            "Примеров", len(application.get("compound_index", []))
        )
        validation_cols[1].metric(
            "Источников", len(application.get("reference_index", []))
        )
        validation_cols[2].metric(
            "Перекрёстных ссылок", len(application.get("cross_references", []))
        )
        with st.expander("Результат проверки сборки", expanded=True):
            for check in validation.get("checks", []):
                st.write(f"{check['status']}: {check['message']}")
            for warning in validation.get("warnings", []):
                st.warning(warning)
            for blocker in validation.get("blockers", []):
                st.warning(blocker)

        application_markdown = render_application_markdown(application)
        st.download_button(
            "Скачать единый документ Markdown",
            data=application_markdown,
            file_name=f"patent_application_{project_id[:8]}.md",
            mime="text/markdown",
            key=f"download_patent_application_md_{project_id}",
        )
        download_col1, download_col2 = st.columns(2)
        with download_col1:
            st.download_button(
                "Скачать единый документ JSON",
                data=json.dumps(application, ensure_ascii=False, indent=2),
                file_name=f"patent_application_{project_id[:8]}.json",
                mime="application/json",
                key=f"download_patent_application_json_{project_id}",
            )
        with download_col2:
            try:
                docx_bytes = build_patent_application_docx(application)
                st.download_button(
                    "Скачать единый редактируемый DOCX",
                    data=docx_bytes,
                    file_name=f"patent_application_{project_id[:8]}.docx",
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    key=f"download_patent_application_docx_{project_id}",
                )
            except Exception as exc:
                st.error(f"Ошибка подготовки DOCX: {exc}")

        st.divider()
        st.subheader("Сборка PCT-ориентированного комплекта")
        current_pct_results = list_extraction_results(
            project_id,
            extraction_type="pct_metadata",
            limit=1,
        )
        if not current_pct_results:
            st.info("Сохраните профиль PCT выше, чтобы продолжить.")
        else:
            current_pct_metadata = current_pct_results[0]["result"]
            if st.button(
                "Сформировать PCT working package",
                type="primary",
                key=f"build_pct_package_{project_id}",
            ):
                try:
                    current_drawing_results = list_extraction_results(
                        project_id, extraction_type="pct_drawing_files", limit=1
                    )
                    current_sequence_results = list_extraction_results(
                        project_id, extraction_type="pct_sequence_listing", limit=1
                    )
                    drawing_file_refs = (
                        current_drawing_results[0]["result"].get("files") or []
                        if current_drawing_results else []
                    )
                    sequence_file_result = (
                        current_sequence_results[0]["result"]
                        if current_sequence_results else {}
                    )
                    pct_package = build_pct_package(
                        application,
                        {
                            **current_pct_metadata,
                            "invention_title": patent_context.get("invention_title", ""),
                            "drawing_files": drawing_file_refs,
                            "sequence_listing_file": (
                                sequence_file_result.get("filename")
                                or current_pct_metadata.get("sequence_listing_file", "")
                            ),
                            "sequence_listing_validation": (
                                sequence_file_result.get("validation") or {}
                            ),
                            "claim_support_matrix": claim_support_matrix,
                        },
                    )
                    add_extraction_result(
                        project_id, None, "pct_package", pct_package,
                        status=pct_package["validation"]["status"],
                    )
                    st.success("PCT-ориентированный комплект собран.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Не удалось собрать PCT-комплект: {exc}")

        saved_pct_packages = list_extraction_results(
            project_id,
            extraction_type="pct_package",
            limit=1,
        )
        if saved_pct_packages:
            pct_package = saved_pct_packages[0]["result"]
            pct_validation = pct_package.get("validation", {})
            pct_cols = st.columns(3)
            pct_cols[0].metric(
                "Claims", pct_package.get("claims", {}).get("count", 0)
            )
            pct_cols[1].metric(
                "Слов в Abstract", pct_package.get("abstract", {}).get("word_count", 0)
            )
            pct_cols[2].metric(
                "Фигур", len(pct_package.get("drawings", {}).get("figures", []))
            )
            st.caption("Порядок: Request → Description → Claims → Abstract → Drawings")
            if pct_validation.get("blockers"):
                st.error(
                    f"Незакрытых обязательных вопросов: {len(pct_validation['blockers'])}. "
                    "Комплект нельзя считать готовым к подаче."
                )
                for item in pct_validation["blockers"]:
                    st.warning(item)
            for item in pct_validation.get("warnings", []):
                st.warning(item)
            with st.expander("Проверки PCT и формальные ограничения", expanded=False):
                st.json(pct_validation)
                st.json(pct_package.get("format_requirements", {}))
            pct_md = render_pct_markdown(pct_package)
            pct_col1, pct_col2, pct_col3 = st.columns(3)
            with pct_col1:
                st.download_button(
                    "Скачать PCT Markdown",
                    data=pct_md,
                    file_name=f"pct_working_package_{project_id[:8]}.md",
                    mime="text/markdown",
                    key=f"download_pct_md_{project_id}",
                )
            with pct_col2:
                st.download_button(
                    "Скачать PCT JSON",
                    data=json.dumps(pct_package, ensure_ascii=False, indent=2),
                    file_name=f"pct_working_package_{project_id[:8]}.json",
                    mime="application/json",
                    key=f"download_pct_json_{project_id}",
                )
            with pct_col3:
                try:
                    drawing_images = []
                    for drawing_file in pct_package.get("drawings", {}).get("files") or []:
                        try:
                            drawing_images.append({
                                "file_id": drawing_file["file_id"],
                                "name": drawing_file.get("filename"),
                                "figure_label": drawing_file.get("figure_label"),
                                "content": get_project_file_path(drawing_file["file_id"]).read_bytes(),
                            })
                        except Exception as drawing_error:
                            st.warning(
                                f"Чертёж {drawing_file.get('filename')} не удалось прочитать: "
                                f"{drawing_error}"
                            )
                    pct_docx = build_pct_working_docx(pct_package, drawing_images=drawing_images)
                    st.download_button(
                        "Скачать PCT DOCX",
                        data=pct_docx,
                        file_name=f"pct_working_package_{project_id[:8]}.docx",
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        key=f"download_pct_docx_{project_id}",
                    )
                except Exception as exc:
                    st.error(f"Ошибка подготовки PCT DOCX: {exc}")

    options = [item["id"] for item in files]
    file_by_id = {item["id"]: item for item in files}
    selected_file_id = st.selectbox(
        "Выберите файл для просмотра",
        options=options,
        format_func=lambda file_id: file_by_id[file_id]["original_name"],
        key=f"selected_project_file_{project_id}",
    )

    selected_file = file_by_id[selected_file_id]
    try:
        original_bytes = get_project_file_path(selected_file_id).read_bytes()
        st.download_button(
            "Скачать исходный файл",
            data=original_bytes,
            file_name=selected_file["original_name"],
            mime=selected_file["mime_type"] or "application/octet-stream",
            key=f"download_original_{selected_file_id}",
        )
    except (OSError, ValueError) as exc:
        st.warning(f"Не удалось прочитать исходный файл: {exc}")

    if selected_file["processing_status"] == "failed":
        st.error(selected_file["error_message"] or "Файл не удалось обработать.")
        return

    extension = selected_file["extension"]
    result_type = {
        "sdf": "sdf_records",
        "csv": "tabular_data",
        "xlsx": "tabular_data",
        "pdf": "document_text",
        "docx": "document_text",
    }.get(extension)

    results = list_extraction_results(
        project_id,
        file_id=selected_file_id,
        extraction_type=result_type,
        limit=1,
    )
    if not results:
        st.warning("Для этого файла пока нет сохранённого результата обработки.")
        return

    result = results[0]["result"]

    if extension == "sdf":
        records = result.get("records", [])
        st.metric("Прочитано записей молекул", len(records))
        if records:
            st.dataframe(pd.DataFrame(records), use_container_width=True, hide_index=True)
        st.download_button(
            "Скачать извлечённые данные SDF как JSON",
            data=json.dumps(records, ensure_ascii=False, indent=2),
            file_name=f"{selected_file['original_name']}.json",
            mime="application/json",
            key=f"download_sdf_json_{selected_file_id}",
        )

    elif extension in {"csv", "xlsx"}:
        records = result.get("records", [])
        st.metric("Строк в таблице", result.get("row_count", len(records)))
        _render_table_registry_import(project_id, selected_file, result)
        st.caption("Колонки: " + ", ".join(result.get("columns", [])))
        if records:
            st.dataframe(pd.DataFrame(records), use_container_width=True, hide_index=True)
        csv_bytes = pd.DataFrame(records).to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Скачать извлечённую таблицу как CSV",
            data=csv_bytes,
            file_name=f"{selected_file['original_name'].rsplit('.', 1)[0]}.csv",
            mime="text/csv",
            key=f"download_table_csv_{selected_file_id}",
        )

    elif extension in {"pdf", "docx"}:
        text = result.get("text", "")
        st.metric("Извлечено символов", len(text))
        st.text_area(
            "Извлечённый текст",
            value=text[:20000],
            height=260,
            disabled=True,
            key=f"document_preview_{selected_file_id}",
        )
        if len(text) > 20000:
            st.caption("В предпросмотре показаны первые 20 000 символов.")
        st.download_button(
            "Скачать извлечённый текст",
            data=text,
            file_name=f"{selected_file['original_name']}.txt",
            mime="text/plain",
            key=f"download_document_text_{selected_file_id}",
        )

        segments = result.get("segments") or []
        if not segments and text.strip():
            # Compatibility for documents uploaded before segment-aware parsing.
            segments = read_document_segments(
                io.BytesIO(original_bytes), extension
            )

        if not text.strip():
            st.warning(
                "Текст не извлечён. Возможно, PDF содержит только сканированные страницы. "
                "OCR пока не реализован."
            )

        llm_request_info = get_llm_request_info()
        processing_allowed = _render_document_llm_consent(
            selected_file_id, llm_request_info
        )
        if st.button(
            "Извлечь научные сведения",
            disabled=not segments or not processing_allowed,
            key=f"extract_document_research_{selected_file_id}",
            help="Синтез, химическая характеризация и биологическая активность с проверкой цитат.",
        ):
            with st.spinner("Извлекаю научные сведения и проверяю привязку к источнику..."):
                try:
                    research_result = extract_document_research(
                        segments,
                        source_file_id=selected_file_id,
                        source_file_name=selected_file["original_name"],
                    )
                    saved_extraction = add_extraction_result(
                        project_id,
                        selected_file_id,
                        "document_research",
                        research_result,
                    )
                    persist_research_facts(project_id, saved_extraction["id"])
                    st.success("Обработка документа завершена.")
                except Exception as exc:
                    st.error(f"Ошибка извлечения: {exc}")

        saved_research_results = list_extraction_results(
            project_id,
            file_id=selected_file_id,
            extraction_type="document_research",
            limit=1,
        )
        research_result = (
            saved_research_results[0]["result"]
            if saved_research_results
            else None
        )

        if research_result:
            if research_result.get("provider") == "mock":
                st.warning(
                    "Mock-режим не анализирует документ и не создаёт фактических "
                    "химических данных. Для извлечения настройте LLM-провайдера."
                )
            st.subheader("Извлечённые научные сведения")
            st.caption(
                f"Статус извлечения: {research_result.get('status', '—')}. "
                f"Отклонено неподтверждённых записей: "
                f"{research_result.get('rejected_claims', 0)}."
            )

            research_result_id = saved_research_results[0]["id"]
            research_facts = list_research_facts(
                project_id,
                extraction_result_id=research_result_id,
            )
            compound_records = list_compound_records(project_id)
            compound_by_id = {item["id"]: item for item in compound_records}
            category_titles = {
                "synthesis": "Сведения о синтезе",
                "characterization": "Химическая характеризация",
                "biological_activity": "Биологическая активность",
            }
            status_titles = {
                "pending": "Ожидает экспертной проверки",
                "verified": "Подтверждён",
                "rejected": "Отклонён",
            }
            match_titles = {
                "unmatched": "Не найдено точное совпадение",
                "matched": "Найдено точное совпадение по ID",
                "ambiguous": "Неоднозначное совпадение",
                "conflict": "Конфликт идентификаторов",
                "manual": "Соединение назначено вручную",
            }

            for category_key, category_title in category_titles.items():
                category_facts = [
                    item for item in research_facts
                    if item["category"] == category_key
                ]
                st.markdown(f"**{category_title}: {len(category_facts)}**")
                for fact_row in category_facts:
                    fact_number = int(fact_row["ordinal"]) + 1
                    with st.expander(
                        f"{category_title}: факт {fact_number}",
                        expanded=fact_row["review_status"] == "pending",
                    ):
                        st.json(fact_row["fact"])
                        st.caption(
                            f"Проверка: {status_titles.get(fact_row['review_status'], fact_row['review_status'])}. "
                            f"Сопоставление: {match_titles.get(fact_row['match_status'], fact_row['match_status'])}."
                        )
                        if fact_row.get("match_reason"):
                            st.caption(f"Основание: {fact_row['match_reason']}")

                        for source in fact_row["fact"].get("sources", []):
                            location = []
                            if source.get("page") is not None:
                                location.append(f"стр. {source['page']}")
                            if source.get("row") is not None:
                                location.append(f"строка {source['row']}")
                            if source.get("field_path"):
                                location.append(source["field_path"])
                            st.caption(
                                f"Источник: {source.get('file_name', '—')} "
                                f"({' · '.join(location) if location else 'позиция указана в тексте'})"
                            )
                            if source.get("excerpt"):
                                st.code(source["excerpt"])

                        current_compound_id = fact_row.get("matched_compound_record_id")
                        options = [None] + [item["id"] for item in compound_records]
                        current_index = (
                            options.index(current_compound_id)
                            if current_compound_id in options
                            else 0
                        )

                        def _compound_option_label(record_id):
                            if record_id is None:
                                return "Не привязано"
                            compound = compound_by_id[record_id]
                            return (
                                f"CMP-{compound['compound_number']:04d} · "
                                f"{compound['compound_id']}"
                            )

                        is_final = fact_row["review_status"] in {"verified", "rejected"}
                        selected_compound_id = st.selectbox(
                            "Связать факт с соединением реестра",
                            options=options,
                            index=current_index,
                            format_func=_compound_option_label,
                            disabled=is_final or not compound_records,
                            key=f"fact_compound_{fact_row['id']}",
                            help=(
                                "Автоматическая привязка выполняется только по точному ID. "
                                "При необходимости выберите соединение вручную."
                            ),
                        )

                        save_col, verify_col, reject_col = st.columns(3)
                        with save_col:
                            if st.button(
                                "Сохранить привязку",
                                key=f"save_fact_link_{fact_row['id']}",
                                disabled=is_final or selected_compound_id is None,
                            ):
                                review_research_fact(
                                    project_id,
                                    fact_row["id"],
                                    "pending",
                                    matched_compound_record_id=selected_compound_id,
                                )
                                st.rerun()
                        with verify_col:
                            if st.button(
                                "Подтвердить факт",
                                key=f"verify_fact_{fact_row['id']}",
                                disabled=is_final or selected_compound_id is None,
                            ):
                                try:
                                    review_research_fact(
                                        project_id,
                                        fact_row["id"],
                                        "verified",
                                        matched_compound_record_id=selected_compound_id,
                                    )
                                    st.rerun()
                                except ValueError as exc:
                                    st.error(str(exc))
                        with reject_col:
                            if st.button(
                                "Отклонить факт",
                                key=f"reject_fact_{fact_row['id']}",
                                disabled=is_final,
                            ):
                                review_research_fact(
                                    project_id,
                                    fact_row["id"],
                                    "rejected",
                                    matched_compound_record_id=selected_compound_id,
                                )
                                st.rerun()

            if not research_facts:
                st.info(
                    "В этом результате нет извлечённых фактов для экспертной проверки."
                )
            st.download_button(
                "Скачать результат извлечения JSON",
                data=json.dumps(research_result, ensure_ascii=False, indent=2),
                file_name=f"{selected_file['original_name']}_research.json",
                mime="application/json",
                key=f"download_research_{selected_file_id}",
            )
