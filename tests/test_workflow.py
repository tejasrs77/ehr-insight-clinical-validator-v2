from src.platform_v2 import workflow
from src.platform_v2.schemas import Entity


def test_graph_retries_invalid_evidence_once(clients, upload, monkeypatch):
    owner, _, _ = clients
    malformed = Entity(
        kind="diagnosis",
        name="Synthetic unverified entry",
        citation_id="unknown",
        quote="This text does not appear in the synthetic document.",
        confidence="transcribed",
    )
    monkeypatch.setattr(
        workflow, "fhir_entities", lambda _document, _chunks: [malformed]
    )
    doc = upload(owner).json()["id"]
    response = owner.post(
        "/api/v1/patients/a/workflows",
        json={"document_id": doc, "request_key": "correction"},
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["status"] == "pending_review"
    report = payload["report"]
    assert report["correction_attempts"] == 1
    assert report["unverified"] == ["unknown"]
    assert {item["name"] for item in report["entities"]} == {"Potassium"}
    assert "unverified_evidence" in {item["code"] for item in report["findings"]}


def test_duplicate_finding_cites_both_documents(clients, upload):
    owner, _, _ = clients
    note = "History:\nUnique heading data\nLaboratory:\n2025-06-01 Lab: Potassium | 4.2 | mmol/L"
    assert upload(owner, "original.txt", note).status_code == 201
    doc = upload(owner, "copy.txt", note.replace("Unique", "Other")).json()["id"]
    result = owner.post(
        "/api/v1/patients/a/workflows",
        json={"document_id": doc, "request_key": "duplicate"},
    )
    assert result.status_code == 201, result.text
    report = result.json()["report"]
    finding = next(
        item for item in report["findings"] if item["code"] == "duplicate_content"
    )
    assert len(finding["citations"]) == 2
    sources = {
        item["document_id"]
        for item in report["evidence"]
        if item["id"] in finding["citations"]
    }
    assert doc in sources and len(sources) == 2
