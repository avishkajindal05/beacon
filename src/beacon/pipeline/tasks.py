"""
Autonomous triage pipeline (V2): turn a live `igwn.gwalert` notice into a
stored, cited verdict + notifications with no human in the loop. This is the
wiring the Day 1 `gcn_listener` TODO anticipated
(`from beacon.pipeline.tasks import triage_event`).

It runs the exact same single-session reasoning loop as the API's
re-evaluation endpoint, through `get_client()` (Gemini primary — Anthropic
pinned, see CLAUDE.md). One triage session is synchronous per call today (no
Celery/broker in this environment); the listener dispatches each alert to a
small thread pool so the Kafka consumer keeps polling while a session runs.
Migrating to Celery later means turning `triage_alert` into a task and
calling `.delay()` on it — the persist/notify semantics don't change.

Quota note: each triage session is ~8 LLM calls. On Gemini's free tier
(~20 requests/day, see CLAUDE.md Known Gotchas) that's roughly two alerts
per day before a 429. `BEACON_AUTO_TRIAGE=0` disables auto-triage so the
listener just logs — useful when you want to watch the stream without
spending quota.
"""
from __future__ import annotations

import base64
import binascii
import logging
from pathlib import Path

from astropy.time import Time

from beacon.llm.client import get_client
from beacon.llm.reasoning import triage_event
from beacon.llm.tools import TriageContext
from beacon.llm.verdict import persist_triage_result
from beacon.notify.notifier import notification_from_verdict, notify_new_verdict
from beacon.storage.db import get_session
from beacon.storage.models import Event

log = logging.getLogger("beacon.pipeline")

DEFAULT_SKYMAP_DIR = Path(__file__).resolve().parents[3] / "fixtures" / "_live"


def alert_to_superevent(record: dict) -> dict:
    """Normalize an igwn.gwalert JSON notice into the superevent-shaped dict
    the storage/reasoning/coincidence layers already expect (same keys as a
    GraceDB superevent.json), so nothing downstream needs an alert-specific
    code path."""
    event = record.get("event") or {}

    t_iso = event.get("time")
    t_0 = float(Time(t_iso, scale="utc").gps) if t_iso else None

    # LVK embeds its own external-trigger coincidence result in
    # `external_coinc` when there is one (same information GraceDB stores in
    # em_type/time_coinc_far/space_coinc_far — see Day 4). Map best-effort;
    # leave null when absent, exactly as the fixture records do.
    ext = record.get("external_coinc") or {}
    labels = [record.get("alert_type", "UNKNOWN")]
    if event.get("significant"):
        labels.append("SIGNIFICANT")
    if event.get("group"):
        labels.append(event["group"])

    return {
        "superevent_id": record["superevent_id"],
        "gw_id": record.get("superevent_id"),
        "category": "Production",
        "t_0": t_0,
        "t_start": t_0,
        "t_end": t_0,
        "far": event.get("far"),
        "em_type": ext.get("observatory"),
        "time_coinc_far": ext.get("time_coincidence_far"),
        "space_coinc_far": ext.get("time_sky_position_coincidence_far"),
        "labels": labels,
        "alert_type": record.get("alert_type"),
        "preferred_event_data": {
            "group": event.get("group"),
            "pipeline": event.get("pipeline"),
            "search": event.get("search"),
            "instruments": ",".join(event.get("instruments", []))
            if isinstance(event.get("instruments"), list)
            else event.get("instruments"),
        },
        "source_note": "reconstructed from a live igwn.gwalert notice, not a GraceDB dump",
    }


def extract_skymap(record: dict, dest_dir: Path, superevent_id: str) -> Path | None:
    """Decode the base64 multi-order FITS skymap embedded in an igwn.gwalert
    notice (`event.skymap`) and write it to disk so parse_skymap (and later
    re-evaluation, which needs Event.skymap_path) can read it. Returns None
    when the alert carries no skymap — some early PRELIMINARY notices don't
    yet have one, which is a real state, not an error."""
    event = record.get("event") or {}
    encoded = event.get("skymap")
    if not encoded:
        return None
    try:
        raw = base64.b64decode(encoded)
    except (binascii.Error, ValueError) as exc:
        log.warning("skymap in alert %s is not valid base64: %s", superevent_id, exc)
        return None

    dest_dir.mkdir(parents=True, exist_ok=True)
    # astropy auto-detects gzip by magic number, so a single extension is fine
    # whether LVK sent the FITS raw or gzipped.
    path = dest_dir / f"{superevent_id}.multiorder.fits"
    path.write_bytes(raw)
    return path


def triage_alert(
    record: dict,
    *,
    engine,
    llm_client_factory=get_client,
    skymap_dir: Path = DEFAULT_SKYMAP_DIR,
    notify: bool = True,
) -> str | None:
    """Full autonomous flow for one alert: normalize → extract skymap →
    reasoning session → persist verdict + evidence → notify. Returns the new
    verdict_id, or None if the alert was a retraction / had no skymap.

    Never raises for an expected no-op (retraction, missing skymap); those
    return None. A genuine failure mid-session propagates so the caller
    (the listener's worker wrapper) logs it — a crash is better than a
    silently dropped verdict (same principle as the reasoning loop)."""
    superevent_id = record.get("superevent_id", "")
    if record.get("alert_type") == "RETRACTION":
        log.info("%s RETRACTED — no triage", superevent_id)
        return None

    skymap_path = extract_skymap(record, skymap_dir, superevent_id)
    if skymap_path is None:
        log.warning("alert %s has no skymap — cannot triage yet", superevent_id)
        return None

    superevent = alert_to_superevent(record)
    ctx = TriageContext(superevent=superevent, skymap_path=skymap_path)

    log.info("autonomous triage starting for %s", superevent_id)
    result = triage_event(ctx, llm_client_factory())

    with get_session(engine) as session:
        verdict = persist_triage_result(session, superevent, result)
        # Store the skymap path so a later manual re-evaluation can re-run
        # parse_skymap (the 409-without-skymap_path gotcha from Day 10-11).
        session.get(Event, superevent_id).skymap_path = str(skymap_path)
        session.commit()
        verdict_id = verdict.verdict_id
        if notify:
            status = notify_new_verdict(notification_from_verdict(verdict))
            log.info("notifications for %s: %s", verdict_id, status)

    log.info(
        "autonomous triage complete: %s -> verdict %s (%d tool rounds, stop=%s)",
        superevent_id,
        verdict_id,
        result.tool_rounds,
        result.stop_reason,
    )
    return verdict_id
