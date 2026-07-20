"""
Day 9: verdict assembly + citation enforcement. Takes a TriageResult from
the reasoning loop, validates that every [evidence: <id>] citation in the
verdict text points at an evidence record actually collected in that
session (PRD auditability: no unattributed claims), and persists the
evidence records + verdict in one transaction.

Citation-validation policy: an unknown citation is recorded on the stored
verdict (citation_check.unknown) and logged as a warning rather than
triggering a re-prompt — a corrective re-prompt would be a second LLM
synthesis pass per event, which the cost constraint forbids without
explicit sign-off (CLAUDE.md "Do not"). The stored flag makes the failure
visible/auditable instead of silent.
"""
from __future__ import annotations

import logging
import re
import uuid

from sqlalchemy.orm import Session

from beacon.llm.reasoning import TriageResult
from beacon.storage.models import Event, Verdict, evidence_record_from_dataclass

log = logging.getLogger("beacon.llm.verdict")

CITATION_PATTERN = re.compile(r"\[evidence:\s*([^\]]+?)\s*\]")


def extract_citations(verdict_text: str) -> list[str]:
    """All evidence IDs cited in the text, in order, deduplicated. A single
    bracket may cite several IDs comma-separated (observed live from
    Gemini: `[evidence: id1, id2, id3]`) — split those into individual
    IDs rather than treating the whole comma-joined string as one ID,
    which would falsely flag every multi-ID citation as unknown."""
    seen: dict[str, None] = {}
    for match in CITATION_PATTERN.finditer(verdict_text):
        for raw_id in match.group(1).split(","):
            evidence_id = raw_id.strip()
            if evidence_id:
                seen.setdefault(evidence_id)
    return list(seen)


def check_citations(result: TriageResult) -> dict:
    """Split the verdict's citations into ones that resolve to a collected
    record and ones that don't (hallucinated or mistyped IDs)."""
    known_ids = {record.evidence_id for _, record in result.evidence_records}
    cited = extract_citations(result.verdict_text)
    valid = [c for c in cited if c in known_ids]
    unknown = [c for c in cited if c not in known_ids]
    return {"valid": valid, "unknown": unknown, "uncited_claims_possible": not cited}


def persist_triage_result(
    session: Session,
    superevent: dict,
    result: TriageResult,
    supersedes_verdict_id: str | None = None,
) -> Verdict:
    """Store the event (if new), every evidence record gathered in the
    session, and the verdict. On re-evaluation pass the prior verdict's ID
    as `supersedes_verdict_id` — the old row is preserved and chained, per
    the re-evaluation requirement."""
    citation_check = check_citations(result)
    if citation_check["unknown"]:
        log.warning(
            "%s verdict cites unknown evidence IDs %s — stored and flagged",
            result.superevent_id,
            citation_check["unknown"],
        )

    if session.get(Event, result.superevent_id) is None:
        session.add(
            Event(
                superevent_id=result.superevent_id,
                source="GraceDB",
                t_0_gps=superevent["t_0"],
                category=superevent.get("category", "Production"),
                far=superevent.get("far"),
                raw_payload=superevent,
            )
        )

    for evidence_type, record in result.evidence_records:
        session.add(evidence_record_from_dataclass(record, evidence_type))

    verdict = Verdict(
        verdict_id=str(uuid.uuid4()),
        superevent_id=result.superevent_id,
        ranked_targets=[
            {
                "type": "narrative_v1",
                "text": result.verdict_text,
                "cited_evidence_ids": citation_check["valid"],
                "citation_check": citation_check,
                "session_stats": {
                    "tool_rounds": result.tool_rounds,
                    "input_tokens": result.total_input_tokens,
                    "output_tokens": result.total_output_tokens,
                    "stop_reason": result.stop_reason,
                },
            }
        ],
    )
    session.add(verdict)
    session.flush()

    if supersedes_verdict_id is not None:
        prior = session.get(Verdict, supersedes_verdict_id)
        if prior is not None:
            prior.superseded_by = verdict.verdict_id

    session.commit()
    return verdict
