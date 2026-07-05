"""
Day 10: org-scoped API-key auth with role separation (PRD §NFR security:
per-org keys, ops_user vs infra_admin).

Keys are 43-char urlsafe random tokens shown once at creation; only their
SHA-256 hash is stored (see storage.models.ApiKey). Clients send the raw
key in the X-API-Key header. Roles form a strict hierarchy:
infra_admin > ops_user.
"""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.orm import Session

from beacon.storage.models import ApiKey

_ROLE_RANK = {"ops_user": 1, "infra_admin": 2}

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


@dataclass(frozen=True)
class AuthContext:
    org_name: str
    role: str


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


def generate_api_key() -> str:
    return secrets.token_urlsafe(32)


def create_api_key(session: Session, org_name: str, role: str) -> str:
    """Provision a key; returns the raw key (the only time it's visible)."""
    if role not in _ROLE_RANK:
        raise ValueError(f"unknown role {role!r}; options: {sorted(_ROLE_RANK)}")
    raw = generate_api_key()
    session.add(ApiKey(key_hash=hash_key(raw), org_name=org_name, role=role))
    session.commit()
    return raw


def _db_session(request: Request) -> Session:
    """One ORM session per request, from the engine the app was created
    with (see app.py) — dependency-injectable in tests."""
    return Session(request.app.state.engine)


def get_db(request: Request):
    session = _db_session(request)
    try:
        yield session
    finally:
        session.close()


def require_api_key(
    raw_key: str | None = Security(api_key_header),
    db: Session = Depends(get_db),
) -> AuthContext:
    if not raw_key:
        raise HTTPException(status_code=401, detail="missing X-API-Key header")
    record = db.scalar(select(ApiKey).where(ApiKey.key_hash == hash_key(raw_key)))
    if record is None or record.revoked_at is not None:
        raise HTTPException(status_code=401, detail="invalid or revoked API key")
    return AuthContext(org_name=record.org_name, role=record.role)


def require_role(minimum: str):
    """Dependency factory: require_role("infra_admin") gates admin routes."""

    def check(auth: AuthContext = Depends(require_api_key)) -> AuthContext:
        if _ROLE_RANK[auth.role] < _ROLE_RANK[minimum]:
            raise HTTPException(
                status_code=403, detail=f"requires role {minimum!r} (you are {auth.role!r})"
            )
        return auth

    return check
