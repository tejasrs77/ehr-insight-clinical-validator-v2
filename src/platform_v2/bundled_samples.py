"""Deterministic bundled synthetic documents for safe public-demo ingestion."""

import hashlib
import io
import json
from functools import lru_cache

import fitz
from docx import Document as WordDocument
from PIL import Image, ImageDraw, ImageFont

SAMPLE_SPECS = (
    {
        "id": "potassium-conflict-txt",
        "filename": "bundled-potassium-conflict.txt",
        "kind": "text",
        "title": "Synthetic Potassium Conflict (TXT)",
        "description": "Triggers conflicting_laboratory findings when validated against baseline labs.",
        "mime": "text/plain",
    },
    {
        "id": "discharge-summary-pdf",
        "filename": "bundled-discharge-note.pdf",
        "kind": "pdf",
        "title": "Synthetic Discharge Summary (PDF)",
        "description": "Multi-section PDF parsed with PyMuPDF for diagnoses, medications, and labs.",
        "mime": "application/pdf",
    },
    {
        "id": "medication-reconciliation-docx",
        "filename": "bundled-med-reconciliation.docx",
        "kind": "docx",
        "title": "Synthetic Medication Reconciliation (DOCX)",
        "description": "Word document with structured clinical table and paragraphs.",
        "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    },
    {
        "id": "scanned-lab-ocr-png",
        "filename": "bundled-scanned-lab.png",
        "kind": "image",
        "title": "Synthetic Scanned Lab Report (PNG OCR)",
        "description": "High-contrast synthetic PNG lab sheet processed via Tesseract OCR.",
        "mime": "image/png",
    },
    {
        "id": "fhir-observation-json",
        "filename": "bundled-fhir-observation.json",
        "kind": "json",
        "title": "Synthetic FHIR R4 Bundle (JSON)",
        "description": "Patient-scoped FHIR R4 Observation & Condition bundle supporting FHIR export.",
        "mime": "application/fhir+json",
    },
)


def _make_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    lines = [
        "SYNTHETIC CLINICAL DISCHARGE SUMMARY (DEMO ONLY)",
        "",
        "History:",
        "2025-06-10 Encounter: Synthetic inpatient stay for dehydration monitoring.",
        "2025-06-10 Diagnosis: Volume depletion (synthetic)",
        "",
        "Laboratory:",
        "2025-06-10 Lab: Chloride | 103 | mmol/L",
        "2025-06-10 Lab: Magnesium | 2.1 | mg/dL",
        "",
        "Medications:",
        "2025-06-10 Medication: Oral rehydration solution | 500 | mL",
    ]
    y = 64
    for line in lines:
        page.insert_text((56, y), line, fontsize=11)
        y += 20
    return doc.tobytes()


def _make_docx() -> bytes:
    doc = WordDocument()
    doc.add_heading("Synthetic Medication Reconciliation", level=1)
    doc.add_paragraph("Medications:")
    doc.add_paragraph("2025-06-12 Medication: Atorvastatin | 20 | mg")
    doc.add_paragraph("2025-06-12 Medication: Amlodipine | 5 | mg")
    table = doc.add_table(rows=2, cols=3)
    table.rows[0].cells[0].text = "Date"
    table.rows[0].cells[1].text = "Medication"
    table.rows[0].cells[2].text = "Dose"
    table.rows[1].cells[0].text = "2025-06-12"
    table.rows[1].cells[1].text = "Atorvastatin"
    table.rows[1].cells[2].text = "20 mg"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_png() -> bytes:
    image = Image.new("L", (1100, 420), color=255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=24)
    lines = [
        "SYNTHETIC LAB SCAN (DEMO ONLY)",
        "Laboratory:",
        "2025-06-15 Lab: Glucose | 118 | mg/dL",
        "2025-06-15 Lab: Calcium | 9.4 | mg/dL",
    ]
    y = 48
    for line in lines:
        draw.text((48, y), line, fill=0, font=font)
        y += 72
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _fhir_bytes(patient_id: str) -> bytes:
    bundle = {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": f"bundled-obs-{patient_id}-1",
                    "status": "final",
                    "code": {"text": "Vitamin D"},
                    "subject": {"reference": f"Patient/{patient_id}"},
                    "effectiveDateTime": "2025-06-14",
                    "valueQuantity": {"value": 34, "unit": "ng/mL"},
                }
            },
            {
                "resource": {
                    "resourceType": "Condition",
                    "id": f"bundled-cond-{patient_id}-1",
                    "clinicalStatus": {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                                "code": "active",
                            }
                        ]
                    },
                    "code": {"text": "Synthetic wellness follow-up"},
                    "subject": {"reference": f"Patient/{patient_id}"},
                    "onsetDateTime": "2025-06-14",
                }
            },
        ],
    }
    return json.dumps(bundle, indent=2).encode("utf-8")


@lru_cache
def _static_samples() -> dict[str, bytes]:
    return {
        "potassium-conflict-txt": (
            "Laboratory:\n"
            "2025-06-01 Lab: Potassium | 4.1 | mmol/L\n"
            "2025-06-01 Lab: Potassium | 4.9 | mmol/L\n"
        ).encode("utf-8"),
        "discharge-summary-pdf": _make_pdf(),
        "medication-reconciliation-docx": _make_docx(),
        "scanned-lab-ocr-png": _make_png(),
    }


def list_samples():
    return [dict(item) for item in SAMPLE_SPECS]


def sample_payload(sample_id: str, patient_id: str) -> tuple[str, str, bytes]:
    spec = next((item for item in SAMPLE_SPECS if item["id"] == sample_id), None)
    if spec is None:
        raise KeyError(sample_id)
    if sample_id == "fhir-observation-json":
        return spec["filename"], spec["mime"], _fhir_bytes(patient_id)
    return spec["filename"], spec["mime"], _static_samples()[sample_id]


def is_bundled_sample_bytes(raw: bytes, patient_id: str) -> bool:
    digest = hashlib.sha256(raw).hexdigest()
    for spec in SAMPLE_SPECS:
        _, _, content = sample_payload(spec["id"], patient_id)
        if hashlib.sha256(content).hexdigest() == digest:
            return True
    return False
