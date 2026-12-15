"""Same-origin public demo with a fresh, synthetic-only database per process."""

import hashlib
import os
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from time import perf_counter

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.platform_v2.api import create_app
from src.platform_v2.auth import hasher
from src.platform_v2.db import (
    Document,
    Grant,
    Patient,
    User,
    Workflow,
    make_engine,
    sessions,
)
from src.platform_v2.demo_fixtures import DEMO
from src.platform_v2.documents import extract, index_document
from src.platform_v2.retrieval import Retriever
from src.platform_v2.settings import Settings
from src.platform_v2.workflow import execute_workflow


def seed(engine, settings):
    retriever = Retriever(settings)
    try:
        with sessions(engine).begin() as db:
            guest = User(
                username="Demo visitor",
                password_hash=hasher.hash(token_urlsafe(48)),
                role="clinician",
            )
            db.add(guest)
            db.flush()
            for patient_id, (filename, content, _) in DEMO.items():
                db.add(Patient(id=patient_id, label=f"Synthetic chart {patient_id}"))
                db.flush()
                db.add(Grant(user_id=guest.id, patient_id=patient_id))
                if patient_id == "demo-001":
                    content += "\n2025-06-01 Lab: Potassium | 4.7 | mmol/L"
                raw = content.encode()
                name, kind, pages, resources = extract(
                    filename, raw, patient_id, settings
                )
                document = Document(
                    patient_id=patient_id,
                    name=name,
                    kind=kind,
                    pages=pages,
                    resources=resources,
                    digest=hashlib.sha256(raw).hexdigest(),
                    version=1,
                )
                db.add(document)
                db.flush()
                index_document(db, document, retriever.embeddings, settings)
                if patient_id == "demo-001":
                    started = perf_counter()
                    run = execute_workflow(
                        db, retriever, settings, document.id, patient_id
                    )
                    report = {
                        **run["report"],
                        "duration_ms": round((perf_counter() - started) * 1000, 2),
                    }
                    db.add(
                        Workflow(
                            document_id=document.id,
                            patient_id=patient_id,
                            request_key="synthetic-pending",
                            status=run["status"],
                            report=report,
                        )
                    )
                    db.add(
                        Workflow(
                            document_id=document.id,
                            patient_id=patient_id,
                            request_key="synthetic-reviewed",
                            status="rejected",
                            report={**report, "review_status": "rejected"},
                            reviews=[
                                {
                                    "decision": "rejected",
                                    "notes": "Example review: both synthetic source values were retained because the discrepancy was unresolved.",
                                    "reviewer_id": "synthetic-review-example",
                                }
                            ],
                        )
                    )
            return guest.id
    finally:
        retriever.close()


def create_public_demo(static_directory: Path):
    database = TemporaryDirectory(prefix="ehr-synthetic-")
    database_path = (Path(database.name) / "demo.sqlite3").as_posix()
    origin = os.environ.get("RENDER_EXTERNAL_URL")
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{database_path}",
        mode="demo",
        jwt_secret=token_urlsafe(48),
        secure_cookie=True,
        allowed_origins=[origin] if origin else [],
        embedding_model="hash",
        reranker_model="",
        ollama_model="",
        openai_enabled=False,
        legacy_enabled=False,
        redis_url="",
    )
    engine = make_engine(settings.database_url)
    alembic = Config("alembic.ini")
    with engine.begin() as connection:
        alembic.attributes["connection"] = connection
        command.upgrade(alembic, "head")
    guest_id = seed(engine, settings)
    app = create_app(settings, engine, public_demo_user=guest_id)
    platform_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        try:
            async with platform_lifespan(application):
                yield
        finally:
            engine.dispose()
            database.cleanup()

    app.router.lifespan_context = lifespan

    app.mount(
        "/assets", StaticFiles(directory=static_directory / "assets"), name="assets"
    )

    @app.get("/{path:path}", include_in_schema=False)
    def workspace(path: str):
        if path.split("/")[0] in {"api", "docs", "redoc"} or "." in path:
            raise HTTPException(404, "Page not found.")
        return FileResponse(
            static_directory / "index.html",
            headers={
                "Content-Security-Policy": (
                    "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
                    "form-action 'self'; object-src 'none'"
                ),
                "Referrer-Policy": "no-referrer",
            },
        )

    return app


def factory():
    return create_public_demo(Path("frontend/dist"))
