# Beacon

Agentic, explainable triage for multi-messenger astronomy alerts
(gravitational waves + neutrinos). When a detector network issues an alert
with a vague sky localization, Beacon autonomously decides what evidence to
gather — HEALPix skymaps, GLADE+ galaxy cross-matches, telescope
visibility, cross-detector coincidences — reasons over it in a single LLM
session, and hands the on-shift operations astronomer a ranked, explained,
fully cited shortlist of where to look first.

**Beacon never points, schedules, or commands a telescope.** Decision
support only, always. There is no code path for telescope control and none
will be added (hard product constraint, PRD §16).

Full spec: `beacon_prd.md`. Engineering contract + gotchas: `CLAUDE.md`.
Per-sprint verification detail: `DAY*_CHECKLIST.md`.

## Setup

```
pip install -r requirements.txt
copy env.example .env    # then fill in credentials
```

Required credentials in `.env`:
- `GCN_CLIENT_ID` / `GCN_CLIENT_SECRET` — live alert ingestion
  (https://gcn.nasa.gov/quickstart, kafka-public-consumer scope)
- `ANTHROPIC_API_KEY` — the reasoning core (Claude Haiku by default)
- `DATABASE_URL` — Postgres; falls back to in-memory SQLite if unset
  (dev only)
- `SLACK_WEBHOOK_URL` / `SMTP_*` — verdict notifications (optional;
  unset channels are skipped)

## Common operations

```
# Pull archived O3/O4 superevents (metadata + skymap) into fixtures/
python scripts/fetch_historical_fixtures.py --run O3 --group CBC --limit 10

# Listen to the live GCN Kafka alert stream
set PYTHONPATH=src && python -m beacon.ingestion.gcn_listener

# Replay every fixture through the full pipeline; report latency + citations
set PYTHONPATH=src && python tests/validation/run_harness.py

# Bootstrap the first (admin) API key, then run the API
set PYTHONPATH=src && python scripts/create_api_key.py --org my-org --role infra_admin
set PYTHONPATH=src && uvicorn beacon.api.app:create_default_app --factory
```

Interactive API docs at `/docs` once the server is running. All endpoints
require an org-scoped key in the `X-API-Key` header; key provisioning
(`POST /admin/api-keys`) requires the `infra_admin` role.

## Architecture (Python monolith)

```
src/beacon/
  ingestion/    GCN Kafka listener (igwn.gwalert + IceCube topics)
  evidence/     skymap parsing, GLADE+ cross-match, visibility, coincidence
                — every function returns a typed record with an evidence_id
  llm/          provider-agnostic client (Claude Haiku primary), tool
                contracts, agentic reasoning loop, citation enforcement
  storage/      SQLAlchemy models: events, evidence records, verdicts
                (re-evaluation chains verdicts; nothing is overwritten)
  api/          FastAPI: verdicts, event detail, audit history,
                re-evaluation, org-scoped API-key auth
  notify/       Slack/email fan-out on new verdicts (failure-isolated)
```

Cost discipline: **one LLM reasoning session per event** (multi-turn
tool-use conversation, hard-capped at 8 tool rounds, prompt-cached system
prefix). No RAG, no vector DB — all retrieval is structured API/catalog
queries. Every claim in a verdict cites the `evidence_id` of a stored
record; hallucinated citations are flagged in storage, never silently
accepted.
