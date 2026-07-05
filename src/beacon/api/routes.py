"""
Day 10-11: REST API. Read endpoints serve verdicts, event detail, and the
full evidence/verdict audit trail; POST /events/{id}/reevaluate runs a
fresh triage session (new verdict, prior one preserved and chained via
superseded_by — the re-evaluation acceptance criterion).

Everything requires a valid org-scoped API key; key provisioning requires
infra_admin. There is deliberately no endpoint that points, schedules, or
commands a telescope — hard product constraint (PRD §16), not an
oversight.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from beacon.api.auth import (
    AuthContext,
    create_api_key,
    get_db,
    require_api_key,
    require_role,
)
from beacon.llm.reasoning import triage_event
from beacon.llm.tools import TriageContext
from beacon.llm.verdict import persist_triage_result
from beacon.notify.notifier import notification_from_verdict, notify_new_verdict
from beacon.storage.models import Event, EvidenceRecord, Verdict
from dataclasses import replace

log = logging.getLogger("beacon.api")
router = APIRouter()


def _event_or_404(db: Session, superevent_id: str) -> Event:
    event = db.get(Event, superevent_id)
    if event is None:
        raise HTTPException(status_code=404, detail=f"unknown event {superevent_id!r}")
    return event


def _verdict_summary(v: Verdict) -> dict:
    return {
        "verdict_id": v.verdict_id,
        "superevent_id": v.superevent_id,
        "created_at": v.created_at.isoformat(),
        "superseded_by": v.superseded_by,
        "is_current": v.superseded_by is None,
    }


@router.get("/events")
def list_events(db: Session = Depends(get_db), auth: AuthContext = Depends(require_api_key)):
    events = db.scalars(select(Event).order_by(Event.ingested_at.desc())).all()
    return [
        {
            "superevent_id": e.superevent_id,
            "t_0_gps": e.t_0_gps,
            "far": e.far,
            "category": e.category,
            "ingested_at": e.ingested_at.isoformat(),
            "n_verdicts": len(e.verdicts),
        }
        for e in events
    ]


@router.get("/events/{superevent_id}")
def event_detail(
    superevent_id: str,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_api_key),
):
    event = _event_or_404(db, superevent_id)
    current = [v for v in event.verdicts if v.superseded_by is None]
    latest = max(current, key=lambda v: v.created_at, default=None)
    return {
        "superevent_id": event.superevent_id,
        "source": event.source,
        "t_0_gps": event.t_0_gps,
        "category": event.category,
        "far": event.far,
        "ingested_at": event.ingested_at.isoformat(),
        "n_evidence_records": len(event.evidence_records),
        "n_verdicts": len(event.verdicts),
        "current_verdict": (
            {**_verdict_summary(latest), "ranked_targets": latest.ranked_targets}
            if latest
            else None
        ),
    }


@router.get("/events/{superevent_id}/verdicts")
def verdict_history(
    superevent_id: str,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_api_key),
):
    """Full verdict audit history, newest first — superseded verdicts are
    preserved, never deleted."""
    event = _event_or_404(db, superevent_id)
    verdicts = sorted(event.verdicts, key=lambda v: v.created_at, reverse=True)
    return [{**_verdict_summary(v), "ranked_targets": v.ranked_targets} for v in verdicts]


@router.get("/events/{superevent_id}/evidence")
def evidence_history(
    superevent_id: str,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_api_key),
):
    """Every stored evidence record for the event — what verdict citations
    resolve against."""
    event = _event_or_404(db, superevent_id)
    return [
        {
            "evidence_id": r.evidence_id,
            "evidence_type": r.evidence_type,
            "created_at": r.created_at.isoformat(),
            "payload": r.payload,
        }
        for r in sorted(event.evidence_records, key=lambda r: r.created_at)
    ]


@router.get("/verdicts/{verdict_id}")
def verdict_detail(
    verdict_id: str,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_api_key),
):
    verdict = db.get(Verdict, verdict_id)
    if verdict is None:
        raise HTTPException(status_code=404, detail=f"unknown verdict {verdict_id!r}")
    cited_ids = [
        cid
        for entry in verdict.ranked_targets
        for cid in entry.get("cited_evidence_ids", [])
    ]
    cited_records = {
        r.evidence_id: {"evidence_type": r.evidence_type, "payload": r.payload}
        for r in db.scalars(
            select(EvidenceRecord).where(EvidenceRecord.evidence_id.in_(cited_ids))
        )
    }
    return {
        **_verdict_summary(verdict),
        "ranked_targets": verdict.ranked_targets,
        "cited_evidence": cited_records,
    }


@router.post("/events/{superevent_id}/reevaluate")
def reevaluate(
    superevent_id: str,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_api_key),
):
    """Manual re-evaluation (PRD FR-9): runs a brand-new triage session and
    stores a new verdict; the prior current verdict is preserved and
    chained via superseded_by. Synchronous for the MVP — enqueue via
    Celery once the worker exists."""
    event = _event_or_404(db, superevent_id)
    if not event.skymap_path:
        raise HTTPException(
            status_code=409,
            detail=f"event {superevent_id!r} has no stored skymap_path; cannot re-triage",
        )

    current = [v for v in event.verdicts if v.superseded_by is None]
    prior = max(current, key=lambda v: v.created_at, default=None)

    ctx = TriageContext(superevent=event.raw_payload, skymap_path=event.skymap_path)
    try:
        client = request.app.state.llm_client_factory()
        result = triage_event(ctx, client)
    except Exception as exc:  # explicit error state, never a silent failure
        log.exception("re-evaluation failed for %s", superevent_id)
        raise HTTPException(status_code=502, detail=f"triage session failed: {exc}") from exc

    verdict = persist_triage_result(
        db,
        event.raw_payload,
        result,
        supersedes_verdict_id=prior.verdict_id if prior else None,
    )

    # Verdict is persisted; a notification failure must not fail this
    # request (notify_new_verdict catches per-channel and reports status).
    notification = replace(notification_from_verdict(verdict), is_reevaluation=True)
    notify_status = notify_new_verdict(notification)

    return {
        **_verdict_summary(verdict),
        "supersedes": prior.verdict_id if prior else None,
        "session_stats": verdict.ranked_targets[0]["session_stats"],
        "notifications": notify_status,
    }


class ApiKeyRequest(BaseModel):
    org_name: str
    role: str  # "ops_user" | "infra_admin"


@router.post("/admin/api-keys", status_code=201)
def provision_api_key(
    body: ApiKeyRequest,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_role("infra_admin")),
):
    """Provision an org-scoped key. The raw key appears only in this
    response — store it; only its hash is retained server-side."""
    try:
        raw = create_api_key(db, org_name=body.org_name, role=body.role)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"api_key": raw, "org_name": body.org_name, "role": body.role}
