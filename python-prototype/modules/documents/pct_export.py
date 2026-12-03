from __future__ import annotations

from io import BytesIO
from typing import Any


def _add_text(document, value: Any, *, line_spacing: float = 1.5):
    paragraph = document.add_paragraph("" if value is None else str(value))
    paragraph.paragraph_format.line_spacing = line_spacing
    return paragraph


def _set_layout(section, *, drawings: bool = False) -> None:
    from docx.shared import Cm

    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    if drawings:
        section.top_margin = Cm(2.5)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(1.5)
        section.bottom_margin = Cm(1.0)
        section.footer_distance = Cm(0.5)
    else:
        section.top_margin = Cm(2.0)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2.0)
        section.bottom_margin = Cm(2.0)
        section.footer_distance = Cm(1.0)


def _insert_section_element(sect_pr, element, before_tags: tuple[str, ...]) -> None:
    from docx.oxml.ns import qn

    children = list(sect_pr)
    for tag in before_tags:
        target = sect_pr.find(qn(tag))
        if target is not None:
            sect_pr.insert(children.index(target), element)
            return
    sect_pr.append(element)


def _set_page_start(section, start: int | None) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    sect_pr = section._sectPr
    existing = sect_pr.find(qn("w:pgNumType"))
    if existing is not None:
        sect_pr.remove(existing)
    if start is not None:
        page_numbering = OxmlElement("w:pgNumType")
        page_numbering.set(qn("w:start"), str(start))
        _insert_section_element(
            sect_pr, page_numbering,
            ("w:cols", "w:formProt", "w:vAlign", "w:noEndnote", "w:titlePg",
             "w:textDirection", "w:bidi", "w:rtlGutter", "w:docGrid", "w:printerSettings"),
        )


def _set_line_numbering(section, enabled: bool) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    sect_pr = section._sectPr
    existing = sect_pr.find(qn("w:lnNumType"))
    if existing is not None:
        sect_pr.remove(existing)
    if enabled:
        line_numbering = OxmlElement("w:lnNumType")
        line_numbering.set(qn("w:countBy"), "5")
        line_numbering.set(qn("w:restart"), "newPage")
        line_numbering.set(qn("w:distance"), "360")
        _insert_section_element(
            sect_pr, line_numbering,
            ("w:pgNumType", "w:cols", "w:formProt", "w:vAlign", "w:noEndnote",
             "w:titlePg", "w:textDirection", "w:bidi", "w:rtlGutter",
             "w:docGrid", "w:printerSettings"),
        )


def _set_page_footer(section, *, numbered: bool = True) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    section.footer.is_linked_to_previous = False
    paragraph = section.footer.paragraphs[0]
    for child in list(paragraph._p):
        if child.tag != qn("w:pPr"):
            paragraph._p.remove(child)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if not numbered:
        return

    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = " PAGE "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    displayed = OxmlElement("w:t")
    displayed.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instruction)
    run._r.append(separate)
    run._r.append(displayed)
    run._r.append(end)


def _add_drawing(document, image: dict[str, Any], figure_label: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm

    content = image.get("content")
    if not isinstance(content, (bytes, bytearray)) or not content:
        raise ValueError(f"Файл чертежа {image.get('name') or ''} пуст или недоступен.")

    try:
        from PIL import Image
        with Image.open(BytesIO(content)) as source:
            pixel_width, pixel_height = source.size
    except Exception as exc:
        raise ValueError(
            f"Не удалось прочитать изображение чертежа {image.get('name') or ''}: {exc}"
        ) from exc

    if pixel_width <= 0 or pixel_height <= 0:
        raise ValueError("У изображения чертежа некорректные размеры.")

    # Keep the image inside the 17.0 × 26.2 cm usable drawing area.
    scale = min(16.7 / pixel_width, 25.7 / pixel_height)
    width = Cm(pixel_width * scale)
    height = Cm(pixel_height * scale)
    label = document.add_paragraph()
    label.alignment = WD_ALIGN_PARAGRAPH.CENTER
    label.paragraph_format.line_spacing = 1.0
    label.add_run(figure_label)
    picture_paragraph = document.add_paragraph()
    picture_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    picture_paragraph.paragraph_format.line_spacing = 1.0
    picture_paragraph.add_run().add_picture(
        BytesIO(content), width=width, height=height
    )


def build_pct_working_docx(
    package: dict[str, Any],
    drawing_images: list[dict[str, Any]] | None = None,
) -> bytes:
    """Export a PCT-oriented working document with separate page series and drawing sheets.

    drawing_images items contain file_id, name, content (bytes), and optional figure_label.
    The export remains a working document and is not certified as PCT-compliant.
    """
    try:
        from docx import Document
        from docx.enum.section import WD_SECTION
        from docx.shared import Cm, Pt
    except ImportError as exc:
        raise RuntimeError(
            "Для экспорта DOCX установите зависимость python-docx."
        ) from exc

    if not isinstance(package, dict) or not isinstance(package.get("description"), dict):
        raise ValueError("Некорректная структура PCT-пакета.")

    document = Document()
    request_section = document.sections[0]
    _set_layout(request_section)
    _set_page_start(request_section, 1)
    _set_line_numbering(request_section, False)
    _set_page_footer(request_section)

    normal = document.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(12)

    def add_body(text: Any):
        return _add_text(document, text, line_spacing=1.5)

    # Sheet-numbering series 1: Request.
    document.add_heading("1. Request — completion sheet", level=1)
    add_body(f"Internal project reference: {package.get('project_name') or '—'}")
    add_body(
        "This is a completion sheet for review, not the official PCT/RO/101 Request."
    )
    request = package.get("request") or {}
    add_body(f"Reference: {request.get('form_reference')}")
    add_body(request.get("petition"))
    add_body(f"Title of Invention: {request.get('title') or '[missing]'}")
    add_body("Applicants:")
    for index, applicant in enumerate(request.get("applicants") or [], start=1):
        add_body(
            f"{index}. {applicant.get('full_name')} — {applicant.get('address')}; "
            f"nationality: {applicant.get('nationality')}; residence: {applicant.get('residence')}"
        )
    if not request.get("applicants"):
        add_body("[Applicant information required.]")
    add_body("Inventors:")
    for inventor in request.get("inventors") or []:
        add_body(f"{inventor.get('full_name')} — {inventor.get('address')}")
    if not request.get("inventors"):
        add_body("[Check national-law requirements for inventor indications.]")
    agent = request.get("agent") or {}
    add_body(
        f"Agent: {agent.get('name') or 'not specified'}; "
        f"{agent.get('address') or 'address not specified'}"
    )
    add_body(f"Priority claim: {request.get('priority_claim') or 'not claimed'}")
    add_body(f"Receiving Office: {request.get('receiving_office') or 'not specified'}")
    add_body(f"Filing language: {request.get('filing_language') or 'not specified'}")
    add_body(f"ISA: {request.get('international_searching_authority') or 'not specified'}")
    add_body(f"Signatory: {request.get('signer_name') or 'not specified'}")
    add_body("Request completion checklist:")
    for item in request.get("checklist") or []:
        add_body(f"• {item.get('item')}: {item.get('status')}")

    # Series 2 begins at Description. Description and Claims share line numbering.
    description_section = document.add_section(WD_SECTION.NEW_PAGE)
    _set_layout(description_section)
    _set_page_start(description_section, 1)
    _set_line_numbering(description_section, True)
    _set_page_footer(description_section)

    document.add_heading("2. Description", level=1)
    add_body("Title of Invention")
    add_body(package["description"].get("title") or "[Title required.]")
    for part in package["description"].get("parts") or []:
        document.add_heading(part.get("heading") or "Description", level=2)
        for paragraph in part.get("paragraphs") or []:
            add_body(paragraph)

    document.add_page_break()
    document.add_heading("3. Claims", level=1)
    claims = package.get("claims") or {}
    if claims.get("text"):
        for paragraph in str(claims["text"]).splitlines():
            if paragraph.strip():
                add_body(paragraph)
    else:
        add_body(
            "[Applicant's actual Claims text required. "
            "The Markush review template is not a set of claims.]"
        )
    add_body(f"Claims detected: {claims.get('count', 0)}")

    # Abstract remains in numbering series 2, but without Rule 11.8 line numbering.
    abstract_section = document.add_section(WD_SECTION.NEW_PAGE)
    _set_layout(abstract_section)
    _set_page_start(abstract_section, None)
    _set_line_numbering(abstract_section, False)
    _set_page_footer(abstract_section)
    document.add_heading("4. Abstract", level=1)
    abstract = package.get("abstract") or {}
    add_body(abstract.get("text") or "[Separate Abstract text required.]")
    add_body(
        f"Language: {abstract.get('language') or 'not specified'}; "
        f"word count: {abstract.get('word_count', 0)}; "
        f"suggested figure: {abstract.get('suggested_drawing_figure') or 'none'}."
    )

    # Series 3 starts at Drawings; every supplied drawing is placed on its own sheet.
    drawings_section = document.add_section(WD_SECTION.NEW_PAGE)
    _set_layout(drawings_section, drawings=True)
    _set_page_start(drawings_section, 1)
    _set_line_numbering(drawings_section, False)
    _set_page_footer(drawings_section)
    drawings = package.get("drawings") or {}
    files = drawings.get("files") or []
    supplied_images = drawing_images or []
    for index, drawing_file in enumerate(files):
        file_id = str(drawing_file.get("file_id") or "")
        candidate = next(
            (
                item for item in supplied_images
                if file_id and str(item.get("file_id") or "") == file_id
            ),
            None,
        )
        if candidate is None:
            filename = drawing_file.get("filename") or "unavailable image"
            figure_label = drawing_file.get("figure_label") or f"Fig. {index + 1}"
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.line_spacing = 1.0
            paragraph.alignment = 1
            paragraph.add_run(
                f"{figure_label}: [Drawing file not embedded: {filename}]"
            )
        else:
            figure_label = (
                candidate.get("figure_label")
                or drawing_file.get("figure_label")
                or f"Fig. {index + 1}"
            )
            _add_drawing(document, candidate, figure_label)
        if index < len(files) - 1:
            document.add_page_break()

    if not files:
        document.add_heading("5. Drawings", level=1)
        if drawings.get("figures"):
            for figure in drawings["figures"]:
                add_body(f"{figure}: [Drawing sheet not uploaded.]")
        else:
            add_body("[No drawing figures listed. Confirm whether drawings are needed.]")
    if drawings.get("brief_description"):
        add_body("Internal drawing reference: " + str(drawings["brief_description"]))

    # Internal notes are excluded from the three application page-number series.
    internal_section = document.add_section(WD_SECTION.NEW_PAGE)
    _set_layout(internal_section)
    _set_page_start(internal_section, None)
    _set_line_numbering(internal_section, False)
    _set_page_footer(internal_section, numbered=False)
    sequence = package.get("sequence_listing") or {}
    document.add_heading(
        "INTERNAL NOTE — separate electronic sequence listing (not an application sheet)",
        level=1,
    )
    add_body(
        f"Required according to applicant assessment: "
        f"{sequence.get('required_by_applicant_assessment')}"
    )
    add_body(f"Standard: {sequence.get('standard')}")
    add_body(f"Separate XML file: {sequence.get('file_reference') or '[not provided]'}")
    precheck = sequence.get("precheck") or {}
    if precheck:
        add_body(f"ST.26 XML precheck status: {precheck.get('status')}")
        for message in precheck.get("errors") or []:
            add_body("Precheck error: " + str(message))
        for message in precheck.get("warnings") or []:
            add_body("Precheck warning: " + str(message))

    support_matrix = package.get("claim_support_matrix") or {}
    document.add_page_break()
    document.add_heading(
        "INTERNAL CLAIMS EVIDENCE TRACEABILITY MATRIX — EXCLUDE FROM APPLICATION TEXT",
        level=1,
    )
    add_body(
        f"Claims with explicit example/fact links: "
        f"{support_matrix.get('mapped_claims', 0)} / {support_matrix.get('total_claims', 0)}"
    )
    add_body(
        support_matrix.get("scope_notice")
        or "Матрица доказательной прослеживаемости не предоставлена."
    )
    for claim_result in support_matrix.get("claims") or []:
        add_body(
            f"Claim {claim_result.get('claim_number')}: {claim_result.get('status')}"
        )
        for example in claim_result.get("supporting_examples") or []:
            add_body(
                f"Example {example.get('example_number')} — "
                f"{example.get('compound_label') or 'соединение'}"
            )
        for evidence in claim_result.get("evidence") or []:
            add_body(
                f"Verified fact {evidence.get('fact_id')} — {evidence.get('category')}; "
                f"sources: {', '.join(evidence.get('source_ids') or []) or 'not indexed'}"
            )
        for message in claim_result.get("gaps") or []:
            add_body("Gap: " + str(message))
        for message in claim_result.get("invalid_references") or []:
            add_body("Invalid reference: " + str(message))

    document.add_page_break()
    document.add_heading(
        "INTERNAL PRE-FILING VALIDATION REPORT — EXCLUDE FROM APPLICATION TEXT",
        level=1,
    )
    validation = package.get("validation") or {}
    add_body(f"Status: {validation.get('status')}")
    for item in validation.get("checks") or []:
        add_body(f"{item.get('status')}: {item.get('message')}")
    for warning in validation.get("warnings") or []:
        add_body("Warning: " + str(warning))
    for blocker in validation.get("blockers") or []:
        add_body("Blocker: " + str(blocker))
    document.add_heading("Limitations", level=1)
    for notice in package.get("notices") or []:
        add_body(notice)

    output = BytesIO()
    document.save(output)
    return output.getvalue()
