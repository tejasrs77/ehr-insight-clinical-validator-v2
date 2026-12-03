import hashlib
import io
import json
import math
import re
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

import fitz
from docx import Document as WordDocument
from lxml.etree import XMLSyntaxError
from PIL import Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

from .db import Chunk
from .fhir import normalize_resources

FORMATS = {
    ".pdf": "pdf",
    ".txt": "text",
    ".docx": "docx",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".json": "json",
}
SECTION = re.compile(
    r"^(?P<name>diagnoses|diagnosis|symptoms|medications|allergies|laboratory|labs|procedures|"
    r"encounters|history|assessment|findings|impression|plan|results|demographics)\s*:\s*$",
    re.I,
)
MAX_TEXT = 500_000
MAX_PIXELS = 16_000_000


def finite_json_number(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("JSON contains a non-finite number.")
    return value


def name_and_kind(name):
    if not name or len(name) > 160 or any(c in name for c in ("/", "\\", ":", "\x00")):
        raise ValueError("Invalid upload name.")
    name = name.strip()
    kind = FORMATS.get(PurePosixPath(name).suffix.lower())
    if not kind or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("Unsupported file extension.")
    return name, kind


def preprocess(image):
    import numpy as np

    gray = ImageOps.grayscale(image)
    if (
        gray.width * gray.height > MAX_PIXELS
        or min(gray.size) < 32
        or ImageStat.Stat(gray).stddev[0] < 4
    ):
        raise ValueError("The image quality is insufficient for OCR.")
    clean = ImageOps.autocontrast(gray.filter(ImageFilter.MedianFilter(3)))
    sample = clean.copy()
    sample.thumbnail((600, 600))

    def line_separation(angle):
        frame = np.asarray(sample.rotate(angle, expand=False, fillcolor=255))
        return float(np.var((frame < 140).sum(axis=1)))

    baseline = line_separation(0)
    best = max(range(-8, 9, 2), key=line_separation)
    if best and line_separation(best) > baseline * 1.15:
        clean = clean.rotate(best, expand=True, fillcolor=255)
    return clean


def ocr(image, page_number, minimum):
    import pytesseract

    try:
        data = pytesseract.image_to_data(
            preprocess(image), output_type=pytesseract.Output.DICT, timeout=12
        )
    except (
        pytesseract.TesseractError,
        pytesseract.TesseractNotFoundError,
        RuntimeError,
    ):
        raise ValueError(
            "OCR is unavailable or exceeded its processing limit."
        ) from None
    confidence = []
    boxes = []
    lines = {}
    for i, word in enumerate(data["text"]):
        score = float(data["conf"][i])
        if word.strip() and score >= 0:
            line = tuple(data[key][i] for key in ("block_num", "par_num", "line_num"))
            lines.setdefault(line, []).append(word)
            confidence.append(score)
            boxes.append(
                {
                    "word": word,
                    "confidence": score,
                    "box": [data[key][i] for key in ("left", "top", "width", "height")],
                }
            )
    average = sum(confidence) / len(confidence) if confidence else 0
    return page(
        page_number,
        "\n".join(" ".join(words) for words in lines.values()),
        method="ocr",
        confidence=average,
        boxes=boxes,
        review=average < minimum,
    )


def page(number, text, **metadata):
    return {
        "number": number,
        "text": text,
        "method": "native",
        "confidence": None,
        "review": False,
        **metadata,
    }


def extract(name, raw, patient_id, settings):
    name, kind = name_and_kind(name)
    if not raw or len(raw) > settings.max_upload_bytes:
        raise ValueError("File is empty or exceeds the upload limit.")
    resources = []
    try:
        if kind == "pdf":
            if not raw.startswith(b"%PDF-"):
                raise ValueError("Invalid PDF file.")
            with fitz.open(stream=raw, filetype="pdf") as pdf:
                if pdf.needs_pass or not 0 < len(pdf) <= settings.max_pages:
                    raise ValueError("Encrypted or oversized PDF.")
                pages = []
                for index, surface in enumerate(pdf, 1):
                    body = surface.get_text(sort=True)
                    if body.strip():
                        tables = [
                            table.extract() for table in surface.find_tables().tables
                        ]
                        pages.append(page(index, body, tables=tables))
                    else:
                        scale = min(
                            2,
                            (MAX_PIXELS / max(1, surface.rect.get_area())) ** 0.5
                            * 0.98,
                        )
                        pixels = surface.get_pixmap(
                            matrix=fitz.Matrix(scale, scale),
                            colorspace=fitz.csGRAY,
                            alpha=False,
                        )
                        pages.append(
                            ocr(
                                Image.frombytes(
                                    "L", (pixels.width, pixels.height), pixels.samples
                                ),
                                index,
                                settings.ocr_confidence,
                            )
                        )
        elif kind == "image":
            with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG"]) as source:
                if source.width * source.height > MAX_PIXELS:
                    raise ValueError("Image exceeds the pixel limit.")
                expected = "PNG" if name.lower().endswith(".png") else "JPEG"
                if source.format != expected:
                    raise ValueError("Image signature does not match its extension.")
                try:
                    image = ImageOps.exif_transpose(source)
                except OSError:
                    raise ValueError(
                        "The uploaded image could not be decoded."
                    ) from None
                pages = [ocr(image, 1, settings.ocr_confidence)]
        elif kind == "docx":
            with ZipFile(io.BytesIO(raw)) as archive:
                entries = archive.infolist()
                if (
                    len(entries) > 300
                    or sum(item.file_size for item in entries) > 30_000_000
                ):
                    raise ValueError("Compressed document exceeds its expansion limit.")
                if "word/document.xml" not in archive.namelist():
                    raise ValueError("Invalid Word document.")
            try:
                word = WordDocument(io.BytesIO(raw))
            except (KeyError, XMLSyntaxError):
                raise ValueError(
                    "The Word document package could not be parsed."
                ) from None
            tables = [
                [[cell.text for cell in row.cells] for row in tbl.rows]
                for tbl in word.tables
            ]
            lines = [para.text for para in word.paragraphs]
            lines.extend(" | ".join(row) for tbl in tables for row in tbl)
            pages = [page(1, "\n".join(lines), tables=tables, method="logical-block")]
        elif kind == "json":
            value = json.loads(
                raw.decode("utf-8-sig"),
                parse_float=finite_json_number,
                parse_constant=finite_json_number,
            )
            if not isinstance(value, (dict, list)):
                raise ValueError("Structured JSON must contain an object or array.")
            if isinstance(value, dict) and "resourceType" in value:
                resources = normalize_resources(value, patient_id)
                kind = "fhir"
                pages = [
                    page(
                        i,
                        json.dumps(item, ensure_ascii=False, indent=2),
                        method="resource",
                    )
                    for i, item in enumerate(resources, 1)
                ]
            else:
                pages = [page(1, json.dumps(value, ensure_ascii=False, indent=2))]
        else:
            body = raw.decode("utf-8-sig")
            if any(ord(c) < 32 and c not in "\n\r\t" for c in body):
                raise ValueError("Text files must contain valid plain text.")
            pages = [page(1, body)]
    except (
        UnicodeDecodeError,
        BadZipFile,
        UnidentifiedImageError,
        fitz.FileDataError,
        RecursionError,
        Image.DecompressionBombError,
    ):
        raise ValueError("The uploaded file could not be parsed.") from None
    if (
        not any(item["text"].strip() for item in pages)
        or sum(len(p["text"]) for p in pages) > MAX_TEXT
    ):
        raise ValueError(
            "The document has no usable text or exceeds the extracted text limit."
        )
    return name, kind, pages, resources


def chunk_spans(pages, size, overlap):
    for item in pages:
        body = item["text"]
        sections = [(0, "General")]
        for line in re.finditer(r"(?m)^.*$", body):
            match = SECTION.match(line[0].strip())
            if match:
                sections.append((line.start(), match["name"].title()))
        for n, (begin, label) in enumerate(sections):
            end = sections[n + 1][0] if n + 1 < len(sections) else len(body)
            words = list(re.finditer(r"\S+", body[begin:end]))
            for offset in range(0, len(words), size - overlap):
                final = min(offset + size, len(words))
                start = begin + words[offset].start()
                stop = begin + words[final - 1].end()
                yield item, label, start, stop, body[start:stop]
                if final == len(words):
                    break


def index_document(db, document, model, settings):
    spans = list(
        chunk_spans(document.pages, settings.chunk_words, settings.chunk_overlap)
    )
    embeddings = model.encode([content for _, _, _, _, content in spans])
    for (item, label, start, end, content), vector in zip(
        spans, embeddings, strict=True
    ):
        chunk_id = hashlib.sha256(
            f"{document.id}:{item['number']}:{start}:{end}".encode()
        ).hexdigest()[:48]
        db.add(
            Chunk(
                id=chunk_id,
                document_id=document.id,
                patient_id=document.patient_id,
                page=item["number"],
                section=label,
                start=start,
                end=end,
                content=content,
                confidence=item["confidence"],
                model=model.identity,
                embedding=vector,
            )
        )
