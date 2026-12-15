import json
import os
from decimal import Decimal
from functools import lru_cache
from secrets import token_urlsafe
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EHR_", env_file=".env", extra="ignore", populate_by_name=True
    )

    database_url: str = "sqlite:///./ehr_demo.sqlite3"
    jwt_secret: SecretStr = Field(default_factory=lambda: SecretStr(token_urlsafe(48)))
    mode: Literal["demo", "restricted"] = "demo"
    allowed_origins: Annotated[list[str], NoDecode] = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]
    secure_cookie: bool = False
    max_upload_bytes: int = Field(default=8 * 1024 * 1024, ge=1024, le=32 * 1024 * 1024)
    max_pages: int = Field(default=25, ge=1, le=100)
    ocr_confidence: float = Field(default=70, ge=0, le=100)
    chunk_words: int = Field(default=160, ge=20, le=500)
    chunk_overlap: int = Field(default=30, ge=0, le=100)
    retrieval_candidates: int = Field(default=25, ge=5, le=100)
    min_lexical_overlap: float = Field(default=0.34, gt=0, le=1)
    embedding_model: str = "hash"
    embedding_revision: str = ""
    rerank_enabled: bool = True
    rerank_candidates: int = Field(default=25, ge=5, le=100)
    reranker_batch_size: int = Field(default=8, ge=1, le=32)
    reranker_model: str = ""
    openai_enabled: bool = False
    openai_model: str = "gpt-6-luna"
    openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENAI_API_KEY", "EHR_OPENAI_API_KEY"),
    )
    openai_budget_usd: Decimal = Field(
        default=Decimal("1"), ge=0, le=1, allow_inf_nan=False
    )
    openai_max_requests: int = Field(default=72, ge=1, le=72)
    openai_max_output_tokens: int = Field(default=128, ge=64, le=512)
    openai_timeout_seconds: float = Field(default=12, ge=1, le=30)
    openai_retries: int = Field(default=1, ge=0, le=2)
    groq_enabled: bool = False
    groq_model: str = "openai/gpt-oss-120b"
    groq_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("GROQ_API_KEY", "EHR_GROQ_API_KEY"),
    )
    groq_timeout_seconds: float = Field(default=15, ge=1, le=30)
    groq_retries: int = Field(default=1, ge=0, le=2)
    groq_max_output_tokens: int = Field(default=512, ge=64, le=2048)
    groq_max_requests_per_minute: int = Field(default=10, ge=1, le=60)
    groq_max_requests_per_session: int = Field(default=20, ge=1, le=200)
    groq_max_requests_per_ip_hour: int = Field(default=30, ge=1, le=500)
    groq_max_daily_requests: int = Field(default=90, ge=1, le=2000)
    public_demo: bool = False
    demo_workspace_ttl_hours: int = Field(default=24, ge=1, le=168)
    ollama_restricted_local: bool = False
    reranker_revision: str = ""
    ollama_model: str = ""
    ollama_host: Literal["127.0.0.1", "host.docker.internal"] = "127.0.0.1"
    ollama_port: int = Field(default=11434, ge=1024, le=65535)
    redis_url: str = ""
    evaluation_report: str = "evaluation/local/report.json"
    legacy_enabled: bool = False
    workflow_timeout_seconds: int = Field(default=90, ge=5, le=300)

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_allowed_origins(cls, value):
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                return json.loads(raw)
            return [item.strip() for item in raw.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def validate_configuration(self):
        if self.chunk_overlap >= self.chunk_words:
            raise ValueError("Chunk overlap must be smaller than the chunk size.")
        if "*" in self.allowed_origins:
            raise ValueError("Configure exact frontend origins.")
        if self.embedding_model != "hash" and not self.embedding_revision:
            raise ValueError("Pin the embedding model revision.")
        if self.reranker_model and not self.reranker_revision:
            raise ValueError("Pin the reranker model revision.")
        if self.mode == "restricted":
            if self.ollama_host != "127.0.0.1":
                raise ValueError("Restricted Ollama requires a loopback connection.")
            if (
                "jwt_secret" not in self.model_fields_set
                or len(self.jwt_secret.get_secret_value()) < 32
            ):
                raise ValueError(
                    "Set an explicit restricted-mode JWT secret of at least 32 characters."
                )
            if not self.secure_cookie:
                raise ValueError("Restricted mode requires secure cookies and HTTPS.")
            if self.openai_enabled or self.groq_enabled:
                raise ValueError(
                    "Hosted external LLM providers are available for synthetic demo mode only."
                )
            if self.embedding_model.startswith("ollama/"):
                raise ValueError(
                    "Use a process-local embedding model for restricted data."
                )
            if self.ollama_model and (
                not self.ollama_restricted_local
                or "cloud" in self.ollama_model.lower()
                or "/" in self.ollama_model
            ):
                raise ValueError(
                    "Restricted Ollama requires a cloud-disabled local daemon and a local model name."
                )
        if self.legacy_enabled and (
            self.mode != "restricted"
            or not self.database_url.startswith("postgresql+psycopg://")
        ):
            raise ValueError(
                "Legacy data requires restricted mode and an explicit psycopg PostgreSQL URL."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def configured_db_url() -> str:
    return os.environ.get("EHR_DATABASE_URL") or get_settings().database_url
