from __future__ import annotations

import pandas as pd
import streamlit as st

from modules.projects.store import get_project_stats, get_recent_project_files


STATUS_LABELS = {
    "draft": "Черновик",
    "active": "В работе",
    "completed": "Завершён",
    "archived": "В архиве",
    "uploaded": "Загружен",
    "processing": "Обрабатывается",
    "processed": "Обработан",
    "failed": "Ошибка",
}


def _stage_status(done: bool, has_error: bool = False) -> tuple[str, str]:
    if has_error:
        return "Есть ошибки", "error"
    if done:
        return "Выполнено", "success"
    return "Ожидает", "secondary"


def render_dashboard(project: dict) -> None:
    """Render a dashboard using only persisted project data."""
    stats = get_project_stats(project["id"])
    recent_files = get_recent_project_files(project["id"], limit=6)

    st.title("Обзор проекта")
    st.caption("Панель состояния научных материалов и подготовки патентной заявки")

    header_left, header_right = st.columns([4, 1])
    with header_left:
        st.subheader(project["name"])
        if project.get("description"):
            st.write(project["description"])
    with header_right:
        st.caption("Статус проекта")
        st.markdown(f"**{STATUS_LABELS.get(project['status'], project['status'])}**")

    metric_columns = st.columns(5)
    metric_columns[0].metric("Исходные файлы", stats["file_count"])
    metric_columns[1].metric("Записи молекул SDF", stats["sdf_records"])
    metric_columns[2].metric("Строки таблиц", stats["table_rows"])
    metric_columns[3].metric("В реестре соединений", stats["compound_records"])
    metric_columns[4].metric("Ошибки обработки", stats["failed_files"])

    st.divider()
    st.subheader("Этапы проекта")

    all_files_processed = (
        stats["file_count"] > 0
        and stats["processed_files"] == stats["file_count"]
    )
    has_files = stats["file_count"] > 0

    stages = [
        (
            "01",
            "Загрузка научных материалов",
            *_stage_status(has_files),
        ),
        (
            "02",
            "Первичный разбор файлов",
            *_stage_status(
                all_files_processed,
                has_error=stats["failed_files"] > 0,
            ),
        ),
        (
            "03",
            "Первичный реестр соединений",
            *_stage_status(stats["compound_records"] > 0),
        ),
        ("04", "Сопоставление соединений между источниками", "Доступно в разделе «Материалы»", "secondary"),
        ("05", "Формирование формулы Маркуша", "Доступно в разделе «Материалы»", "secondary"),
        ("06", "Подготовка патентной заявки", "Доступно в разделе «Материалы»", "secondary"),
    ]

    for number, title, status, tone in stages:
        left, right = st.columns([4, 1])
        with left:
            st.markdown(f"**{number}. {title}**")
        with right:
            if tone == "success":
                st.success(status)
            elif tone == "error":
                st.error(status)
            else:
                st.caption(status)

    st.divider()
    st.subheader("Последние материалы")
    if recent_files:
        rows = []
        for file_record in recent_files:
            rows.append(
                {
                    "Файл": file_record["original_name"],
                    "Формат": file_record["extension"].upper() or "—",
                    "Размер, КБ": round(file_record["size_bytes"] / 1024, 1),
                    "Статус": STATUS_LABELS.get(
                        file_record["processing_status"],
                        file_record["processing_status"],
                    ),
                    "Добавлен": file_record["uploaded_at"],
                }
            )
        st.dataframe(
            pd.DataFrame(rows),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("В проект пока не загружены материалы. Перейдите в раздел «Материалы».")

    st.caption(
        f"Успешно сохранённых результатов обработки: {stats['successful_extractions']}. "
        f"Записей в реестре соединений: {stats['compound_records']}; "
        f"ожидают экспертной проверки: {stats['compounds_pending_review']}. "
        "Реестр пока не выполняет автоматическое объединение совпадающих структур."
    )
