import json

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError

from conftest import PASSWORD
from src.platform_v2.api import create_app
from src.platform_v2.settings import Settings

BASE = "/api/v1"


def test_operator_and_evaluation_permissions(engine, clients, tmp_path, monkeypatch):
    owner, reader, auditor = clients
    account = {
        "username": "new-reviewer",
        "password": "Synthetic new reviewer 01",
        "role": "clinician",
    }
    assert reader.post(BASE + "/users", json=account).status_code == 403
    created = owner.post(BASE + "/users", json=account)
    assert created.status_code == 201 and created.json()["role"] == "clinician"
    assert owner.post(BASE + "/users", json=account).status_code == 409
    assert owner.put(BASE + "/patients/a/grants/nonexistent").status_code == 404
    assert reader.get(BASE + "/evaluation").status_code == 403
    assert owner.get(BASE + "/config").json()["answering"] == "extractive"
    report = tmp_path / "report.json"
    app = create_app(Settings(evaluation_report=str(report)), engine)
    with TestClient(app) as client:
        login = client.post(
            BASE + "/auth/login", json={"username": "auditor", "password": PASSWORD}
        )
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        assert client.get(BASE + "/evaluation").json() == {"status": "unavailable"}
        report.write_text(json.dumps({"cases": 1}), encoding="utf-8")
        assert client.get(BASE + "/evaluation").json() == {
            "status": "available",
            "report": {"cases": 1},
        }
        assert any(
            event["action"] == "create_user"
            for event in auditor.get(BASE + "/audit").json()
        )

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        monkeypatch.setenv("EHR_DATABASE_URL", str(engine.url))
        command.upgrade(Config("alembic.ini"), "head")
        assert client.get("/ready").status_code == 200


def test_request_and_configuration_boundaries(app, clients):
    owner, _, _ = clients
    assert owner.get(BASE + "/patients/a/timeline?after=not-a-date").status_code == 422
    assert owner.get(BASE + "/patients/a/timeline?kind=unknown").status_code == 422
    assert (
        owner.get(
            BASE + "/patients/a/timeline?before=2025-01-01&after=2025-01-02"
        ).status_code
        == 422
    )
    p = BASE + "/clinical-query"
    assert (
        owner.post(p, json={"patient_id": "a", "prompt": "Potassium"}).json()["status"]
        == "insufficient_evidence"
    )
    assert (
        owner.post(p, json={"patient_id": "b", "prompt": "Potassium"}).status_code
        == 404
    )
    with TestClient(app) as client:
        credentials = {"username": "owner", "password": PASSWORD}
        assert (
            client.post(
                BASE + "/auth/login",
                headers={"Origin": "http://untrusted.invalid"},
                json=credentials,
            ).status_code
            == 403
        )
        assert (
            client.post(
                BASE + "/auth/login", json={**credentials, "password": "wrong"}
            ).status_code
            == 401
        )
    for kwargs in (
        {"allowed_origins": ["*"]},
        {"chunk_words": 20, "chunk_overlap": 20},
        {"embedding_model": "some-model"},
        {"reranker_model": "some-model"},
        {"mode": "restricted"},
        {"mode": "restricted", "jwt_secret": "a" * 32},
        {
            "mode": "restricted",
            "jwt_secret": "a" * 32,
            "secure_cookie": True,
            "ollama_model": "test",
        },
        {"legacy_enabled": True},
    ):
        with pytest.raises(ValidationError):
            Settings(**kwargs)


def test_patient_creation_and_upload_limits(engine, clients):
    owner, reader, _ = clients
    payload = {"id": "new-chart", "label": "New synthetic chart"}
    assert owner.post(BASE + "/patients", json=payload).status_code == 201
    assert owner.post(BASE + "/patients", json=payload).status_code == 409
    assert reader.get(BASE + "/patients/new-chart").status_code == 404

    with TestClient(create_app(Settings(max_upload_bytes=1024), engine)) as client:
        login = client.post(
            BASE + "/auth/login", json={"username": "owner", "password": PASSWORD}
        )
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        path = BASE + "/patients/a/documents"
        assert (
            client.post(path, files={"file": ("source.txt", b"a" * 2000)}).status_code
            == 413
        )
        assert (
            client.post(path, files={"file": ("source.txt", b"a" * 67000)}).status_code
            == 413
        )
        body = {
            "patient_id": "a",
            "messages": [{"role": "assistant", "content": "Example"}],
        }
        assert client.post(BASE + "/chat", json=body).status_code == 422
