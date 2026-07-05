"""
Day 5: Postgres-backed storage for events, evidence, and verdicts — the
audit trail every verdict claim must trace back to (PRD §11/Auditability).

SQLAlchemy 2.0 typed ORM models targeting PostgreSQL in production. Uses
the generic `JSON` column type rather than Postgres-only `JSONB`
specifically so the same models also run against SQLite — see
DAY4_5_CHECKLIST.md for why (no local/Docker Postgres available in this
dev environment; verified here against in-memory SQLite instead). Swap to
`JSONB` once running against real Postgres, for indexing/containment
queries.
"""
from __future__ import annotations

import dataclasses
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Event(Base):
    """A single GW superevent (or, later, other alert types) as ingested
    from GraceDB — the root every piece of evidence and every verdict
    hangs off of."""

    __tablename__ = "events"

    superevent_id: Mapped[str] = mapped_column(String, primary_key=True)
    source: Mapped[str] = mapped_column(String, default="GraceDB")
    t_0_gps: Mapped[float] = mapped_column(Float)
    category: Mapped[str] = mapped_column(String)
    far: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_payload: Mapped[dict] = mapped_column(JSON)  # full GraceDB superevent record, as-is
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    evidence_records: Mapped[list["EvidenceRecord"]] = relationship(back_populates="event")
    verdicts: Mapped[list["Verdict"]] = relationship(back_populates="event")


class EvidenceRecord(Base):
    """One structured evidence record — a stored copy of a
    SkymapEvidence/GalaxyCandidate/VisibilityEvidence/CoincidenceEvidence
    dataclass instance from evidence/*.py, keyed by that dataclass's own
    `evidence_id` so a verdict's citations point at something concrete and
    retrievable (PRD §11/Auditability: every claim traces to a record)."""

    __tablename__ = "evidence_records"

    evidence_id: Mapped[str] = mapped_column(String, primary_key=True)
    superevent_id: Mapped[str] = mapped_column(ForeignKey("events.superevent_id"))
    evidence_type: Mapped[str] = mapped_column(String)  # "skymap" | "galaxy" | "visibility" | "coincidence"
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    event: Mapped["Event"] = relationship(back_populates="evidence_records")


class Verdict(Base):
    """A ranked, explained shortlist produced for an event. Re-evaluation
    never updates or deletes a prior verdict — it inserts a new row and
    chains `superseded_by` on the old one, per the requirement that
    re-evaluation preserves prior verdicts for audit purposes."""

    __tablename__ = "verdicts"

    verdict_id: Mapped[str] = mapped_column(
        String, primary_key=True, default=lambda: str(uuid.uuid4())
    )
    superevent_id: Mapped[str] = mapped_column(ForeignKey("events.superevent_id"))
    # [{rank, ra_deg, dec_deg, rationale, cited_evidence_ids: [...]}, ...]
    ranked_targets: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    superseded_by: Mapped[str | None] = mapped_column(String, nullable=True)

    event: Mapped["Event"] = relationship(back_populates="verdicts")


def _json_safe(value):
    """Recursively convert a dataclass (and any nested dataclasses, dicts,
    lists, sets/frozensets) into plain JSON-serializable structures.
    Needed because `dataclasses.asdict()` alone leaves non-dataclass
    containers like `CredibleRegion.pixels_by_level`'s frozenset values
    untouched, which a JSON column can't serialize."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _json_safe(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(v) for v in value]
    return value


def evidence_record_from_dataclass(instance, evidence_type: str) -> EvidenceRecord:
    """Build an EvidenceRecord row from any Day 2-4 evidence dataclass.
    Requires the instance to carry `evidence_id` and `superevent_id`
    fields, as all of SkymapEvidence/GalaxyCandidate/VisibilityEvidence/
    CoincidenceEvidence do."""
    return EvidenceRecord(
        evidence_id=instance.evidence_id,
        superevent_id=instance.superevent_id,
        evidence_type=evidence_type,
        payload=_json_safe(instance),
    )
