"""
Day 5: engine/session setup. Reads DATABASE_URL from the environment
(.env, per convention — see CLAUDE.md); falls back to an in-memory SQLite
database if unset, purely so this module and its tests run without a
Postgres instance configured. Production must set DATABASE_URL to a real
postgresql+psycopg:// URL — the SQLite fallback is a dev convenience, not
a supported deployment target (see DAY4_5_CHECKLIST.md for why local
Postgres wasn't available to test against directly).
"""
from __future__ import annotations

import os

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from beacon.storage.models import Base

load_dotenv()

DEFAULT_SQLITE_URL = "sqlite:///:memory:"


def get_engine(database_url: str | None = None) -> Engine:
    url = database_url or os.environ.get("DATABASE_URL", DEFAULT_SQLITE_URL)
    if url == DEFAULT_SQLITE_URL:
        # A plain in-memory SQLite engine hands out a fresh, empty database
        # per connection — fine for a single script, but silently loses
        # everything across separate sessions/connections. StaticPool keeps
        # one connection alive for the engine's lifetime so the fallback
        # behaves like an actual (if non-persistent) database.
        return create_engine(
            url, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    return create_engine(url)


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def get_session(engine: Engine) -> Session:
    return Session(engine)
