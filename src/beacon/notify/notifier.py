"""
Day 12: Slack/email notification on new verdicts (PRD FR-10).

Design rules:
- Notification failure must NEVER fail the pipeline that produced the
  verdict — the verdict is already persisted and retrievable via the API;
  a downed Slack webhook loses a ping, not data. `notify_new_verdict`
  therefore catches and logs per-channel failures and returns a per-
  channel status dict instead of raising (reliability NFR: explicit error
  state, no silent failure, no cascade).
- Channels are configured entirely via .env (SLACK_WEBHOOK_URL, SMTP_*);
  an unconfigured channel is skipped silently — that's configuration, not
  an error.
"""
from __future__ import annotations

import logging
import os
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

import httpx
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("beacon.notify")


@dataclass(frozen=True)
class VerdictNotification:
    superevent_id: str
    verdict_id: str
    summary: str  # first ~N chars of the verdict narrative
    is_reevaluation: bool = False


def _slack_payload(n: VerdictNotification) -> dict:
    kind = "Re-evaluated verdict" if n.is_reevaluation else "New verdict"
    return {
        "text": f"*Beacon — {kind} for {n.superevent_id}*\n"
        f"verdict `{n.verdict_id}`\n{n.summary}\n"
        f"_Decision support only — no telescope has been pointed or scheduled._"
    }


def send_slack(n: VerdictNotification, webhook_url: str, timeout: float = 10.0) -> None:
    response = httpx.post(webhook_url, json=_slack_payload(n), timeout=timeout)
    response.raise_for_status()


def send_email(n: VerdictNotification, *, host: str, port: int, sender: str,
               recipients: list[str], username: str | None = None,
               password: str | None = None, use_tls: bool = True) -> None:
    kind = "Re-evaluated verdict" if n.is_reevaluation else "New verdict"
    msg = EmailMessage()
    msg["Subject"] = f"[Beacon] {kind}: {n.superevent_id}"
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(
        f"{kind} for {n.superevent_id}\nverdict: {n.verdict_id}\n\n{n.summary}\n\n"
        "Decision support only — no telescope has been pointed or scheduled."
    )
    with smtplib.SMTP(host, port, timeout=15) as smtp:
        if use_tls:
            smtp.starttls()
        if username and password:
            smtp.login(username, password)
        smtp.send_message(msg)


def notify_new_verdict(
    n: VerdictNotification,
    _slack=send_slack,   # injectable for tests
    _email=send_email,
) -> dict[str, str]:
    """Fan out to every configured channel. Returns per-channel status:
    "sent", "failed: <err>", or "skipped (not configured)"."""
    status: dict[str, str] = {}

    webhook = os.environ.get("SLACK_WEBHOOK_URL")
    if webhook:
        try:
            _slack(n, webhook)
            status["slack"] = "sent"
        except Exception as exc:
            log.error("Slack notification failed for %s: %s", n.verdict_id, exc)
            status["slack"] = f"failed: {exc}"
    else:
        status["slack"] = "skipped (not configured)"

    smtp_host = os.environ.get("SMTP_HOST")
    recipients = [r for r in os.environ.get("NOTIFY_EMAILS", "").split(",") if r.strip()]
    if smtp_host and recipients:
        try:
            _email(
                n,
                host=smtp_host,
                port=int(os.environ.get("SMTP_PORT", "587")),
                sender=os.environ.get("SMTP_SENDER", "beacon@localhost"),
                recipients=[r.strip() for r in recipients],
                username=os.environ.get("SMTP_USERNAME") or None,
                password=os.environ.get("SMTP_PASSWORD") or None,
            )
            status["email"] = "sent"
        except Exception as exc:
            log.error("Email notification failed for %s: %s", n.verdict_id, exc)
            status["email"] = f"failed: {exc}"
    else:
        status["email"] = "skipped (not configured)"

    return status


def notification_from_verdict(verdict, max_summary_chars: int = 400) -> VerdictNotification:
    """Build a notification from a storage.models.Verdict row."""
    entry = verdict.ranked_targets[0] if verdict.ranked_targets else {}
    text = entry.get("text", "")
    summary = text[:max_summary_chars] + ("…" if len(text) > max_summary_chars else "")
    return VerdictNotification(
        superevent_id=verdict.superevent_id,
        verdict_id=verdict.verdict_id,
        summary=summary,
        is_reevaluation=False,
    )
