"""
Day 1 deliverable: a GCN Kafka consumer that listens for LVK ('igwn.gwalert')
and IceCube alerts, and hands each parsed notice off to Beacon's (future)
evidence-gathering pipeline.

Credentials: generate a client_id/client_secret at https://gcn.nasa.gov/quickstart
(select the gcn.nasa.gov/kafka-public-consumer scope), then put them in .env
as GCN_CLIENT_ID / GCN_CLIENT_SECRET.

Run:
    python -m beacon.ingestion.gcn_listener
"""
import json
import logging
import os

from dotenv import load_dotenv
from gcn_kafka import Consumer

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


def handle_gw_alert(record: dict) -> None:
    """Parse an igwn.gwalert JSON notice and route it to evidence gathering."""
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

    # TODO (Day 2+): enqueue for evidence gathering, e.g.
    # from beacon.pipeline.tasks import triage_event
    # triage_event.delay(record)


def handle_raw_notice(topic: str, raw_value: bytes) -> None:
    """Route non-LVK GCN Classic notices. Currently just logged — text/VOEvent
    parsing for these comes in later once the coincidence-check evidence
    source is built."""
    log.info("Notice on %s (%d bytes)", topic, len(raw_value))


def run() -> None:
    client_id = os.environ["GCN_CLIENT_ID"]
    client_secret = os.environ["GCN_CLIENT_SECRET"]

    consumer = Consumer(client_id=client_id, client_secret=client_secret)
    consumer.subscribe(TOPICS)
    log.info("Subscribed to: %s", TOPICS)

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
                    handle_gw_alert(json.loads(value))
                else:
                    handle_raw_notice(topic, value)
            except Exception:
                log.exception(
                    "failed to process notice on %s (%d bytes) — continuing; raw=%r",
                    topic,
                    len(value),
                    value[:500],
                )


if __name__ == "__main__":
    run()
