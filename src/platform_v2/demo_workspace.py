"""Isolated per-visitor synthetic demo workspace provisioning and lifecycle cleanup."""

import hashlib
from datetime import timedelta
from secrets import token_urlsafe
from time import perf_counter
from uuid import uuid4

from sqlalchemy import delete, select

from .auth import hasher
from .db import (
    Audit,
    Chunk,
    Document,
    Grant,
    LoginSession,
    Patient,
    RefreshToken,
    User,
    Workflow,
    utcnow,
)
from .demo_fixtures import build_demo_charts
from .documents import extract, index_document
from .workflow import execute_workflow

DEMO_USER_PREFIX = "demo-ws-"
MAX_DEMO_CHARTS_PER_WORKSPACE = 20
MAX_DEMO_DOCS_PER_WORKSPACE = 40


def is_demo_workspace_user(user: User) -> bool:
    return bool(user and user.username.startswith(DEMO_USER_PREFIX))


def cleanup_expired_workspaces(db, ttl_hours: int = 24, limit: int = 3):
    cutoff = utcnow() - timedelta(hours=ttl_hours)
    candidates = list(
        db.scalars(
            select(User.id)
            .where(User.username.like(f"{DEMO_USER_PREFIX}%"))
            .limit(limit * 4)
        )
    )
    stale_users = []
    for uid in candidates:
        latest_exp = db.scalar(
            select(LoginSession.expires)
            .where(LoginSession.user_id == uid)
            .order_by(LoginSession.expires.desc())
            .limit(1)
        )
        if latest_exp is not None and latest_exp < cutoff:
            stale_users.append(uid)
            if len(stale_users) >= limit:
                break

    if not stale_users:
        return 0

    for uid in stale_users:
        patient_ids = list(
            db.scalars(select(Grant.patient_id).where(Grant.user_id == uid))
        )
        session_ids = list(
            db.scalars(select(LoginSession.id).where(LoginSession.user_id == uid))
        )
        if session_ids:
            db.execute(
                delete(RefreshToken).where(RefreshToken.session_id.in_(session_ids))
            )
            db.execute(delete(LoginSession).where(LoginSession.id.in_(session_ids)))
        db.execute(delete(Grant).where(Grant.user_id == uid))
        db.execute(delete(Audit).where(Audit.actor == uid))
        for pid in patient_ids:
            other_grants = db.scalar(
                select(Grant.user_id).where(Grant.patient_id == pid).limit(1)
            )
            if other_grants is None:
                db.execute(delete(Workflow).where(Workflow.patient_id == pid))
                db.execute(delete(Chunk).where(Chunk.patient_id == pid))
                db.execute(delete(Document).where(Document.patient_id == pid))
                db.execute(delete(Patient).where(Patient.id == pid))
        db.execute(delete(User).where(User.id == uid))
    return len(stale_users)


def provision_demo_workspace(db, retriever, settings) -> User:
    cleanup_expired_workspaces(db, settings.demo_workspace_ttl_hours)
    ws_id = uuid4().hex[:8]
    guest = User(
        username=f"{DEMO_USER_PREFIX}{ws_id}",
        password_hash=hasher.hash(token_urlsafe(24)),
        role="clinician",
    )
    db.add(guest)
    db.flush()

    charts = build_demo_charts(workspace_prefix=f"ws-{ws_id}")
    for chart in charts:
        patient_id = chart["id"]
        db.add(Patient(id=patient_id, label=chart["label"]))
        db.flush()
        db.add(Grant(user_id=guest.id, patient_id=patient_id))
        docs_by_name = {}
        for filename, content in chart["documents"]:
            raw = content.encode("utf-8")
            name, kind, pages, resources = extract(filename, raw, patient_id, settings)
            doc = Document(
                patient_id=patient_id,
                name=name,
                kind=kind,
                pages=pages,
                resources=resources,
                digest=hashlib.sha256(raw).hexdigest(),
                version=1,
            )
            db.add(doc)
            db.flush()
            index_document(db, doc, retriever.embeddings, settings)
            docs_by_name[name] = doc

        for wf in chart["workflows"]:
            doc = docs_by_name[wf["document_name"]]
            started = perf_counter()
            run = execute_workflow(db, retriever, settings, doc.id, patient_id)
            report = {
                **run["report"],
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            }
            status = run.get("status", "complete")
            reviews = []
            if wf["review"] is not None:
                decision = wf["review"]["decision"]
                status = decision
                report["review_status"] = decision
                reviews = [
                    {
                        "decision": decision,
                        "notes": wf["review"]["notes"],
                        "reviewer_id": guest.id,
                        "reviewed_at": utcnow().isoformat() + "Z",
                    }
                ]
            db.add(
                Workflow(
                    document_id=doc.id,
                    patient_id=patient_id,
                    request_key=wf["request_key"],
                    status=status,
                    report=report,
                    reviews=reviews,
                )
            )
    return guest
