"""Server-owned synthetic charts, clinical records, and demo fixtures."""

import json

DEMO = {
    "demo-001": (
        "demo-labs.txt",
        "Laboratory:\n2025-06-01 Lab: Potassium | 4.2 | mmol/L",
        "What potassium was recorded?",
    ),
    "demo-002": (
        "demo-medications.txt",
        "Medications:\n2025-06-01 Medication: Example medicine | 10 | synthetic-unit",
        "What medication was recorded?",
    ),
}


def approved_demo_request(patient_id, question, citations):
    fixture = DEMO.get(patient_id)
    if not fixture or question != fixture[2]:
        return False
    return bool(citations) and all(
        item.document_id and item.snippet == fixture[1].splitlines()[-1]
        for item in citations
    )


def synthetic_fhir_bundle(patient_id: str) -> str:
    return json.dumps(
        {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {
                    "resource": {
                        "resourceType": "Patient",
                        "id": patient_id,
                        "active": True,
                    }
                },
                {
                    "resource": {
                        "resourceType": "Condition",
                        "id": f"cond-{patient_id}-1",
                        "clinicalStatus": {
                            "coding": [
                                {
                                    "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                                    "code": "active",
                                }
                            ]
                        },
                        "code": {"text": "Seasonal allergic rhinitis (synthetic)"},
                        "subject": {"reference": f"Patient/{patient_id}"},
                        "onsetDateTime": "2025-04-12",
                    }
                },
                {
                    "resource": {
                        "resourceType": "AllergyIntolerance",
                        "id": f"allergy-{patient_id}-1",
                        "clinicalStatus": {
                            "coding": [
                                {
                                    "system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical",
                                    "code": "active",
                                }
                            ]
                        },
                        "code": {"text": "Sulfonamide antibiotic (synthetic)"},
                        "patient": {"reference": f"Patient/{patient_id}"},
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": f"obs-{patient_id}-1",
                        "status": "final",
                        "code": {"text": "Ferritin"},
                        "subject": {"reference": f"Patient/{patient_id}"},
                        "effectiveDateTime": "2025-05-18",
                        "valueQuantity": {"value": 68, "unit": "ng/mL"},
                    }
                },
            ],
        },
        indent=2,
    )


def build_demo_charts(workspace_prefix: str = ""):
    """Return 10 rich synthetic charts covering labs, meds, conflicts, reviews, FHIR, and missing evidence."""

    def pid(base: str) -> str:
        return f"{workspace_prefix}-{base}" if workspace_prefix else base

    p7 = pid("demo-007")
    return [
        {
            "id": pid("demo-001"),
            "label": "Synthetic Chart 01 · Renal & Electrolytes",
            "documents": [
                (
                    "demo-labs.txt",
                    (
                        "History:\n2025-06-01 Encounter: Outpatient nephrology follow-up for synthetic electrolyte monitoring.\n"
                        "2025-06-01 Diagnosis: Mild acute kidney injury (synthetic)\n"
                        "Laboratory:\n"
                        "2025-06-01 Lab: Potassium | 4.2 | mmol/L\n"
                        "2025-06-01 Lab: Sodium | 138 | mmol/L\n"
                        "2025-06-01 Lab: Creatinine | 1.6 | mg/dL\n"
                        "2025-06-01 Lab: Hemoglobin | 11.4 | g/dL"
                    ),
                ),
                (
                    "synthetic-conflict.txt",
                    (
                        "Laboratory:\n"
                        "2025-06-01 Lab: Potassium | 4.7 | mmol/L\n"
                        "2025-06-01 Lab: Bicarbonate | 22 | mmol/L"
                    ),
                ),
            ],
            "workflows": [
                {
                    "document_name": "synthetic-conflict.txt",
                    "request_key": "seed-conflict-001",
                    "review": None,
                }
            ],
        },
        {
            "id": pid("demo-002"),
            "label": "Synthetic Chart 02 · Medication Reconciliation",
            "documents": [
                (
                    "demo-medications.txt",
                    (
                        "Medications:\n"
                        "2025-06-01 Medication: Example medicine | 10 | synthetic-unit\n"
                        "2025-06-01 Medication: Lisinopril | 10 | mg\n"
                        "2025-06-01 Medication: Metformin | 500 | mg\n"
                        "Allergies:\n"
                        "2025-05-10 Allergy: Penicillin | Rash | documented"
                    ),
                ),
                (
                    "medication-followup.txt",
                    (
                        "Medications:\n"
                        "2025-06-01 Medication: Lisinopril | 10 | mcg\n"
                        "History:\n"
                        "Synthetic medication reconciliation note awaiting unit verification."
                    ),
                ),
            ],
            "workflows": [
                {
                    "document_name": "medication-followup.txt",
                    "request_key": "seed-unit-002",
                    "review": None,
                }
            ],
        },
        {
            "id": pid("demo-003"),
            "label": "Synthetic Chart 03 · Cardiopulmonary Review",
            "documents": [
                (
                    "cardio-admission.txt",
                    (
                        "History:\n2025-05-20 Encounter: Synthetic cardiology observation visit for exertional dyspnea.\n"
                        "2025-05-20 Diagnosis: Compensated heart failure (synthetic)\n"
                        "Laboratory:\n"
                        "2025-05-20 Lab: BNP | 410 | pg/mL\n"
                        "2025-05-20 Lab: Sodium | 136 | mmol/L\n"
                        "Medications:\n"
                        "2025-05-20 Medication: Furosemide | 40 | mg"
                    ),
                ),
                (
                    "cardio-recheck.txt",
                    (
                        "Laboratory:\n"
                        "2025-05-20 Lab: BNP | 685 | pg/mL\n"
                        "Procedures:\n"
                        "2025-05-21 Procedure: Transthoracic echocardiogram | LVEF 45% | synthetic"
                    ),
                ),
            ],
            "workflows": [
                {
                    "document_name": "cardio-recheck.txt",
                    "request_key": "seed-cardio-003",
                    "review": {
                        "decision": "rejected",
                        "notes": "Rejected pending lab repeat: same-day BNP entries (410 vs 685 pg/mL) conflict across admission and recheck notes.",
                    },
                }
            ],
        },
        {
            "id": pid("demo-004"),
            "label": "Synthetic Chart 04 · Endocrine & Glycemic Panel",
            "documents": [
                (
                    "endocrine-clinic.txt",
                    (
                        "History:\n2025-05-14 Encounter: Synthetic endocrinology quarterly review.\n"
                        "2025-05-14 Diagnosis: Type 2 diabetes mellitus (synthetic)\n"
                        "Laboratory:\n"
                        "2025-05-14 Lab: HbA1c | 7.4 | %\n"
                        "2025-05-14 Lab: Fasting Glucose | 138 | mg/dL\n"
                        "Medications:\n"
                        "2025-05-14 Medication: Metformin | 1000 | mg"
                    ),
                )
            ],
            "workflows": [
                {
                    "document_name": "endocrine-clinic.txt",
                    "request_key": "seed-endo-004",
                    "review": {
                        "decision": "approved",
                        "notes": "Verified structured HbA1c, fasting glucose, and Metformin dose against source encounter note.",
                    },
                }
            ],
        },
        {
            "id": pid("demo-005"),
            "label": "Synthetic Chart 05 · Anticoagulation & Duplicate Check",
            "documents": [
                (
                    "anticoag-baseline.txt",
                    (
                        "Medications:\n"
                        "2025-05-28 Medication: Warfarin | 5 | mg\n"
                        "Laboratory:\n"
                        "2025-05-28 Lab: INR | 2.4 | ratio"
                    ),
                ),
                (
                    "anticoag-duplicate.txt",
                    (
                        "Medications:\n"
                        "2025-05-28 Medication: Warfarin | 5 | mg\n"
                        "History:\n"
                        "2025-05-29 Encounter: Anticoagulation follow-up visit repeating prior medication block."
                    ),
                ),
            ],
            "workflows": [
                {
                    "document_name": "anticoag-duplicate.txt",
                    "request_key": "seed-dup-005",
                    "review": None,
                }
            ],
        },
        {
            "id": pid("demo-006"),
            "label": "Synthetic Chart 06 · Hematology Panel",
            "documents": [
                (
                    "hematology-cbc.txt",
                    (
                        "History:\n2025-05-25 Encounter: Synthetic hematology surveillance visit.\n"
                        "Laboratory:\n"
                        "2025-05-25 Lab: Platelets | 145 | 10^9/L\n"
                        "2025-05-25 Lab: Albumin | 3.4 | g/dL\n"
                        "2025-05-25 Lab: Phosphate | 3.8 | mg/dL\n"
                        "2025-05-25 Lab: Magnesium | 1.9 | mg/dL"
                    ),
                )
            ],
            "workflows": [],
        },
        {
            "id": p7,
            "label": "Synthetic Chart 07 · FHIR R4 Allergy & Labs",
            "documents": [
                ("fhir-allergy-labs.json", synthetic_fhir_bundle(p7)),
            ],
            "workflows": [],
        },
        {
            "id": pid("demo-008"),
            "label": "Synthetic Chart 08 · Infectious Disease Workup",
            "documents": [
                (
                    "infectious-workup.txt",
                    (
                        "History:\n2025-05-30 Encounter: Synthetic febrile workup and hydration protocol.\n"
                        "2025-05-30 Symptom: Fever | 38.6 | C\n"
                        "Laboratory:\n"
                        "2025-05-30 Lab: Lactate | 2.1 | mmol/L\n"
                        "2025-05-30 Lab: WBC | 13.8 | 10^9/L\n"
                        "Medications:\n"
                        "2025-05-30 Medication: Ceftriaxone | 1000 | mg"
                    ),
                )
            ],
            "workflows": [],
        },
        {
            "id": pid("demo-009"),
            "label": "Synthetic Chart 09 · Longitudinal Renal Timeline",
            "documents": [
                (
                    "longitudinal-renal.txt",
                    (
                        "Laboratory:\n"
                        "2025-01-15 Lab: Creatinine | 1.2 | mg/dL\n"
                        "2025-03-20 Lab: Creatinine | 1.4 | mg/dL\n"
                        "2025-05-10 Lab: Creatinine | 1.5 | mg/dL\n"
                        "2025-06-01 Lab: Creatinine | 1.3 | mg/dL\n"
                        "2025-06-01 Lab: Calcium | 9.2 | mg/dL"
                    ),
                )
            ],
            "workflows": [],
        },
        {
            "id": pid("demo-010"),
            "label": "Synthetic Chart 10 · Narrative Consult Note",
            "documents": [
                (
                    "consult-narrative.txt",
                    (
                        "History:\nSynthetic outpatient consultation narrative with no structured laboratory or medication rows.\n"
                        "Assessment:\nChart intentionally lacks structured entries to demonstrate missing_information validation and abstention."
                    ),
                )
            ],
            "workflows": [
                {
                    "document_name": "consult-narrative.txt",
                    "request_key": "seed-missing-010",
                    "review": None,
                }
            ],
        },
    ]
