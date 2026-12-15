"""Same-origin interactive public demo backed by PostgreSQL, pgvector, and Groq."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_urlsafe

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url

from src.platform_v2.api import create_app
from src.platform_v2.db import make_engine, normalize_db_url
from src.platform_v2.settings import Settings


def _load_public_settings() -> Settings:
    origin = os.environ.get("RENDER_EXTERNAL_URL")
    env_settings = Settings()
    origins = list(env_settings.allowed_origins)
    if origin and origin not in origins:
        origins.append(origin)
    update = {
        "mode": "demo",
        "public_demo": True,
        "allowed_origins": origins,
        "legacy_enabled": False,
        "openai_enabled": False,
    }
    if "jwt_secret" not in env_settings.model_fields_set:
        update["jwt_secret"] = SecretStr(token_urlsafe(48))
    if (
        "secure_cookie" not in env_settings.model_fields_set
        and origin
        and origin.startswith("https://")
    ):
        update["secure_cookie"] = True
    return env_settings.model_copy(update=update)


def create_public_demo(
    static_directory: Path,
    settings: Settings | None = None,
    *,
    allow_sqlite_for_tests: bool = False,
):
    settings = settings or _load_public_settings()
    backend_name = make_url(normalize_db_url(settings.database_url)).get_backend_name()
    if backend_name != "postgresql" and not allow_sqlite_for_tests:
        raise RuntimeError(
            "Public demo requires PostgreSQL with pgvector. Set EHR_DATABASE_URL to a PostgreSQL instance."
        )

    engine = make_engine(settings.database_url)
    alembic = Config("alembic.ini")
    with engine.begin() as connection:
        if backend_name == "postgresql":
            connection.execute(text("SELECT pg_advisory_xact_lock(49281731)"))
        alembic.attributes["connection"] = connection
        command.upgrade(alembic, "head")

    app = create_app(settings, engine, public_demo=True)
    platform_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        try:
            async with platform_lifespan(application):
                yield
        finally:
            engine.dispose()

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
