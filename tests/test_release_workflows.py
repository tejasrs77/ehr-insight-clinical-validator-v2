from datetime import datetime, timedelta, timezone
from io import BytesIO
from secrets import token_urlsafe
from time import sleep
from zipfile import ZipFile

import fitz
import pytest
from docx import Document as WordDocument
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select, update

from conftest import PASSWORD
from src.platform_v2 import api, workflow
from src.platform_v2.db import Audit, LoginSession, sessions
from src.platform_v2.retrieval import Retriever
from test_api import ask

BASE = "/api/v1"


def test_reject_conflict_with_auditable_reviewer(clients, app, engine, upload):
    owner, stranger, auditor = clients
    account = {
        "username": "release-reviewer",
        "password": token_urlsafe(22),
        "role": "clinician",
    }
    created = owner.post(BASE + "/users", json=account)
    assert created.status_code == 201
    reviewer = created.json()["id"]
    assert owner.put(f"{BASE}/patients/a/grants/{reviewer}").status_code == 200
    prefix = "History:\nLaboratory:\n2025-06-01 Lab: Potassium | "
    assert upload(owner, "prior.txt", prefix + "4.2 | mmol/L").status_code == 201
    doc = upload(owner, "synthetic-conflict.txt", prefix + "4.7 | mmol/L").json()["id"]
    endpoint = BASE + "/patients/a/workflows"
    payload = {"document_id": doc, "request_key": "release-review"}
    run = owner.post(endpoint, json=payload).json()
    assert run["status"] == "pending_review"
    assert {f["code"] for f in run["report"]["findings"]} == {"conflicting_laboratory"}
    citations = ask(owner, "What potassium was recorded?").json()["citations"]
    assert all(
        any(value in hit["snippet"] for hit in citations) for value in ("4.2", "4.7")
    )
    run_url = f"{endpoint}/{run['id']}"
    review_url = run_url + "/review"
    notes = (
        "Rejected for release testing because the synthetic potassium values conflict."
    )
    decision = {"decision": "rejected", "notes": notes}
    assert stranger.get(run_url).status_code == 404
    assert stranger.get(f"{BASE}/patients/b/workflows/{run['id']}").status_code == 404
    assert stranger.post(review_url, json=decision).status_code == 404
    assert auditor.post(review_url, json=decision).status_code == 403
    assert (
        owner.post(
            review_url, json={**decision, "decision": "pending_review"}
        ).status_code
        == 422
    )
    with TestClient(app) as clinician:
        login = clinician.post(
            BASE + "/auth/login",
            json={
                "username": account["username"],
                "password": account["password"],
            },
        )
        assert login.status_code == 200
        clinician.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        queue = BASE + "/workflows?pending_only=true"
        assert {item["id"] for item in clinician.get(queue).json()} == {run["id"]}
        response = clinician.post(review_url, json=decision)
        assert response.status_code == 200
        updated = response.json()
        assert updated["status"] == updated["report"]["review_status"] == "rejected"
        (entry,) = updated["reviews"]
        assert entry["reviewer_id"] == reviewer and entry["notes"] == notes
        assert (
            abs(
                (
                    datetime.now(timezone.utc)
                    - datetime.fromisoformat(entry["reviewed_at"])
                ).total_seconds()
            )
            < 90
        )
        assert clinician.get(queue).json() == []
        assert clinician.post(review_url, json=decision).status_code == 409
    assert owner.post(endpoint, json=payload).json()["reviews"] == [entry]
    assert owner.get(run_url).json()["status"] == "rejected"
    assert any(
        event["action"] == "review_validation" and event["actor"] == reviewer
        for event in auditor.get(BASE + "/audit").json()
    )
    with sessions(engine)() as db:
        assert (
            db.scalar(
                select(Audit).where(
                    Audit.target == run["id"], Audit.action == "review_validation"
                )
            ).request_id
            == response.headers["x-request-id"]
        )


def test_expired_session_denies_access_and_refresh(app, engine):
    with TestClient(app) as client:
        login = client.post(
            BASE + "/auth/login", json={"username": "owner", "password": PASSWORD}
        )
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        assert client.get(BASE + "/me").status_code == 200
        with sessions(engine).begin() as db:
            expires = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
                seconds=1
            )
            db.execute(
                update(LoginSession)
                .where(LoginSession.user_id == "owner")
                .values(expires=expires)
            )
        assert client.get(BASE + "/me").status_code == 401
        assert client.post(BASE + "/auth/refresh").status_code == 401


def test_actual_graph_timeout_leaves_request_key_retryable(
    clients, upload, monkeypatch
):
    owner, _, _ = clients
    endpoint = BASE + "/patients/a/workflows"
    data = {"document_id": upload(owner).json()["id"], "request_key": "timed-release"}

    def slow(*_args, **_kwargs):
        sleep(0.25)
        return [], [], []

    def short_deadline(db, retriever, settings, document_id, patient_id):
        config = settings.model_copy(update={"workflow_timeout_seconds": 1})
        return workflow.execute_workflow(db, retriever, config, document_id, patient_id)

    with monkeypatch.context() as patch:
        patch.setattr(Retriever, "rankings", slow)
        patch.setattr(api, "execute_workflow", short_deadline)
        assert owner.post(endpoint, json=data).status_code == 503
        assert owner.get(BASE + "/workflows").json() == []
    assert owner.post(endpoint, json=data).status_code == 201


def document_bytes(format):
    lab = "Lab: Potassium | 4.2 | mmol/L"
    raw = BytesIO()
    if format == "docx":
        doc = WordDocument()
        doc.add_paragraph(lab)
        doc.save(raw)
        return raw.getvalue()
    if format == "json":
        return b'{"lab":"Potassium 4.2 mmol/L"}'
    if format in {"jpeg", "scan.pdf"}:
        image = Image.new("RGB", (960, 160), "white")
        for font_name in ("arial.ttf", "DejaVuSans.ttf"):
            try:
                font = ImageFont.truetype(font_name, 38)
                break
            except OSError:
                continue
        else:
            font = ImageFont.load_default(size=38)
        ImageDraw.Draw(image).text((25, 35), lab, font=font, fill="black")
        image.save(raw, format="JPEG", quality=95)
        if format == "jpeg":
            return raw.getvalue()
    with fitz.open() as pdf:
        page = pdf.new_page()
        if format == "scan.pdf":
            page.insert_image(fitz.Rect(35, 65, 550, 151), stream=raw.getvalue())
        else:
            page.insert_text((35, 65), lab)
        return pdf.tobytes()


@pytest.mark.parametrize("format", ["pdf", "docx", "json", "jpeg", "scan.pdf"])
def test_synthetic_document_routes_return_source_offsets(
    format, clients, upload, request
):
    if format in {"jpeg", "scan.pdf"}:
        request.getfixturevalue("tesseract")
    owner, _, _ = clients
    received = upload(owner, name="release." + format, text=document_bytes(format))
    assert received.status_code == 201, received.text
    doc_id = received.json()["id"]
    page = owner.get(f"{BASE}/patients/a/documents/{doc_id}").json()["pages"][0]["text"]
    answer = ask(owner, "Potassium").json()
    assert answer["status"] == "answered"
    (first,) = answer["citations"]
    assert first["document_id"] == doc_id and "4.2" in first["snippet"]
    assert page[first["start"] : first["end"]] == first["snippet"]


def test_invalid_document_packages_are_client_errors(clients, upload):
    owner, _, _ = clients
    invalid_word = BytesIO()
    with ZipFile(invalid_word, "w") as package:
        package.writestr("word/document.xml", "<broken")
    valid_image = BytesIO()
    Image.new("RGB", (100, 100)).save(valid_image, format="JPEG")
    for name, invalid in [
        ("broken.docx", invalid_word.getvalue()),
        ("nan.json", b'{"value": NaN}'),
        ("overflow.json", b'{"value":1e999}'),
        ("malformed.json", b'{"value":}'),
        ("invalid.jpeg", b"not an image"),
        ("truncated.jpeg", valid_image.getvalue()[:-20]),
    ]:
        assert upload(owner, name=name, text=invalid).status_code == 422
