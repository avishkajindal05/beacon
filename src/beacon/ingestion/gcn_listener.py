"""
Day 1 + V2: a GCN Kafka consumer that listens for LVK ('igwn.gwalert') and
IceCube alerts. As of V2 it is **autonomous**: each non-retraction GW alert
with a skymap is dispatched to the triage pipeline
(`beacon.pipeline.tasks.triage_alert`), which runs the reasoning session,
persists a cited verdict, and fires notifications — no human in the loop.

Triage runs on a small thread pool so a slow reasoning session (LLM +
catalog queries) never blocks the Kafka consumer from polling. Set
`BEACON_AUTO_TRIAGE=0` to fall back to log-only (e.g. to watch the stream
without spending LLM quota — see the quota note in pipeline/tasks.py).

Credentials: generate a client_id/client_secret at https://gcn.nasa.gov/quickstart
(select the gcn.nasa.gov/kafka-public-consumer scope), then put them in .env
as GCN_CLIENT_ID / GCN_CLIENT_SECRET.

Run:
    python -m beacon.ingestion.gcn_listener
"""
import json
import logging
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from gcn_kafka import Consumer

from beacon.pipeline.tasks import triage_alert
from beacon.storage.db import get_engine, init_db

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("beacon.ingestion")

# Topics relevant to Beacon's MVP scope (LVK GW alerts + IceCube neutrino alerts).
# Add more IceCube/Fermi/Swift topics here as the coincidence-check evidence
# source gets built out.
TOPICS = [
    "igwn.gwalert",  # LIGO/Virgo/KAGRA unified alert stream (JSON)
    "gcn.classic.text.ICECUBE_ASTROTRACK_GOLD",
    "gcn.classic.text.ICECUBE_ASTROTRACK_BRONZE",
    "gcn.classic.text.ICECUBE_CASCADE",
]


def handle_gw_alert(record: dict, dispatch: Callable[[dict], None] | None = None) -> None:
    """Log an igwn.gwalert JSON notice and, when auto-triage is enabled,
    hand it to `dispatch` (which submits it to the triage pipeline).
    Retractions are logged and never triaged."""
    superevent_id = record.get("superevent_id", "")
    is_mock = superevent_id.startswith("M")  # real events start with 'S'
    alert_type = record.get("alert_type")

    if alert_type == "RETRACTION":
        log.info("%s RETRACTED — drop any in-flight triage for this event", superevent_id)
        return

    log.info(
        "GW alert: %s | type=%s | mock=%s | group=%s",
        superevent_id,
        alert_type,
        is_mock,
        record.get("event", {}).get("group"),
    )

    if dispatch is not None:
        dispatch(record)


def handle_raw_notice(topic: str, raw_value: bytes) -> None:
    """Route non-LVK GCN Classic notices. Currently just logged — text/VOEvent
    parsing for these comes in later once the coincidence-check evidence
    source is built (they'll feed the independent Δt/credible-region
    coincidence check as candidate external triggers)."""
    log.info("Notice on %s (%d bytes)", topic, len(raw_value))


def _make_dispatcher(engine, pool: ThreadPoolExecutor) -> Callable[[dict], None]:
    """Build the auto-triage dispatch callback: submit each alert to the
    thread pool, wrapping the pipeline call so a failure in one triage
    session is logged, never kills the worker or the consumer."""

    def _run(record: dict) -> None:
        sid = record.get("superevent_id", "?")
        try:
            triage_alert(record, engine=engine)
        except Exception:
            log.exception("autonomous triage failed for %s — alert dropped", sid)

    def dispatch(record: dict) -> None:
        pool.submit(_run, record)

    return dispatch


def run() -> None:
    client_id = os.environ["GCN_CLIENT_ID"]
    client_secret = os.environ["GCN_CLIENT_SECRET"]

    auto_triage = os.environ.get("BEACON_AUTO_TRIAGE", "1") != "0"
    dispatch = None
    pool = None
    if auto_triage:
        engine = get_engine()
        init_db(engine)
        pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="triage")
        dispatch = _make_dispatcher(engine, pool)
        log.info(
            "auto-triage ENABLED (each GW alert with a skymap runs a reasoning "
            "session; set BEACON_AUTO_TRIAGE=0 to log only)"
        )
    else:
        log.info("auto-triage disabled (BEACON_AUTO_TRIAGE=0) — logging alerts only")

    consumer = Consumer(client_id=client_id, client_secret=client_secret)
    consumer.subscribe(TOPICS)
    log.info("Subscribed to: %s", TOPICS)

    try:
        while True:
            for message in consumer.consume(timeout=1):
                if message.error():
                    log.error(message.error())
                    continue

                topic = message.topic()
                value = message.value()

                # A malformed payload must cost us one alert, not the whole
                # listener (Day 12 hardening: degrade explicitly, keep
                # consuming) — the raw head is logged for post-mortem.
                try:
                    if topic == "igwn.gwalert":
                        handle_gw_alert(json.loads(value), dispatch)
                    else:
                        handle_raw_notice(topic, value)
                except Exception:
                    log.exception(
                        "failed to process notice on %s (%d bytes) — continuing; raw=%r",
                        topic,
                        len(value),
                        value[:500],
                    )
    finally:
        if pool is not None:
            pool.shutdown(wait=True)


if __name__ == "__main__":
    run()
