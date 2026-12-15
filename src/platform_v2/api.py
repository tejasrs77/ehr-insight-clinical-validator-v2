import hashlib
import json
import logging
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .auth import (
    COOKIE,
    RateLimit,
    audit,
    authenticate,
    hasher,
    issue,
    patient_scope,
    principal,
    require_patient,
    require_role,
    rotate,
    set_refresh,
)
from .bundled_samples import is_bundled_sample_bytes, list_samples, sample_payload
from .db import (
    Audit,
    Document,
    Grant,
    Patient,
    User,
    Workflow,
    make_engine,
    normalize_db_url,
    sessions,
    utcnow,
)
from .demo_workspace import (
    MAX_DEMO_CHARTS_PER_WORKSPACE,
    MAX_DEMO_DOCS_PER_WORKSPACE,
    is_demo_workspace_user,
    provision_demo_workspace,
)
from .documents import extract, index_document, name_and_kind
from .fhir import bundle
from .retrieval import Retriever, require_current_user_message
from .schemas import (
    Answer,
    ChatRequest,
    ClinicalQuery,
    Credentials,
    Decision,
    PatientCreate,
    PatientID,
    RunRequest,
    SampleUploadRequest,
    UserCreate,
)
from .settings import get_settings
from .workflow import execute_workflow

log = logging.getLogger("uvicorn.error")
ORDER = (
    "encounter",
    "diagnosis",
    "medication",
    "laboratory",
    "procedure",
    "allergy",
    "symptom",
    "demographic",
    "document",
    "validation",
)


def public_user(user):
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "demo_workspace": is_demo_workspace_user(user),
    }


def public_document(document, details=False):
    result = {
        name: getattr(document, name)
        for name in ("id", "patient_id", "name", "kind", "version", "created_at")
    }
    result.update(
        {
            "status": "ready",
            "page_count": len(document.pages),
            "review": any(p["review"] for p in document.pages),
        }
    )
    return {**result, "pages": document.pages} if details else result


def public_workflow(run, details=False):
    result = {
        name: getattr(run, name)
        for name in ("id", "document_id", "patient_id", "status", "created_at")
    }
    return (
        {**result, "report": run.report, "reviews": run.reviews} if details else result
    )


def create_app(settings=None, engine=None, *, public_demo=None):
    settings = settings or get_settings()
    is_public_demo = settings.public_demo if public_demo is None else bool(public_demo)
    engine = engine or make_engine(settings.database_url)
    factory = sessions(engine)
    retriever = Retriever(settings)
    login_limit = RateLimit(8)
    demo_limit = RateLimit(6, window=300)
    demo_hourly_limit = RateLimit(15, window=3600)
    work_limit = RateLimit(30)

    def client_ip(request: Request) -> str:
        for header in ("cf-connecting-ip", "true-client-ip"):
            value = request.headers.get(header, "").strip()
            if value:
                return value
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            parts = [part.strip() for part in forwarded.split(",") if part.strip()]
            if len(parts) >= 2:
                return parts[-2]
            if parts:
                return parts[0]
        return request.client.host if request.client else "unknown"

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            retriever.close()

    app = FastAPI(
        title="EHR Insight & Clinical Validator",
        version="2.0.0",
        lifespan=lifespan,
        docs_url=None if is_public_demo else "/docs",
        redoc_url=None if is_public_demo else "/redoc",
        openapi_url=None if is_public_demo else "/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def request_context(request, next_handler):
        request.state.request_id = str(uuid4())
        started = perf_counter()
        try:
            if request.method == "POST" and request.url.path.startswith("/api/"):
                size = request.headers.get("content-length")
                maximum = (
                    settings.max_upload_bytes + 65536
                    if request.url.path.endswith("/documents")
                    else 256000
                )
                if not size or not size.isdecimal():
                    response = JSONResponse(
                        {"detail": "Content-Length is required."}, status_code=411
                    )
                elif len(size) > 12 or int(size) > maximum:
                    response = JSONResponse(
                        {"detail": "Request exceeds the size limit."}, status_code=413
                    )
                else:
                    response = await next_handler(request)
            else:
                response = await next_handler(request)
        except Exception as error:
            log.error(
                "request_failed request_id=%s type=%s",
                request.state.request_id,
                type(error).__name__,
            )
            response = JSONResponse(
                {"detail": "The request could not be completed."}, status_code=500
            )
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        log.info(
            "request request_id=%s status=%s latency_ms=%.2f",
            request.state.request_id,
            response.status_code,
            (perf_counter() - started) * 1000,
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, error):
        return JSONResponse(
            {
                "detail": "Invalid request.",
                "fields": [
                    {
                        "path": ".".join(str(part) for part in item["loc"]),
                        "type": item["type"],
                    }
                    for item in error.errors()
                ],
            },
            status_code=422,
        )

    def db_session():
        with factory() as db:
            yield db

    def identity(
        authorization: str | None = Header(default=None), db=Depends(db_session)
    ):
        return principal(db, settings, authorization)

    def active_user(current=Depends(identity)):
        return current[0]

    def audit_write(db, request, user, action, target=None):
        audit(db, request, user.id, action, target)
        db.commit()

    def guarded_origin(request):
        origin = request.headers.get("origin")
        if (
            origin
            and origin not in settings.allowed_origins
            and origin != str(request.base_url).rstrip("/")
        ):
            raise HTTPException(403, "Unexpected browser origin.")

    def find_document(db, patient_id, document_id):
        query = select(Document).where(
            Document.id == document_id, Document.patient_id == patient_id
        )
        item = db.scalar(query)
        if item is None:
            raise HTTPException(404, "Document not found.")
        return item

    def find_workflow(db, patient_id, workflow_id):
        run = db.scalar(
            select(Workflow).where(
                Workflow.id == workflow_id, Workflow.patient_id == patient_id
            )
        )
        if run is None:
            raise HTTPException(404, "Validation run not found.")
        return run

    def active_answering_label():
        if settings.openai_enabled and settings.openai_api_key:
            return "openai_synthetic"
        if settings.groq_enabled and settings.groq_api_key:
            return f"groq ({settings.groq_model})"
        if settings.ollama_model:
            return f"ollama ({settings.ollama_model})"
        return "extractive"

    def save_extracted_document(db, request, user, patient_id, filename, raw):
        digest = hashlib.sha256(raw).hexdigest()
        same = select(Document).where(
            Document.patient_id == patient_id, Document.digest == digest
        )
        existing = db.scalar(same)
        if existing:
            return {**public_document(existing), "duplicate": True}
        if is_demo_workspace_user(user):
            doc_count = db.scalar(
                select(func.count(Document.id))
                .join(Grant, Grant.patient_id == Document.patient_id)
                .where(Grant.user_id == user.id)
            )
            if (doc_count or 0) >= MAX_DEMO_DOCS_PER_WORKSPACE:
                raise HTTPException(
                    429,
                    "Demo workspace document limit reached. Sign out to start a fresh workspace.",
                )
        name, kind, pages, resources = extract(filename, raw, patient_id, settings)
        version = (
            db.scalar(
                select(func.max(Document.version)).where(
                    Document.patient_id == patient_id, Document.name == name
                )
            )
            or 0
        )
        document = Document(
            patient_id=patient_id,
            name=name,
            kind=kind,
            pages=pages,
            resources=resources,
            digest=digest,
            version=version + 1,
        )
        db.add(document)
        try:
            db.flush()
            index_document(db, document, retriever.embeddings, settings)
            audit_write(db, request, user, "upload_document", document.id)
        except IntegrityError:
            db.rollback()
            existing = db.scalar(same)
            if existing:
                return {**public_document(existing), "duplicate": True}
            raise HTTPException(
                409, "Document version changed during upload. Retry the upload."
            ) from None
        return {**public_document(document), "duplicate": False}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        try:
            with engine.connect() as db:
                revision = db.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one_or_none()
                if revision != "0001_platform":
                    raise HTTPException(503, "Database migration required.")
                if engine.dialect.name == "postgresql":
                    has_vector = db.execute(
                        text(
                            "SELECT extname FROM pg_extension WHERE extname = 'vector'"
                        )
                    ).scalar_one_or_none()
                    if has_vector != "vector":
                        raise HTTPException(503, "pgvector extension required.")
        except SQLAlchemyError:
            raise HTTPException(503, "Database unavailable.") from None
        return {"status": "ready"}

    @app.get("/api/v1/auth/mode")
    def auth_mode():
        return {
            "public_demo": is_public_demo,
            "answering": active_answering_label(),
        }

    @app.post("/api/v1/auth/login")
    def login(
        payload: Credentials,
        request: Request,
        response: Response,
        db=Depends(db_session),
    ):
        guarded_origin(request)
        login_limit.check(
            ("login", request.client.host if request.client else "unknown")
        )
        try:
            user = authenticate(db, payload.username, payload.password)
        except HTTPException:
            audit(db, request, None, "login_denied")
            db.commit()
            raise
        token, raw = issue(db, settings, user)
        audit_write(db, request, user, "login")
        set_refresh(response, settings, raw)
        return {"access_token": token, "user": public_user(user)}

    if is_public_demo:

        @app.post("/api/v1/auth/demo")
        def demo_login(request: Request, response: Response, db=Depends(db_session)):
            guarded_origin(request)
            ip = client_ip(request)
            demo_limit.check(("demo", ip))
            demo_hourly_limit.check(("demo-hour", ip))
            guest = provision_demo_workspace(db, retriever, settings)
            token, raw = issue(db, settings, guest)
            audit_write(db, request, guest, "demo_login")
            set_refresh(response, settings, raw)
            return {"access_token": token, "user": public_user(guest)}

        @app.get("/api/v1/demo/samples")
        def demo_samples(user=Depends(active_user)):
            return {"samples": list_samples()}

        @app.get("/api/v1/demo/samples/{sample_id}")
        def download_demo_sample(
            sample_id: str,
            patient_id: PatientID,
            user=Depends(active_user),
            db=Depends(db_session),
        ):
            require_patient(db, user, patient_id)
            try:
                filename, mime, content = sample_payload(sample_id, patient_id)
            except KeyError:
                raise HTTPException(
                    404, "Bundled synthetic sample not found."
                ) from None
            return Response(
                content=content,
                media_type=mime,
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )

        @app.post("/api/v1/patients/{patient_id}/documents/sample", status_code=201)
        def upload_bundled_sample(
            patient_id: PatientID,
            payload: SampleUploadRequest,
            request: Request,
            user=Depends(active_user),
            db=Depends(db_session),
        ):
            require_patient(db, user, patient_id)
            work_limit.check(user.id)
            try:
                filename, _, raw = sample_payload(payload.sample_id, patient_id)
            except KeyError:
                raise HTTPException(
                    404, "Bundled synthetic sample not found."
                ) from None
            try:
                return save_extracted_document(
                    db, request, user, patient_id, filename, raw
                )
            except ValueError as error:
                raise HTTPException(422, str(error)) from None

    @app.post("/api/v1/auth/refresh")
    def refresh(request: Request, response: Response, db=Depends(db_session)):
        guarded_origin(request)
        login_limit.check(
            ("refresh", request.client.host if request.client else "unknown")
        )
        user, (token, raw) = rotate(db, settings, request.cookies.get(COOKIE))
        audit_write(db, request, user, "refresh")
        set_refresh(response, settings, raw)
        return {"access_token": token, "user": public_user(user)}

    @app.post("/api/v1/auth/logout")
    def logout(
        request: Request,
        response: Response,
        current=Depends(identity),
        db=Depends(db_session),
    ):
        guarded_origin(request)
        user, session = current
        session.revoked = True
        audit_write(db, request, user, "logout")
        response.delete_cookie(
            COOKIE,
            path="/api/v1/auth",
            secure=settings.secure_cookie,
            httponly=True,
            samesite="strict",
        )
        return {"status": "signed_out"}

    @app.get("/api/v1/me")
    def me(user=Depends(active_user)):
        return public_user(user)

    @app.post("/api/v1/users", status_code=201)
    def create_user(
        payload: UserCreate,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_role(user, "admin")
        account = User(
            username=payload.username.lower(),
            password_hash=hasher.hash(payload.password),
            role=payload.role,
        )
        db.add(account)
        try:
            db.flush()
            audit_write(db, request, user, "create_user", account.id)
        except IntegrityError:
            raise HTTPException(409, "Username already exists.") from None
        return public_user(account)

    @app.put("/api/v1/patients/{patient_id}/grants/{user_id}")
    def grant_patient(
        patient_id: PatientID,
        user_id: str,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_role(user, "admin")
        require_patient(db, user, patient_id)
        account = db.get(User, user_id)
        if not account or account.role not in {"admin", "clinician"}:
            raise HTTPException(404, "Eligible user not found.")
        if not db.get(Grant, (user_id, patient_id)):
            db.add(Grant(user_id=user_id, patient_id=patient_id))
            try:
                audit_write(db, request, user, "grant_patient", patient_id)
            except IntegrityError:
                db.rollback()
                if not db.get(Grant, (user_id, patient_id)):
                    raise
        return {"status": "granted"}

    @app.get("/api/v1/patients")
    def patients(request: Request, user=Depends(active_user), db=Depends(db_session)):
        require_role(user, "admin", "clinician")
        rows = list(db.scalars(patient_scope(user).order_by(Patient.id).limit(500)))
        audit_write(db, request, user, "list_patients")
        return {
            "patients": [item.id for item in rows],
            "records": [{"id": item.id, "label": item.label} for item in rows],
        }

    @app.post("/api/v1/patients", status_code=201)
    def create_patient(
        payload: PatientCreate,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_role(user, "admin", "clinician")
        target_id = payload.id
        if is_demo_workspace_user(user):
            count = db.scalar(
                select(func.count(Grant.patient_id)).where(Grant.user_id == user.id)
            )
            if (count or 0) >= MAX_DEMO_CHARTS_PER_WORKSPACE:
                raise HTTPException(
                    429,
                    "Demo workspace chart limit reached. Sign out to start a fresh workspace.",
                )
            ws_prefix = user.username.removeprefix("demo-")
            if not target_id.startswith(ws_prefix + "-"):
                scoped = f"{ws_prefix}-{target_id}"
                target_id = scoped[:64]
        db.add(Patient(id=target_id, label=payload.label))
        try:
            db.flush()
            db.add(Grant(user_id=user.id, patient_id=target_id))
            audit_write(db, request, user, "create_patient", target_id)
        except IntegrityError:
            raise HTTPException(409, "Patient identifier unavailable.") from None
        return {"id": target_id, "label": payload.label}

    @app.get("/api/v1/patients/{patient_id}")
    def patient(
        patient_id: PatientID,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        item = require_patient(db, user, patient_id)
        audit_write(db, request, user, "read_patient", patient_id)
        return {"id": item.id, "label": item.label}

    @app.post("/api/v1/patients/{patient_id}/documents", status_code=201)
    def upload(
        patient_id: PatientID,
        request: Request,
        file: UploadFile = File(...),
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, patient_id)
        work_limit.check(user.id)
        try:
            name, _ = name_and_kind(file.filename)
            raw = file.file.read(settings.max_upload_bytes + 1)
            if len(raw) > settings.max_upload_bytes:
                raise HTTPException(413, "Upload exceeds the file size limit.")
            if (
                is_public_demo or is_demo_workspace_user(user)
            ) and not is_bundled_sample_bytes(raw, patient_id):
                raise HTTPException(
                    422,
                    "Public demo accepts bundled synthetic sample documents only to prevent uploading real clinical data.",
                )
            return save_extracted_document(db, request, user, patient_id, name, raw)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        finally:
            file.file.close()

    @app.get("/api/v1/patients/{patient_id}/documents")
    def documents(
        patient_id: PatientID,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, patient_id)
        items = db.scalars(
            select(Document)
            .where(Document.patient_id == patient_id)
            .order_by(Document.created_at.desc())
            .limit(200)
        ).all()
        audit_write(db, request, user, "list_documents", patient_id)
        return [public_document(item) for item in items]

    @app.get("/api/v1/patients/{patient_id}/documents/{document_id}")
    def document(
        patient_id: PatientID,
        document_id: str,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, patient_id)
        item = find_document(db, patient_id, document_id)
        audit_write(db, request, user, "read_document", item.id)
        return public_document(item, details=True)

    @app.get("/api/v1/patients/{patient_id}/documents/{document_id}/fhir")
    def export_fhir(
        patient_id: PatientID,
        document_id: str,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, patient_id)
        item = find_document(db, patient_id, document_id)
        if not item.resources:
            raise HTTPException(404, "Document has no FHIR resources.")
        result = bundle(item.resources)
        audit_write(db, request, user, "export_fhir", item.id)
        return JSONResponse(result, media_type="application/fhir+json")

    @app.post("/api/v1/chat", response_model=Answer)
    def chat(
        payload: ChatRequest,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, payload.patient_id)
        work_limit.check(user.id)
        question = require_current_user_message(payload.messages)
        result = retriever.answer(
            db,
            payload.patient_id,
            question,
            payload.top_k,
            payload.section,
            user.id,
            client_ip(request),
        )
        audit_write(db, request, user, "query_chart", payload.patient_id)
        log.info(
            "retrieval request_id=%s model=%s status=%s mode=%s citations=%s",
            request.state.request_id,
            retriever.embeddings.identity,
            result.status,
            result.mode,
            len(result.citations),
        )
        return result

    @app.post("/api/v1/clinical-query", response_model=Answer)
    def clinical_query(
        payload: ClinicalQuery,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, payload.patient_id)
        work_limit.check(user.id)
        result = retriever.answer(
            db,
            payload.patient_id,
            payload.prompt,
            5,
            None,
            user.id,
            client_ip(request),
        )
        audit_write(db, request, user, "query_chart", payload.patient_id)
        return result

    @app.post("/api/v1/patients/{patient_id}/workflows", status_code=201)
    def run_workflow(
        patient_id: PatientID,
        payload: RunRequest,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, patient_id)
        work_limit.check(user.id)
        query = select(Workflow).where(
            Workflow.patient_id == patient_id,
            Workflow.request_key == payload.request_key,
        )
        previous = db.scalar(query)
        if previous:
            if previous.document_id != payload.document_id:
                raise HTTPException(
                    409, "Request key already belongs to another document."
                )
            return public_workflow(previous, details=True)
        find_document(db, patient_id, payload.document_id)
        started = perf_counter()
        try:
            result = execute_workflow(
                db, retriever, settings, payload.document_id, patient_id
            )
        except TimeoutError:
            raise HTTPException(
                503, "Validation timed out. Retry with the same request key."
            ) from None
        run = Workflow(
            document_id=payload.document_id,
            patient_id=patient_id,
            request_key=payload.request_key,
            status=result.get("status", "complete"),
            report={
                **result["report"],
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            },
        )
        db.add(run)
        try:
            db.flush()
            audit_write(db, request, user, "validate_document", run.id)
        except IntegrityError:
            db.rollback()
            previous = db.scalar(query)
            if previous and previous.document_id == payload.document_id:
                return public_workflow(previous, details=True)
            raise HTTPException(409, "Request key already used.") from None
        log.info(
            "workflow request_id=%s workflow_id=%s status=%s duration_ms=%.2f",
            request.state.request_id,
            run.id,
            run.status,
            run.report["duration_ms"],
        )
        return public_workflow(run, details=True)

    @app.get("/api/v1/workflows")
    def workflows(
        request: Request,
        patient_id: PatientID | None = None,
        pending_only: bool = False,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_role(user, "admin", "clinician")
        query = (
            select(Workflow)
            .join(Grant, Grant.patient_id == Workflow.patient_id)
            .where(Grant.user_id == user.id)
        )
        if patient_id:
            require_patient(db, user, patient_id)
            query = query.where(Workflow.patient_id == patient_id)
        if pending_only:
            query = query.where(Workflow.status == "pending_review")
        results = db.scalars(
            query.order_by(Workflow.created_at.desc()).limit(200)
        ).all()
        audit_write(db, request, user, "list_workflows", patient_id)
        return [public_workflow(item) for item in results]

    @app.get("/api/v1/patients/{patient_id}/workflows/{workflow_id}")
    def workflow(
        patient_id: PatientID,
        workflow_id: str,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, patient_id)
        run = find_workflow(db, patient_id, workflow_id)
        audit_write(db, request, user, "read_validation", run.id)
        return public_workflow(run, details=True)

    @app.post("/api/v1/patients/{patient_id}/workflows/{workflow_id}/review")
    def review(
        patient_id: PatientID,
        workflow_id: str,
        payload: Decision,
        request: Request,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, patient_id)
        run = find_workflow(db, patient_id, workflow_id)
        history = [
            *run.reviews,
            {
                "decision": payload.decision,
                "notes": payload.notes,
                "reviewer_id": user.id,
                "reviewed_at": utcnow().isoformat() + "Z",
            },
        ]
        result = db.execute(
            update(Workflow)
            .where(Workflow.id == run.id, Workflow.status == "pending_review")
            .values(
                reviews=history,
                status=payload.decision,
                report={**run.report, "review_status": payload.decision},
            )
        )
        if result.rowcount != 1:
            raise HTTPException(409, "This validation is no longer pending review.")
        audit_write(db, request, user, "review_validation", run.id)
        db.refresh(run)
        return public_workflow(run, details=True)

    @app.get("/api/v1/patients/{patient_id}/timeline")
    def timeline(
        patient_id: PatientID,
        request: Request,
        kind: str | None = None,
        after: str | None = None,
        before: str | None = None,
        user=Depends(active_user),
        db=Depends(db_session),
    ):
        require_patient(db, user, patient_id)
        if kind and kind not in ORDER:
            raise HTTPException(422, "Unknown event kind.")
        try:
            after = date.fromisoformat(after).isoformat() if after else None
            before = date.fromisoformat(before).isoformat() if before else None
        except ValueError:
            raise HTTPException(422, "Use ISO calendar dates.") from None
        if after and before and after > before:
            raise HTTPException(422, "Start date must precede end date.")
        docs = db.scalars(
            select(Document).where(Document.patient_id == patient_id)
        ).all()
        latest = {}
        for run in db.scalars(
            select(Workflow)
            .where(Workflow.patient_id == patient_id)
            .order_by(Workflow.created_at.desc())
        ):
            latest.setdefault(run.document_id, run)
        items = [
            {
                "kind": "document",
                "date": d.created_at.date().isoformat(),
                "label": d.name,
                "document_id": d.id,
            }
            for d in docs
        ]
        for run in latest.values():
            items.extend(
                {
                    "kind": e["kind"],
                    "date": e["recorded_on"],
                    "label": e["name"],
                    "document_id": run.document_id,
                    "citation_id": e["citation_id"],
                }
                for e in run.report["entities"]
            )
            items.extend(
                {
                    "kind": "validation",
                    "date": run.created_at.date().isoformat(),
                    "label": f["message"],
                    "document_id": run.document_id,
                    "workflow_id": run.id,
                }
                for f in run.report["findings"]
            )
        filtered = [
            e
            for e in items
            if (not kind or e["kind"] == kind)
            and (not after or (e["date"] and after <= e["date"]))
            and (not before or (e["date"] and e["date"] <= before))
        ]
        audit_write(db, request, user, "read_timeline", patient_id)
        return sorted(
            filtered, key=lambda e: (e["date"] or "", e["label"]), reverse=True
        )[:500]

    @app.get("/api/v1/audit")
    def audit_log(user=Depends(active_user), db=Depends(db_session)):
        if is_demo_workspace_user(user):
            query = select(Audit).where(Audit.actor == user.id)
        else:
            require_role(user, "admin", "auditor")
            query = select(Audit)
        return [
            {
                "id": row.id,
                "actor": row.actor,
                "action": row.action,
                "request_id": row.request_id,
                "created_at": row.created_at,
            }
            for row in db.scalars(query.order_by(Audit.id.desc()).limit(200))
        ]

    @app.get("/api/v1/evaluation")
    def evaluation(user=Depends(active_user)):
        if not is_demo_workspace_user(user):
            require_role(user, "admin", "auditor")
        try:
            report = json.loads(
                Path(settings.evaluation_report).read_text(encoding="utf-8")
            )
        except FileNotFoundError:
            return {"status": "unavailable"}
        return {"status": "available", "report": report}

    @app.get("/api/v1/config")
    def configuration(user=Depends(active_user)):
        return {
            "mode": "interactive synthetic demo" if is_public_demo else settings.mode,
            "database": make_url(
                normalize_db_url(settings.database_url)
            ).get_backend_name(),
            "embedding_model": retriever.embeddings.identity,
            "reranking": settings.reranker_model or "lexical",
            "answering": active_answering_label(),
            "max_upload_bytes": settings.max_upload_bytes,
            "max_pages": settings.max_pages,
        }

    return app
