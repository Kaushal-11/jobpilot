"""FastAPI application factory. Run with:

jp_env\\Scripts\\python -m uvicorn app.main:app --app-dir backend --reload
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    answers,
    checks,
    contacts,
    cv,
    drafts,
    facts,
    files,
    filters,
    health,
    jobs,
    sources,
    stream,
    watchlist,
)
from app.config import get_settings
from app.db import get_session_factory
from app.services import notify
from app.watchlist.check import sync_yaml


def _sync_watchlist_yaml() -> None:
    """Add companies from data/watchlist.yaml that are not on the watchlist yet."""
    try:
        with get_session_factory()() as session:
            sync_yaml(session)
    except Exception:
        logging.getLogger("jobpilot").exception("Could not read data/watchlist.yaml")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    notify.install()
    _sync_watchlist_yaml()
    try:
        yield
    finally:
        notify.uninstall()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api = APIRouter(prefix="/api")
    for module in (
        health,
        jobs,
        answers,
        contacts,
        cv,
        drafts,
        files,
        filters,
        sources,
        stream,
        watchlist,
        checks,
        facts,
    ):
        api.include_router(module.router)
    app.include_router(api)
    return app


app = create_app()
