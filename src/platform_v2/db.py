import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

VECTOR_SIZE = 384


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id():
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "ehr_users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(24))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class LoginSession(Base):
    __tablename__ = "ehr_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("ehr_users.id"), index=True)
    expires: Mapped[datetime] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class RefreshToken(Base):
    __tablename__ = "ehr_refresh_tokens"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("ehr_sessions.id"), index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class Patient(Base):
    __tablename__ = "ehr_patients"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    label: Mapped[str] = mapped_column(String(100))
    legacy_subject_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Grant(Base):
    __tablename__ = "ehr_patient_grants"
    user_id: Mapped[str] = mapped_column(ForeignKey("ehr_users.id"), primary_key=True)
    patient_id: Mapped[str] = mapped_column(
        ForeignKey("ehr_patients.id"), primary_key=True
    )


class Document(Base):
    __tablename__ = "ehr_documents"
    __table_args__ = (
        UniqueConstraint("patient_id", "digest"),
        UniqueConstraint("patient_id", "name", "version"),
        UniqueConstraint("id", "patient_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    patient_id: Mapped[str] = mapped_column(ForeignKey("ehr_patients.id"), index=True)
    digest: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(16))
    version: Mapped[int] = mapped_column(Integer)
    pages: Mapped[list] = mapped_column(JSON)
    resources: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Chunk(Base):
    __tablename__ = "ehr_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "patient_id"],
            ["ehr_documents.id", "ehr_documents.patient_id"],
        ),
        Index("ix_ehr_chunk_scope", "patient_id", "model"),
    )
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(36))
    patient_id: Mapped[str] = mapped_column(String(64))
    page: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(100))
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    model: Mapped[str] = mapped_column(String(255))
    embedding: Mapped[list] = mapped_column(
        JSON().with_variant(VECTOR(VECTOR_SIZE), "postgresql")
    )


class Workflow(Base):
    __tablename__ = "ehr_workflows"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "patient_id"],
            ["ehr_documents.id", "ehr_documents.patient_id"],
        ),
        UniqueConstraint("patient_id", "request_key"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(String(36))
    patient_id: Mapped[str] = mapped_column(String(64), index=True)
    request_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(24), default="pending")
    report: Mapped[dict] = mapped_column(JSON, default=dict)
    reviews: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Audit(Base):
    __tablename__ = "ehr_audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str | None] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


def normalize_db_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def make_engine(url: str):
    url = normalize_db_url(url)
    if url.startswith("sqlite"):
        options = (
            {"poolclass": StaticPool}
            if url in {"sqlite://", "sqlite:///:memory:"}
            else {}
        )
        engine = create_engine(
            url, connect_args={"check_same_thread": False, "timeout": 10}, **options
        )

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        return engine
    database_url = make_url(url)
    connect_args = {}
    credential_file = os.getenv("EHR_DATABASE_PASSWORD_FILE")
    if (
        credential_file
        and database_url.get_backend_name() == "postgresql"
        and database_url.password is None
    ):
        credential = Path(credential_file).read_text(encoding="utf-8").rstrip("\r\n")
        if not credential:
            raise ValueError("The PostgreSQL credential file is empty.")
        connect_args["password"] = credential
    if (
        database_url.get_backend_name() == "postgresql"
        and database_url.host
        and "-pooler" in database_url.host
    ):
        connect_args["prepare_threshold"] = None
    return create_engine(
        database_url,
        connect_args=connect_args,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=5,
        pool_timeout=5,
    )


def sessions(engine):
    return sessionmaker(engine, expire_on_commit=False)
