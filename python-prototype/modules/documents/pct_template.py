from __future__ import annotations

import re
from typing import Any


PCT_ORDER = ("request", "description", "claims", "abstract", "drawings")
PCT_DESCRIPTION_HEADINGS = (
    "Technical Field",
    "Background Art",
    "Disclosure of Invention",
    "Brief Description of Drawings",
    "Best Mode for Carrying Out the Invention",
    "Industrial Applicability",
)


def _words(value: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:[-'][^\W_]+)*", value or "", flags=re.UNICODE)


def _section(application: dict[str, Any], key: str) -> dict[str, Any]:
    for item in application.get("sections") or []:
        if item.get("key") == key:
            return item
    return {}


def _text_paragraphs(section: dict[str, Any]) -> list[str]:
    values = []
    for item in section.get("paragraphs") or []:
        if isinstance(item, dict):
            text = str(item.get("text") or "").strip()
            reference_id = item.get("reference_id")
            if reference_id:
                text += f" [{reference_id}]"
        else:
            text = str(item or "").strip()
        if text:
            values.append(text)
    return values


def _clean_rows(value: Any) -> list[dict[str, str]]:
    rows = []
    for item in value or []:
        if not isinstance(item, dict):
            continue
        row = {str(key): str(val or "").strip() for key, val in item.items()}
        if any(row.values()):
            rows.append(row)
    return rows


def _check(checks: list[dict[str, Any]], warnings: list[str], blockers: list[str],
           name: str, ok: bool, message: str, *, required: bool = True) -> None:
    checks.append({
        "check": name,
        "status": "passed" if ok else ("failed" if required else "warning"),
        "message": message,
    })
    if not ok:
        (blockers if required else warnings).append(message)


def build_pct_package(
    application: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a PCT-oriented working package and a transparent readiness checklist.

    The package is not the official PCT/RO/101 request and cannot be filed as-is.
    Claims and Abstract must be supplied/reviewed by the applicant and patent counsel.
    """
    if not isinstance(application, dict) or not isinstance(application.get("sections"), list):
        raise ValueError("Некорректная структура собранного документа для PCT.")

    data = metadata if isinstance(metadata, dict) else {}
    title = str(data.get("invention_title") or "").strip()
    receiving_office = str(data.get("receiving_office") or "").strip()
    filing_language = str(data.get("filing_language") or "").strip()
    isa = str(data.get("international_searching_authority") or "").strip()
    petition = (
        "The undersigned requests that the present international application "
        "be processed according to the Patent Cooperation Treaty."
    )

    applicants = _clean_rows(data.get("applicants"))
    inventors = _clean_rows(data.get("inventors"))
    agent_name = str(data.get("agent_name") or "").strip()
    agent_address = str(data.get("agent_address") or "").strip()
    signer_name = str(data.get("signer_name") or "").strip()
    signature_confirmed = bool(data.get("signature_confirmed"))
    priority_claimed = bool(data.get("priority_claimed"))
    priority = {
        "date": str(data.get("priority_date") or "").strip(),
        "number": str(data.get("priority_number") or "").strip(),
        "country": str(data.get("priority_country") or "").strip(),
    } if priority_claimed else None

    summary = _text_paragraphs(_section(application, "summary"))
    detailed = _text_paragraphs(_section(application, "detailed_description"))
    technical_field = _text_paragraphs(_section(application, "technical_field"))
    background = _text_paragraphs(_section(application, "background"))
    examples = list(_section(application, "examples").get("items") or [])
    claims_text = str(data.get("claims_text") or "").strip()
    claim_numbers = [
        int(number)
        for number in re.findall(r"(?m)^\s*(\d+)\s*[.)]\s+", claims_text)
    ]
    claim_support_matrix = data.get("claim_support_matrix") or {}
    abstract_text = str(data.get("abstract_text") or "").strip()
    abstract_language = str(data.get("abstract_language") or filing_language).strip()
    abstract_word_count = len(_words(abstract_text))
    drawings_required = bool(data.get("drawings_required"))
    drawing_figures = [
        item.strip()
        for item in str(data.get("drawing_figures") or "").split(",")
        if item.strip()
    ]
    abstract_figure = str(data.get("abstract_figure") or "").strip()
    brief_drawing_description = str(data.get("brief_drawing_description") or "").strip()
    best_mode = str(data.get("best_mode") or "").strip()
    industrial_applicability = str(data.get("industrial_applicability") or "").strip()
    sequence_listing_required = bool(data.get("sequence_listing_required"))
    sequence_listing_file = str(data.get("sequence_listing_file") or "").strip()

    sequence_listing_validation = data.get("sequence_listing_validation") or {}
    drawing_files = []
    for index, item in enumerate(data.get("drawing_files") or []):
        if not isinstance(item, dict) or not item.get("file_id"):
            continue
        drawing_files.append({
            "file_id": str(item["file_id"]),
            "filename": str(item.get("filename") or "drawing"),
            "figure_label": str(
                item.get("figure_label")
                or (drawing_figures[index] if index < len(drawing_figures) else f"Fig. {index + 1}")
            ),
        })
    if drawing_files and not drawing_figures:
        drawing_figures = [item["figure_label"] for item in drawing_files]

    description = [
        {
            "heading": "Technical Field",
            "paragraphs": technical_field or [
                "[Требуется указать техническую область; содержание не выведено автоматически.]"
            ],
        },
        {
            "heading": "Background Art",
            "paragraphs": background or [
                "[Укажите известный уровень техники и подтверждающие документы. "
                "Не представляйте непроверенные сведения как установленные факты.]"
            ],
        },
        {
            "heading": "Disclosure of Invention",
            "paragraphs": summary + detailed or [
                "[Раскройте техническую проблему, решение и технические признаки. "
                "Раздел требует содержательной и патентной проверки.]"
            ],
        },
        {
            "heading": "Brief Description of Drawings",
            "paragraphs": (
                [brief_drawing_description] if brief_drawing_description
                else (
                    [f"Рисунки: {', '.join(drawing_figures)}."]
                    if drawing_figures else
                    ["[Чертежи не указаны; проверьте, требуются ли они для понимания изобретения.]"]
                )
            ),
        },
        {
            "heading": "Best Mode for Carrying Out the Invention",
            "paragraphs": (
                ([best_mode] if best_mode else [])
                + [
                    paragraph
                    for example in examples
                    for paragraph in (
                        [f"Example {example.get('example_number')}: {example.get('compound_label') or example.get('compound_id') or 'соединение'}."]
                        + [str(value) for value in example.get("paragraphs") or []]
                    )
                ]
            ) or [
                "[Необходимо описать по меньшей мере один воспроизводимый способ осуществления изобретения. "
                "Подтверждённые экспериментальные данные можно включить ниже.]"
            ],
        },
        {
            "heading": "Industrial Applicability",
            "paragraphs": [industrial_applicability] if industrial_applicability else [
                "[Укажите промышленную применимость, способ получения/использования, "
                "если это не очевидно из описания или природы изобретения.]"
            ],
        },
    ]

    checks: list[dict[str, Any]] = []
    warnings: list[str] = []
    blockers: list[str] = []

    _check(
        checks, warnings, blockers, "invention_title", bool(title),
        "Не указано единое название изобретения для Request и Description."
    )
    title_word_count = len(_words(title))
    if title and not 2 <= title_word_count <= 7:
        warnings.append(
            f"Название содержит {title_word_count} слов; WIPO рекомендует короткое точное название, "
            "предпочтительно 2–7 слов на английском."
        )

    _check(
        checks, warnings, blockers, "applicant_records", bool(applicants),
        "В Request отсутствуют сведения хотя бы об одном заявителе."
    )
    applicant_required = ("full_name", "address", "nationality", "residence")
    for index, applicant in enumerate(applicants, start=1):
        missing = [field for field in applicant_required if not applicant.get(field)]
        _check(
            checks, warnings, blockers, f"applicant_{index}",
            not missing,
            f"Заявитель {index}: не заполнены поля {', '.join(missing)}.",
        )

    if agent_name or agent_address:
        _check(
            checks, warnings, blockers, "agent_details",
            bool(agent_name and agent_address),
            "Для назначенного представителя необходимо указать и имя/наименование, и адрес.",
        )
    else:
        checks.append({
            "check": "agent_details",
            "status": "not_applicable",
            "message": "Представитель не указан; подтвердите, требуется ли его назначение.",
        })

    if priority_claimed:
        missing_priority = [key for key, value in priority.items() if not value]
        _check(
            checks, warnings, blockers, "priority_claim",
            not missing_priority,
            "Для заявленного приоритета не заполнены: " + ", ".join(missing_priority) + ".",
        )

    _check(
        checks, warnings, blockers, "receiving_office", bool(receiving_office),
        "Не указано предполагаемое Receiving Office; проверьте право подачи и его требования."
    )
    _check(
        checks, warnings, blockers, "filing_language", bool(filing_language),
        "Не указан язык подачи; проверьте, принимает ли его выбранное Receiving Office "
        "и нужен ли перевод для международного поиска/публикации."
    )
    _check(
        checks, warnings, blockers, "signature", bool(signer_name and signature_confirmed),
        "Подпись не подтверждена: укажите уполномоченного подписанта и отметьте проверку подписи."
    )
    if not isa:
        warnings.append(
            "Компетентный International Searching Authority (ISA) не указан; "
            "проверьте доступные варианты для выбранного Receiving Office."
        )
    if not inventors:
        warnings.append(
            "Сведения об изобретателях не заполнены. Проверьте, требует ли национальное право "
            "хотя бы одной выбранной страны указания изобретателя в Request на дату подачи."
        )

    _check(
        checks, warnings, blockers, "technical_field", bool(technical_field),
        "В Description не заполнен Technical Field."
    )
    _check(
        checks, warnings, blockers, "claims_text", bool(claim_numbers),
        "Не введён текст реальных Claims. Текущий общий структурный шаблон не заменяет формулу изобретения."
    )
    if claim_numbers and claim_numbers != list(range(1, len(claim_numbers) + 1)):
        blockers.append(
            "Claims должны быть пронумерованы последовательно арабскими цифрами, начиная с 1."
        )
        checks.append({
            "check": "claim_numbering",
            "status": "failed",
            "message": "Нумерация Claims не последовательна.",
        })
    elif claim_numbers:
        checks.append({
            "check": "claim_numbering",
            "status": "passed",
            "message": f"Обнаружено Claims: {len(claim_numbers)}; нумерация последовательна.",
        })
    if claim_numbers and not claim_support_matrix:
        warnings.append(
            "Матрица доказательной прослеживаемости Claims не подготовлена; "
            "свяжите пункты с Examples и verified-фактами до экспертной проверки."
        )
    elif claim_support_matrix:
        mapped = int(claim_support_matrix.get("mapped_claims", 0))
        total = int(claim_support_matrix.get("total_claims", 0))
        if total != len(claim_numbers):
            warnings.append(
                "Матрица Claims построена для другого количества пунктов или другой редакции Claims; "
                "перестройте матрицу после изменения текста."
            )
        elif mapped < total or claim_support_matrix.get("invalid_reference_count"):
            warnings.append(
                f"Матрица Claims: явная цепочка до verified-фактов указана для {mapped} из {total} пунктов; "
                "есть неполные или ошибочные ссылки."
            )
        else:
            warnings.append(
                "Все Claims связаны с выбранными Examples и verified-фактами; "
                "это проверка прослеживаемости, а не вывод о достаточности поддержки по Rule 6."
            )
    if not detailed and not summary:
        warnings.append("Disclosure of Invention не содержит текста из Summary/Detailed Description.")
    if not best_mode:
        blockers.append(
            "Не указано, какой способ осуществления изобретения заявитель считает наилучшим; "
            "проверьте требование Rule 5.1(a)(v) и применимые национальные практики."
        )
    if not industrial_applicability:
        warnings.append(
            "Не заполнена Industrial Applicability. Укажите её явно, если она не очевидна "
            "из описания или природы изобретения."
        )
    if not background:
        warnings.append("Background Art не содержит проверенных публикаций уровня техники.")

    _check(
        checks, warnings, blockers, "abstract_text", bool(abstract_text),
        "Не введён отдельный текст Abstract."
    )
    if abstract_text:
        language_lower = abstract_language.lower()
        if language_lower.startswith("en"):
            lower, upper = 50, 150
        elif language_lower.startswith("ru"):
            lower, upper = 35, 110
        else:
            lower, upper = None, None
        if lower is not None and not lower <= abstract_word_count <= upper:
            warnings.append(
                f"Abstract содержит {abstract_word_count} слов; рекомендованный диапазон "
                f"для языка {abstract_language}: {lower}–{upper} слов. Это рекомендация WIPO, не автоматический вывод о недействительности."
            )
        merit_terms = re.compile(
            r"\b(best|superior|revolutionary|unprecedented|highly valuable|"
            r"commercially successful|лучший|революционн\w*|непревзойдённ\w*|"
            r"высокоценн\w*|коммерчески успешн\w*)\b",
            flags=re.IGNORECASE,
        )
        if merit_terms.search(abstract_text):
            warnings.append(
                "Проверьте Abstract: найдены оценочные формулировки; Rule 8.1(c) "
                "не допускает утверждений о предполагаемых достоинствах/ценности изобретения."
            )

    if drawings_required and not drawing_figures:
        blockers.append(
            "Отмечено, что чертежи необходимы, но перечень фигур пуст."
        )
    if drawing_figures and not brief_drawing_description:
        warnings.append(
            "Указаны фигуры, но отсутствует Brief Description of Drawings."
        )
    if abstract_figure and abstract_figure not in drawing_figures:
        blockers.append(
            "Фигура, выбранная для публикации вместе с Abstract, отсутствует в перечне Drawings."
        )
    if sequence_listing_required and not sequence_listing_file.lower().endswith(".xml"):
        blockers.append(
            "Для последовательностей, подпадающих под ST.26, требуется отдельный XML-файл sequence listing."
        )
    elif sequence_listing_required and sequence_listing_validation:
        precheck_status = sequence_listing_validation.get("status")
        if precheck_status == "failed":
            blockers.append(
                "Предварительная проверка ST.26 XML обнаружила ошибки: "
                + "; ".join(sequence_listing_validation.get("errors") or [])
            )
        elif precheck_status == "precheck_passed":
            warnings.append(
                "ST.26 XML прошёл только предварительную структурную проверку; "
                "полная проверка DTD и всех правил WIPO ST.26 не выполнялась."
            )


    warnings.append(
        "Автоматическая проверка не подтверждает, что Claims ясны, кратки и полностью поддержаны Description (Rule 6)."
    )
    warnings.append(
        "Единство изобретения по Rule 13 не оценивается автоматически; требуется отдельная патентная экспертиза."
    )
    warnings.append(
        "Проверьте, требуется ли включение химической структурной формулы в Abstract и какое изображение лучше характеризует изобретение."
    )

    request_checklist = [
        {
            "item": "Petition",
            "value": petition,
            "status": "prepared_for_review",
        },
        {
            "item": "Title",
            "value": title or "[не заполнено]",
            "status": "provided" if title else "missing",
        },
        {
            "item": "Applicants",
            "value": applicants,
            "status": "provided" if applicants else "missing",
        },
        {
            "item": "Inventors",
            "value": inventors,
            "status": "provided" if inventors else "check_national_law",
        },
        {
            "item": "Agent",
            "value": {"name": agent_name, "address": agent_address},
            "status": "provided" if agent_name and agent_address else "not_indicated",
        },
        {
            "item": "Priority claim",
            "value": priority,
            "status": "provided" if priority_claimed and all(priority.values()) else ("incomplete" if priority_claimed else "not_claimed"),
        },
        {
            "item": "Receiving Office / filing language / ISA",
            "value": {
                "receiving_office": receiving_office,
                "filing_language": filing_language,
                "international_searching_authority": isa,
            },
            "status": "review_required",
        },
        {
            "item": "Signature",
            "value": {"signer_name": signer_name, "signature_confirmed": signature_confirmed},
            "status": "provided" if signer_name and signature_confirmed else "missing",
        },
    ]

    return {
        "schema_version": "1.0",
        "document_type": "pct_oriented_working_package",
        "status": "review_required",
        "created_at": application.get("created_at"),
        "project_name": application.get("project_name"),
        "target_jurisdiction": "PCT",
        "wipo_rules_basis": "PCT Regulations as in force from 1 January 2026; Applicant's Guide International Phase valid from 23 April 2026.",
        "filing_order": list(PCT_ORDER),
        "request": {
            "form_reference": "PCT/RO/101 or Request generated by the applicable electronic filing system",
            "official_form_generated": False,
            "petition": petition,
            "title": title,
            "applicants": applicants,
            "inventors": inventors,
            "agent": {"name": agent_name, "address": agent_address},
            "priority_claim": priority,
            "receiving_office": receiving_office,
            "filing_language": filing_language,
            "international_searching_authority": isa,
            "signer_name": signer_name,
            "signature_confirmed": signature_confirmed,
            "checklist": request_checklist,
        },
        "description": {
            "title": title,
            "parts": description,
        },
        "claims": {
            "text": claims_text,
            "count": len(claim_numbers),
            "numbers": claim_numbers,
            "status": "applicant_text_requires_patent_counsel_review" if claim_numbers else "missing",
            "source_claim_template": (
                _section(application, "claims").get("content") or {}
            ).get("template"),
        },
        "claim_support_matrix": claim_support_matrix,
        "abstract": {
            "text": abstract_text,
            "language": abstract_language,
            "word_count": abstract_word_count,
            "recommended_word_range": (
                [50, 150] if abstract_language.lower().startswith("en")
                else ([35, 110] if abstract_language.lower().startswith("ru") else None)
            ),
            "suggested_drawing_figure": abstract_figure or None,
        },
        "drawings": {
            "required_for_understanding": drawings_required,
            "figures": drawing_figures,
            "brief_description": brief_drawing_description,
            "files": drawing_files,
            "files_embedded": False,
        },
        "sequence_listing": {
            "required_by_applicant_assessment": sequence_listing_required,
            "file_reference": sequence_listing_file or None,
            "standard": "WIPO ST.26 XML",
            "separate_electronic_file": True,
            "precheck": sequence_listing_validation,
        },
        "source_index": application.get("reference_index") or [],
        "cross_references": application.get("cross_references") or [],
        "format_requirements": {
            "paper_size": "A4",
            "minimum_margins_cm": {
                "top": 2.0,
                "left": 2.5,
                "right": 2.0,
                "bottom": 2.0,
            },
            "drawing_minimum_margins_cm": {
                "top": 2.5,
                "left": 2.5,
                "right": 1.5,
                "bottom": 1.0,
            },
            "drawing_usable_area_cm": {"width": 17.0, "height": 26.2},
            "recommended_text_line_spacing": "1.5",
            "line_numbering_every_fifth_line": "implemented in DOCX for Description and Claims; strongly recommended by WIPO",
            "sheet_numbering": (
                "three independent page-numbering series in DOCX: Request; Description + Claims + Abstract; Drawings"
            ),
            "automatically_fully_compliant": False,
        },
        "validation": {
            "status": "blocked" if blockers else "review_required",
            "checks": checks,
            "warnings": warnings,
            "blockers": blockers,
            "can_submit": False,
        },
        "notices": [
            "Это PCT-ориентированный рабочий комплект, а не официальный PCT/RO/101 и не документ, готовый к подаче.",
            "Request в электронной подаче формируется соответствующей системой; проверьте действующую форму и требования выбранного Receiving Office.",
            "Приложение не подтверждает право заявителя на подачу, правильность приоритета, подписи, выбор ISA, полноту раскрытия, единство изобретения или патентоспособность.",
            "Загруженные PNG/JPG чертежи вставляются в DOCX отдельными листами; визуальная проверка соответствия Rule 11.10–11.13 остаётся обязанностью заявителя.",
            "ST.26 sequence listing должен предоставляться отдельным XML-файлом; приложение выполняет только предварительную проверку структуры XML/DOCTYPE и не заменяет полную валидацию WIPO Sequence Validator.",
            "DOCX применяет три серии нумерации страниц, нумерацию каждой пятой строки Description/Claims, а также отдельные поля Drawings; это не гарантирует полное соответствие всем физическим требованиям PCT.",
        ],
    }


def render_pct_markdown(package: dict[str, Any]) -> str:
    if not isinstance(package, dict) or not isinstance(package.get("description"), dict):
        raise ValueError("Некорректная структура PCT-пакета.")

    lines = [
        "# PCT-oriented working package",
        "",
        f"Project: {package.get('project_name') or '—'}",
        f"Status: {package.get('status') or '—'}",
        "",
        "> Working document only. Not an official PCT/RO/101 request and not ready for filing.",
        "",
        "## 1. Request — completion sheet",
        "",
        f"Form: {package['request'].get('form_reference')}",
        "",
        package["request"].get("petition", ""),
        "",
    ]
    for item in package["request"].get("checklist") or []:
        lines.append(f"### {item['item']}")
        lines.append(f"Status: {item['status']}")
        lines.append(str(item.get("value") or "—"))
        lines.append("")
    lines.extend(["## 2. Description", "", f"Title of Invention: {package['description'].get('title') or '[missing]'}", ""])
    for part in package["description"].get("parts") or []:
        lines.extend([f"### {part['heading']}", ""])
        lines.extend(str(value) for value in part.get("paragraphs") or [])
        lines.append("")
    lines.extend(["## 3. Claims", ""])
    lines.append(package["claims"].get("text") or "[Applicant's Claims text required.]")
    support_matrix = package.get("claim_support_matrix") or {}
    lines.extend(["", "## Claims evidence traceability — internal review", ""])
    lines.append(
        f"Traceability: {support_matrix.get('mapped_claims', 0)} / "
        f"{support_matrix.get('total_claims', 0)} claims mapped."
    )
    lines.append(support_matrix.get("scope_notice") or "Матрица не предоставлена.")
    for claim_result in support_matrix.get("claims") or []:
        example_labels = [
            f"Example {item.get('example_number')} ({item.get('compound_label') or 'соединение'})"
            for item in claim_result.get("supporting_examples") or []
        ]
        evidence_ids = [
            item.get("fact_id") for item in claim_result.get("evidence") or []
        ]
        lines.append(
            f"- Claim {claim_result.get('claim_number')}: {claim_result.get('status')}; "
            f"examples: {', '.join(example_labels) or 'none'}; "
            f"verified facts: {', '.join(evidence_ids) or 'none'}."
        )
        lines.extend(
            f"  Gap: {item}" for item in claim_result.get("gaps") or []
        )
        lines.extend(
            f"  Invalid reference: {item}"
            for item in claim_result.get("invalid_references") or []
        )
    lines.extend(["", "## 4. Abstract", ""])
    lines.append(package["abstract"].get("text") or "[Separate Abstract text required.]")
    lines.append(
        f"Word count: {package['abstract'].get('word_count', 0)}; "
        f"language: {package['abstract'].get('language') or 'not specified'}."
    )
    lines.extend(["", "## 5. Drawings", ""])
    lines.append("Figures: " + (", ".join(package["drawings"].get("figures") or []) or "none listed"))
    for drawing_file in package["drawings"].get("files") or []:
        lines.append(f"Attached drawing: {drawing_file.get('figure_label')} — {drawing_file.get('filename')}")
    lines.append(package["drawings"].get("brief_description") or "[Brief description required if drawings are included.]")
    lines.extend(["", "## Sequence listing", ""])
    sequence = package.get("sequence_listing") or {}
    lines.append(
        f"Required according to applicant assessment: {sequence.get('required_by_applicant_assessment')}; "
        f"file: {sequence.get('file_reference') or 'not provided'}; standard: {sequence.get('standard')}."
    )
    if sequence.get("precheck"):
        lines.append(f"Precheck status: {sequence['precheck'].get('status')}")
        lines.extend("Precheck error: " + str(item) for item in sequence["precheck"].get("errors") or [])
        lines.extend("Precheck warning: " + str(item) for item in sequence["precheck"].get("warnings") or [])
    lines.extend(["", "## Validation", ""])
    for item in (package.get("validation") or {}).get("checks") or []:
        lines.append(f"- {item['status']}: {item['message']}")
    for warning in (package.get("validation") or {}).get("warnings") or []:
        lines.append(f"- Warning: {warning}")
    for blocker in (package.get("validation") or {}).get("blockers") or []:
        lines.append(f"- Blocker: {blocker}")
    lines.extend(["", "## Notices", ""])
    lines.extend(f"- {item}" for item in package.get("notices") or [])
    return "\n".join(lines)
