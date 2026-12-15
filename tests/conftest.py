import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.platform_v2.api import create_app
from src.platform_v2.auth import hasher
from src.platform_v2.db import Base, Grant, Patient, User, make_engine, sessions
from src.platform_v2.settings import Settings

PASSWORD = "Synthetic fixture passphrase 2026"


@pytest.fixture(autouse=True)
def isolate_provider_credentials(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for var in (
        "OPENAI_API_KEY",
        "EHR_OPENAI_API_KEY",
        "GROQ_API_KEY",
        "EHR_GROQ_API_KEY",
        "EHR_GROQ_ENABLED",
        "EHR_DATABASE_URL",
    ):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def engine(tmp_path):
    db = make_engine(f"sqlite:///{tmp_path / 'test.sqlite3'}")
    Base.metadata.create_all(db)
    yield db
    db.dispose()


@pytest.fixture
def app(engine):
    password_hash = hasher.hash(PASSWORD)
    with sessions(engine).begin() as db:
        db.add_all([Patient(id="a", label="Chart A"), Patient(id="b", label="Chart B")])
        for role, identifier in [
            ("admin", "owner"),
            ("clinician", "reader"),
            ("auditor", "auditor"),
        ]:
            db.add(
                User(
                    id=identifier,
                    username=identifier,
                    role=role,
                    password_hash=password_hash,
                )
            )
        db.flush()
        db.add_all(
            [
                Grant(user_id="owner", patient_id="a"),
                Grant(user_id="reader", patient_id="b"),
            ]
        )
    return create_app(Settings(), engine)


@pytest.fixture
def clients(app):
    with (
        TestClient(app) as admin,
        TestClient(app) as clinician,
        TestClient(app) as auditor,
    ):
        for client, name in [
            (admin, "owner"),
            (clinician, "reader"),
            (auditor, "auditor"),
        ]:
            login = client.post(
                "/api/v1/auth/login", json={"username": name, "password": PASSWORD}
            )
            assert login.status_code == 200, login.text
            client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield admin, clinician, auditor


@pytest.fixture
def upload():
    def send(
        client,
        name="source.txt",
        text="2025-06-01 Lab: Potassium | 4.2 | mmol/L",
        patient="a",
    ):
        raw = text.encode() if isinstance(text, str) else text
        return client.post(
            f"/api/v1/patients/{patient}/documents", files={"file": (name, raw)}
        )

    return send


@pytest.fixture
def tesseract(monkeypatch):
    import shutil

    system = Path(r"C:\Program Files\Tesseract-OCR")
    if not shutil.which("tesseract") and (system / "tesseract.exe").is_file():
        monkeypatch.setenv("PATH", str(system) + os.pathsep + os.environ["PATH"])
    if not shutil.which("tesseract"):
        pytest.skip("Native Tesseract is unavailable.")
