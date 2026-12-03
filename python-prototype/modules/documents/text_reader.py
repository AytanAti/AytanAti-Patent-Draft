from __future__ import annotations

from typing import Any

from docx import Document
import pymupdf as fitz


def _segment(
    segment_id: str,
    text: str,
    *,
    page: int | None = None,
    sheet: str | None = None,
    row: int | None = None,
    record_index: int | None = None,
    field_path: str | None = None,
) -> dict[str, Any]:
    clean_text = (text or "").strip()
    return {
        "segment_id": segment_id,
        "text": clean_text,
        "source": {
            "page": page,
            "sheet": sheet,
            "row": row,
            "record_index": record_index,
            "field_path": field_path,
            "excerpt": clean_text[:500] or None,
        },
    }


def read_document_segments(file, suffix: str) -> list[dict[str, Any]]:
    """Extract document text as small segments with source coordinates.

    PDF source coordinates use 1-based page numbers and PDF block bounding boxes.
    DOCX coordinates use 1-based paragraph indexes or table/row/cell indexes.
    OCR is intentionally not attempted; scanned PDF pages may yield no segments.
    """
    suffix = suffix.lower().lstrip(".")
    segments: list[dict[str, Any]] = []

    if suffix == "pdf":
        with fitz.open(stream=file.getvalue(), filetype="pdf") as pdf:
            for page_index, page in enumerate(pdf, start=1):
                blocks = page.get_text("blocks", sort=True)
                for block_index, block in enumerate(blocks, start=1):
                    block_text = block[4] if len(block) > 4 else ""
                    if not str(block_text).strip():
                        continue
                    bbox = ",".join(
                        str(round(float(value), 1)) for value in block[:4]
                    )
                    segments.append(
                        _segment(
                            f"p{page_index:04d}_b{block_index:04d}",
                            str(block_text),
                            page=page_index,
                            record_index=block_index,
                            field_path=f"pdf_block[{block_index}]@{bbox}",
                        )
                    )
        return segments

    if suffix == "docx":
        document = Document(file)
        for paragraph_index, paragraph in enumerate(document.paragraphs, start=1):
            if paragraph.text.strip():
                segments.append(
                    _segment(
                        f"para_{paragraph_index:04d}",
                        paragraph.text,
                        record_index=paragraph_index,
                        field_path=f"paragraph[{paragraph_index}]",
                    )
                )

        for table_index, table in enumerate(document.tables, start=1):
            if not table.rows:
                continue
            headers = [
                cell.text.strip() or f"Column {column_index}"
                for column_index, cell in enumerate(table.rows[0].cells, start=1)
            ]
            for row_index, row in enumerate(table.rows, start=1):
                values = [cell.text.strip() for cell in row.cells]
                if row_index == 1:
                    row_text = "Table headers: " + " | ".join(
                        value or f"Column {column_index}"
                        for column_index, value in enumerate(values, start=1)
                    )
                else:
                    labelled_values = []
                    for column_index, value in enumerate(values):
                        label = (
                            headers[column_index]
                            if column_index < len(headers)
                            else f"Column {column_index + 1}"
                        )
                        if value:
                            labelled_values.append(f"{label}: {value}")
                    row_text = " | ".join(labelled_values)

                if row_text.strip():
                    segments.append(
                        _segment(
                            f"t{table_index:03d}_r{row_index:04d}",
                            row_text,
                            sheet=f"Table {table_index}",
                            row=row_index,
                            record_index=row_index,
                            field_path=f"table[{table_index}].row[{row_index}]",
                        )
                    )
        return segments

    raise ValueError(f"Неподдерживаемый формат документа: {suffix}")


def read_document(file, suffix):
    """Backward-compatible plain-text reader built on source-aware segments."""
    segments = read_document_segments(file, suffix)
    return "\n".join(segment["text"] for segment in segments)
