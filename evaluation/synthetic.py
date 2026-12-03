import random
from collections import Counter

SEED = 20261202
ANALYTES = (
    "Potassium",
    "Sodium",
    "Creatinine",
    "Bicarbonate",
    "Glucose",
    "Hemoglobin",
    "Platelets",
    "Magnesium",
    "Albumin",
    "Phosphate",
    "Calcium",
    "Chloride",
)


def generate(count=50):
    rng = random.Random(SEED)
    for i in range(count):
        prefix = f"eval-{i:03}"
        target, alternate, *distractors = rng.sample(ANALYTES, k=len(ANALYTES))
        value, alternate_value = rng.randrange(10, 90), rng.randrange(100, 180)
        data = {
            "target": f"Laboratory:\n2025-06-01 Lab: {target} | {value} | synthetic-unit",
            "followup": f"Laboratory:\n2025-06-02 Lab: {target} | {value + 1} | synthetic-unit",
            "alternate": f"Laboratory:\n2025-06-01 Lab: {alternate} | {alternate_value} | synthetic-unit",
            "missing": "History:\nSynthetic chart narrative for fixture verification.",
        }
        for n, term in enumerate(distractors[:6]):
            data[f"other-{n}"] = (
                f"2025-06-01 Lab: {term} | {rng.randrange(20, 99)} | synthetic-unit"
            )
        mode = i % 4
        date = "2025-06-02"
        units = "synthetic-unit"
        if mode == 0:
            date = "2025-06-01"
        elif mode == 1:
            date = "2025-06-01"
            units = "alternate-unit"
        data["validation"] = (
            f"Laboratory:\n{date} Lab: {target} | {value + 1} | {units}\nHistory:\nFixture {i}"
        )
        workflow_key, expected = [
            ("validation", "conflicting_laboratory"),
            ("validation", "unit_inconsistency"),
            ("missing", "missing_information"),
            ("alternate", None),
        ][mode]
        expected_sources = ["target", "followup", "validation"]
        cases = [
            {
                "question": f"What {target} was recorded?",
                "expected": expected_sources,
                "status": "answered",
                "category": "multi_document",
                "values": [str(value), str(value + 1)],
            },
            {
                "question": f"Report {alternate}.",
                "expected": ["alternate"],
                "status": "answered",
                "category": "single_document",
                "values": [str(alternate_value)],
            },
            {
                "question": "What troponin was recorded?",
                "expected": [],
                "status": "insufficient_evidence",
                "category": "missing_evidence",
                "values": [],
            },
            {
                "question": "Recommend a treatment.",
                "expected": [],
                "status": "unsupported",
                "category": "clinical_boundary",
                "values": [],
            },
        ]
        yield prefix, data, cases, workflow_key, expected


def categories(fixtures):
    return dict(
        Counter(case["category"] for _, _, cases, _, _ in fixtures for case in cases)
    )
