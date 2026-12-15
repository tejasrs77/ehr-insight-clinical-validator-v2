import argparse
import hashlib
import os
import re
from getpass import getpass

from sqlalchemy import select

from src.platform_v2.auth import hasher
from src.platform_v2.db import Document, Grant, Patient, User, make_engine, sessions
from src.platform_v2.demo_fixtures import DEMO
from src.platform_v2.documents import extract, index_document
from src.platform_v2.retrieval import Embeddings
from src.platform_v2.settings import get_settings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--admin", default="demo-admin")
    parser.add_argument("--register-patient", action="append", default=[])
    parser.add_argument(
        "--password-from-env",
        action="store_true",
        help="Read EHR_E2E_PASSWORD for ephemeral synthetic testing.",
    )
    parser.add_argument(
        "--link-legacy",
        action="store_true",
        help="Associate canonical subject IDs with explicitly authorized legacy charts.",
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,80}", args.admin):
        parser.error("Use a valid administrator name.")
    if any(
        not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key) for key in args.register_patient
    ):
        parser.error("Use valid patient identifiers.")
    settings = get_settings()
    if args.link_legacy and (not settings.legacy_enabled or not args.register_patient):
        parser.error(
            "Enable restricted legacy mode and supply explicit authorized subject IDs."
        )
    if args.link_legacy and any(
        not key.isdecimal() or key != str(int(key)) or not 0 < int(key) <= 2**63 - 1
        for key in args.register_patient
    ):
        parser.error(
            "Legacy patient identifiers must be canonical positive numeric subject IDs."
        )
    if settings.mode == "restricted" and (
        args.admin == "demo-admin" or args.password_from_env
    ):
        parser.error("Supply an explicitly named restricted-mode administrator.")
    factory = sessions(make_engine(settings.database_url))
    with factory.begin() as db:
        user = db.scalar(select(User).where(User.username == args.admin.lower()))
        if not user:
            password = (
                os.getenv("EHR_E2E_PASSWORD", "")
                if args.password_from_env
                else getpass(f"Set a password for {args.admin}: ")
            )
            if not 12 <= len(password) <= 256:
                parser.error("Use a password of 12 to 256 characters.")
            user = User(
                username=args.admin.lower(),
                password_hash=hasher.hash(password),
                role="admin",
            )
            db.add(user)
            db.flush()
        if user.role != "admin" or not user.active:
            parser.error("The account must be an active administrator.")
        ids = args.register_patient
        if settings.mode == "demo" and not ids:
            ids = ["demo-001", "demo-002"]
        for key in ids:
            chart = db.get(Patient, key)
            if chart is None:
                chart = Patient(
                    id=key,
                    label=f"Chart {key}",
                    legacy_subject_id=int(key) if args.link_legacy else None,
                )
                db.add(chart)
                db.flush()
            elif args.link_legacy and chart.legacy_subject_id != int(key):
                parser.error(
                    "An existing unlinked chart cannot be converted into a restricted legacy chart."
                )
            if not db.get(Grant, (user.id, key)):
                db.add(Grant(user_id=user.id, patient_id=key))
        if settings.mode == "demo" and not args.register_patient:
            embeddings = Embeddings(settings)
            for patient, (name, content, _) in DEMO.items():
                raw = content.encode()
                digest = hashlib.sha256(raw).hexdigest()
                if db.scalar(
                    select(Document.id).where(
                        Document.patient_id == patient, Document.digest == digest
                    )
                ):
                    continue
                name, kind, pages, resources = extract(name, raw, patient, settings)
                doc = Document(
                    patient_id=patient,
                    digest=digest,
                    name=name,
                    kind=kind,
                    pages=pages,
                    resources=resources,
                    version=1,
                )
                db.add(doc)
                db.flush()
                index_document(db, doc, embeddings, settings)
    print(f"Seeded {len(ids)} chart grants for {args.admin}.")


if __name__ == "__main__":
    main()
