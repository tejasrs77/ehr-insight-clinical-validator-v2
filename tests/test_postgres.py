import os
import secrets

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from alembic import command
from alembic.config import Config

from src.platform_v2.auth import require_patient
from src.platform_v2.db import (
    VECTOR_SIZE,
    Chunk,
    Document,
    Grant,
    Patient,
    User,
    make_engine,
    sessions,
)
from src.platform_v2.documents import index_document
from src.platform_v2.retrieval import Retriever
from src.platform_v2.settings import Settings


def test_postgres_uses_mounted_credential_without_putting_it_in_the_url(
    monkeypatch, tmp_path
):
    credential = secrets.token_urlsafe(24)
    path = tmp_path / "database_credential"
    path.write_text(credential + "\n", encoding="utf-8")
    monkeypatch.setenv("EHR_DATABASE_PASSWORD_FILE", str(path))
    monkeypatch.setattr(
        "src.platform_v2.db.create_engine", lambda url, **options: (url, options)
    )

    url, options = make_engine("postgresql+psycopg://ehr@postgres:5432/ehr")
    assert url.password is None
    assert options["connect_args"]["password"] == credential

    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="credential file is empty"):
        make_engine("postgresql+psycopg://ehr@postgres:5432/ehr")


def test_postgres_live_vector_and_full_text(monkeypatch):
    url = os.getenv("EHR_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set EHR_TEST_POSTGRES_URL to a disposable pgvector database.")
    monkeypatch.setenv("EHR_DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine(url)
    retriever = Retriever(Settings())
    factory = sessions(engine)
    with factory() as db:
        try:
            assert (
                db.scalar(
                    text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
                )
                == "vector"
            )
            assert "USING gin" in db.scalar(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_ehr_chunks_fts'"
                )
            )
            assert (
                db.scalar(
                    text(
                        "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
                        "WHERE a.attrelid = 'ehr_chunks'::regclass AND a.attname = 'embedding'"
                    )
                )
                == f"vector({VECTOR_SIZE})"
            )
            source_ids = {}
            for patient in ("pg-a", "pg-b"):
                db.add(Patient(id=patient, label=patient))
                db.flush()
                doc = Document(
                    patient_id=patient,
                    name="lab.txt",
                    digest="fixture",
                    kind="text",
                    version=1,
                    resources=[],
                    pages=[
                        {"number": 1, "text": "Lab: Potassium 4.2", "confidence": None}
                    ],
                )
                db.add(doc)
                db.flush()
                source_ids[patient] = doc.id
                index_document(db, doc, retriever.embeddings, Settings())
            db.flush()
            with pytest.raises(IntegrityError):
                with db.begin_nested():
                    db.add(
                        Chunk(
                            id="mismatched-patient-fixture",
                            document_id=source_ids["pg-a"],
                            patient_id="pg-b",
                            page=1,
                            section="Lab",
                            start=0,
                            end=4,
                            content="test",
                            model=retriever.embeddings.identity,
                            embedding=[0.1] * VECTOR_SIZE,
                        )
                    )
                    db.flush()
            viewer = User(
                username="pg-viewer",
                password_hash="unused-test-fixture",
                role="clinician",
            )
            db.add(viewer)
            db.flush()
            db.add(Grant(user_id=viewer.id, patient_id="pg-a"))
            db.flush()
            assert require_patient(db, viewer, "pg-a").id == "pg-a"
            with pytest.raises(HTTPException) as denied:
                require_patient(db, viewer, "pg-b")
            assert denied.value.status_code == 404
            dense, sparse, hybrid = retriever.rankings(db, "pg-a", "Potassium")
            assert all(
                len(rank) == 1 and rank[0][0].patient_id == "pg-a"
                for rank in (dense, sparse, hybrid)
            )
            answer = retriever.answer(
                db, "pg-a", "What potassium was recorded?", 5, None, viewer.id
            )
            assert answer.status == "answered"
            assert {quote.document_id for quote in answer.citations} == {
                source_ids["pg-a"]
            }
            assert all(
                quote.snippet == "Lab: Potassium 4.2"[quote.start : quote.end]
                for quote in answer.citations
            )
        finally:
            retriever.close()
            db.rollback()
            engine.dispose()
