"""Server-owned synthetic text and the only web questions eligible for outbound inference."""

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


PUBLIC_DEMO_QUESTIONS = {
    "demo-001": (DEMO["demo-001"][2], "What hemoglobin was recorded?"),
    "demo-002": (DEMO["demo-002"][2],),
}


def approved_demo_request(patient_id, question, citations):
    fixture = DEMO.get(patient_id)
    if not fixture or question != fixture[2]:
        return False
    return bool(citations) and all(
        item.document_id and item.snippet == fixture[1].splitlines()[-1]
        for item in citations
    )
