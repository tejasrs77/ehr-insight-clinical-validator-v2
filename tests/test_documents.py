from io import BytesIO

import fitz
import pytest
from docx import Document as WordDocument
from PIL import Image, ImageDraw, ImageFont

from src.platform_v2.documents import chunk_spans, extract
from src.platform_v2.settings import Settings


def test_native_pdf_and_docx():
    with fitz.open() as pdf:
        surface = pdf.new_page()
        surface.insert_text((45, 65), "Lab: Potassium | 4.2 | mmol/L")
        _, kind, pages, _ = extract("sample.pdf", pdf.tobytes(), "a", Settings())
    assert kind == "pdf" and "Potassium" in pages[0]["text"]
    assert pages[0]["method"] == "native"
    word = WordDocument()
    word.add_paragraph("History")
    table = word.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Test"
    table.cell(0, 1).text = "Potassium"
    raw = BytesIO()
    word.save(raw)
    assert extract("report.docx", raw.getvalue(), "a", Settings())[2][0]["tables"] == [
        [["Test", "Potassium"]]
    ]


def test_native_tesseract_extracts_image_and_scanned_pdf(tesseract):
    image = Image.new("RGB", (800, 150), "white")
    try:
        font = ImageFont.truetype("arial.ttf", 37)
    except OSError:
        try:
            font = ImageFont.truetype("DejaVuSans.ttf", 37)
        except OSError:
            font = ImageFont.load_default(size=37)
    ImageDraw.Draw(image).text(
        (25, 30), "POTASSIUM 4.2 mmol/L", font=font, fill="black"
    )
    raw = BytesIO()
    image.save(raw, format="PNG")
    with fitz.open() as pdf:
        surface = pdf.new_page(width=800, height=150)
        surface.insert_image(surface.rect, stream=raw.getvalue())
        sources = [("scan.png", raw.getvalue()), ("scan.pdf", pdf.tobytes())]
    for name, content in sources:
        result = extract(name, content, "a", Settings())[2][0]
        assert "POTASSIUM" in result["text"]
        assert result["method"] == "ocr" and result["boxes"]


def test_chunk_offsets_and_sections():
    text = "History:\n" + "past " * 24 + "\nAllergies:\nAllergy: Synthetic entry"
    chunks = list(chunk_spans([{"number": 1, "text": text}], 20, 4))
    assert {row[1] for row in chunks} == {"History", "Allergies"}
    assert chunks[0][3] > chunks[1][2]
    assert all(text[start:end] == content for _, _, start, end, content in chunks)
    with pytest.raises(ValueError, match="Invalid upload name"):
        extract("../sample.txt", b"test", "a", Settings())
