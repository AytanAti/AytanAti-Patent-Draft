from io import BytesIO

from docx import Document
import pymupdf as fitz

from modules.documents.text_reader import read_document, read_document_segments


def test_pdf_segments_keep_one_based_page_and_block_location():
    pdf_document = fitz.open()
    page = pdf_document.new_page()
    page.insert_text((72, 72), "Ethanol was used as solvent.")
    page.insert_text((72, 100), "The reaction was heated to 80 C.")
    payload = pdf_document.tobytes()
    pdf_document.close()

    segments = read_document_segments(BytesIO(payload), "pdf")

    assert len(segments) >= 1
    assert all(segment["source"]["page"] == 1 for segment in segments)
    assert any("Ethanol" in segment["text"] for segment in segments)
    assert all(segment["source"]["field_path"].startswith("pdf_block") for segment in segments)


def test_docx_segments_keep_paragraph_and_table_coordinates():
    document = Document()
    document.add_paragraph("Synthesis was carried out overnight.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Compound"
    table.cell(0, 1).text = "IC50"
    table.cell(1, 0).text = "CMP-01"
    table.cell(1, 1).text = "12.5 uM"
    buffer = BytesIO()
    document.save(buffer)

    segments = read_document_segments(BytesIO(buffer.getvalue()), "docx")

    paragraph = next(item for item in segments if item["segment_id"] == "para_0001")
    table_value = next(item for item in segments if "12.5 uM" in item["text"])
    assert paragraph["source"]["record_index"] == 1
    assert table_value["source"]["sheet"] == "Table 1"
    assert table_value["source"]["row"] == 2
    assert "IC50: 12.5 uM" in table_value["text"]
    assert table_value["source"]["field_path"] == "table[1].row[2]"


def test_read_document_remains_backward_compatible():
    document = Document()
    document.add_paragraph("Paragraph one.")
    buffer = BytesIO()
    document.save(buffer)

    result = read_document(BytesIO(buffer.getvalue()), "docx")
    assert result == "Paragraph one."
