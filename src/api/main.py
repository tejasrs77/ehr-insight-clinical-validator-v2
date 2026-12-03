"""Existing ASGI entry point for the authenticated clinical platform."""

from src.platform_v2.api import create_app

app = create_app()
