import streamlit as st

from modules.dashboard.view import render_dashboard
from modules.llm.llm_client import create_llm_client
from modules.projects.store import create_project, init_db, list_projects
from modules.ui.upload_page import render_upload_page


st.set_page_config(
    page_title="Patent AI",
    page_icon="⚗️",
    layout="wide",
)

init_db()

st.title("⚗️ Patent AI")
st.caption(
    "Рабочая среда для подготовки патентных заявок на биологически активные соединения"
)
st.info(
    "Результаты автоматической обработки являются предварительными. "
    "Химические и патентные выводы требуют проверки специалистом."
)

with st.sidebar:
    st.header("Рабочее пространство")

    try:
        _, provider = create_llm_client()
        if provider == "mock":
            st.warning("LLM: демонстрационный режим Mock")
        else:
            st.success(f"LLM-провайдер: {provider}")
    except Exception as exc:
        st.error(f"Ошибка конфигурации LLM: {exc}")

    st.caption(
        "Настройки LLM задаются через .env: LLM_PROVIDER, LLM_API_KEY, "
        "LLM_MODEL и LLM_BASE_URL."
    )

    st.divider()
    st.subheader("Новый проект")
    with st.form("create_project_form", clear_on_submit=True):
        project_name = st.text_input(
            "Название проекта",
            placeholder="Например, BA-2026-01",
        )
        project_description = st.text_area(
            "Описание",
            placeholder="Краткое описание исследуемого семейства соединений",
            height=80,
        )
        create_submitted = st.form_submit_button(
            "Создать проект",
            type="primary",
            use_container_width=True,
        )

    if create_submitted:
        try:
            new_project = create_project(project_name, project_description)
            st.session_state["selected_project_id"] = new_project["id"]
            st.session_state["project_notice"] = (
                f"Проект «{new_project['name']}» создан."
            )
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))

projects = list_projects()

if not projects:
    st.title("Создайте первый проект")
    st.write(
        "Каждый проект объединяет исходные файлы, извлечённые данные, "
        "химические соединения и будущую патентную заявку."
    )
    st.info("Используйте форму «Новый проект» в боковой панели.")
    st.stop()

project_ids = [project["id"] for project in projects]
project_by_id = {project["id"]: project for project in projects}

selected_id = st.session_state.get("selected_project_id")
if selected_id not in project_by_id:
    selected_id = project_ids[0]

with st.sidebar:
    st.divider()
    st.subheader("Текущий проект")
    selected_id = st.selectbox(
        "Выберите проект",
        options=project_ids,
        format_func=lambda project_id: project_by_id[project_id]["name"],
        key="selected_project_id",
        label_visibility="collapsed",
    )
    page = st.radio(
        "Раздел проекта",
        options=["Обзор проекта", "Материалы"],
        key="project_page",
    )

project = project_by_id[selected_id]

notice = st.session_state.pop("project_notice", None)
if notice:
    st.success(notice)

if page == "Обзор проекта":
    render_dashboard(project)
else:
    render_upload_page(project)

st.divider()
st.caption(
    "Patent AI · MVP · Системные результаты не являются юридическим заключением "
    "или заменой патентного специалиста."
)
