from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


APPTEST_SCRIPT = r'''
import os
import sys
from pathlib import Path

repo = Path(sys.argv[1])
os.chdir(repo)

from streamlit.testing.v1 import AppTest
from modules.projects.store import list_compound_records, list_extraction_results, list_project_files

app_path = str(repo / "app.py")
at = AppTest.from_file(app_path).run()
assert not at.error, [item.value for item in at.error]

at.text_input[0].set_value("SYNTHETIC DEMO — TEST ONLY")
at.form_submit_button[0].click().run()
assert not at.error, [item.value for item in at.error]
at.radio[0].set_value("Материалы").run()

demo_dir = repo / "data" / "synthetic_demo"
uploads = [
    (
        "SYNTHETIC_DEMO_compounds.sdf",
        (demo_dir / "SYNTHETIC_DEMO_compounds.sdf").read_bytes(),
        "chemical/x-mdl-sdfile",
    ),
    (
        "SYNTHETIC_DEMO_activity.csv",
        (demo_dir / "SYNTHETIC_DEMO_activity.csv").read_bytes(),
        "text/csv",
    ),
]
at.get("file_uploader")[0].set_value(uploads).run()
next(item for item in at.button if item.label == "Сохранить и обработать материалы").click().run()
assert not at.error, [item.value for item in at.error]

project_id = at.selectbox[-1].value
project_files = {item["original_name"]: item for item in list_project_files(project_id)}
csv_file = project_files["SYNTHETIC_DEMO_activity.csv"]
file_selector = next(item for item in at.selectbox if item.label == "Выберите файл для просмотра")
file_selector.set_value(csv_file["id"]).run()
next(item for item in at.button if item.label == "Импортировать строки в реестр соединений").click().run()
assert not at.error, [item.value for item in at.error]

import_reports = list_extraction_results(
    project_id,
    file_id=csv_file["id"],
    extraction_type="tabular_registry_import",
    limit=1,
)
assert import_reports, (
    f"No table import report for project {project_id}; "
    f"success={[item.value for item in at.success]}, "
    f"warnings={[item.value for item in at.warning]}, "
    f"buttons={[item.label for item in at.button]}"
)
import_report = import_reports[0]["result"]
assert import_report["records_matched_and_merged"] == 3
assert import_report["ambiguous"] == 0
assert import_report["conflicts"] == 0
assert len(list_compound_records(project_id)) == 3

high_cutoff = next(item for item in at.number_input if item.label == "Граница высокой активности")
high_cutoff.set_value(20.0).run()
moderate_cutoff = next(item for item in at.number_input if item.label == "Граница умеренной активности")
moderate_cutoff.set_value(50.0).run()
metrics = {item.label: item.value for item in at.metric}
assert metrics["Высокая активность"] == "1"
assert metrics["Умеренная активность"] == "1"
assert metrics["Низкая активность"] == "0"
assert any("Исключено из классификации измерений: 1" in item.value for item in at.warning)

markush_picker = next(item for item in at.multiselect if item.label == "Набор соединений для поиска общего ядра")
markush_picker.set_value(markush_picker.options).run()
next(item for item in at.button if item.label == "Построить черновик Markush").click().run()
assert not at.error, [item.value for item in at.error]

proposal = list_extraction_results(
    project_id,
    extraction_type="markush_proposal",
    limit=1,
)[0]["result"]
assert proposal["status"] == "draft_requires_expert_review"
assert len(proposal["r_group_options"]) == 2
assert proposal["experimental_support"]["observed_pattern_count"] == 3
assert proposal["mapping_warnings"] == []
scope_options = {item["id"]: item for item in proposal["scope_variants"]}
assert scope_options["observed_combinations_only"]["combination_count"] == 3
assert scope_options["independent_observed_r_groups"]["combination_count"] == 9
assert scope_options["independent_observed_r_groups"]["unobserved_combination_count"] == 6

# A fresh app session must read the persisted project and render its Markush result.
reloaded = AppTest.from_file(app_path).run()
assert not reloaded.error, [item.value for item in reloaded.error]
reloaded.radio[0].set_value("Материалы").run()
assert not reloaded.error, [item.value for item in reloaded.error]
assert any("Последний расчёт Markush" in item.label for item in reloaded.expander)
print("UI demo passed: upload → exact CSV merge → Markush → reload")
'''


def test_synthetic_demo_full_ui_flow_is_repeatable(tmp_path):
    source_root = Path(__file__).resolve().parents[1]
    isolated_root = tmp_path / "patent-ai-ui"
    shutil.copytree(
        source_root,
        isolated_root,
        ignore=shutil.ignore_patterns(
            ".git",
            ".pytest_cache",
            "__pycache__",
            ".env",
            ".agents",
            ".claude",
            ".venv",
            "data",
            "tests",
        ),
    )
    subprocess.run(
        [
            sys.executable,
            "scripts/generate_synthetic_demo.py",
            "--output-dir",
            "data/synthetic_demo",
        ],
        cwd=isolated_root,
        check=True,
        capture_output=True,
        text=True,
    )

    result = subprocess.run(
        [sys.executable, "-c", APPTEST_SCRIPT, str(isolated_root)],
        cwd=isolated_root,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "UI demo passed" in result.stdout
