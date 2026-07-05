"""
Day 10: app factory. The engine and the LLM-client factory are injected so
tests can run against SQLite + a fake provider; production wiring reads
DATABASE_URL / LLM_PROVIDER from .env via the library defaults.

Run locally:
    PYTHONPATH=src uvicorn beacon.api.app:create_default_app --factory
"""
from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from sqlalchemy import Engine

from beacon.api.routes import router
from beacon.llm.client import LLMClient, get_client
from beacon.storage.db import get_engine, init_db


def create_app(engine: Engine, llm_client_factory: Callable[[], LLMClient]) -> FastAPI:
    app = FastAPI(
        title="Beacon",
        description=(
            "Agentic, explainable triage for multi-messenger astronomy "
            "alerts. Decision support only: Beacon never points, schedules, "
            "or commands a telescope."
        ),
        version="0.1.0",
    )
    app.state.engine = engine
    app.state.llm_client_factory = llm_client_factory
    app.include_router(router)
    return app


def create_default_app() -> FastAPI:
    engine = get_engine()
    init_db(engine)
    return create_app(engine, llm_client_factory=get_client)
