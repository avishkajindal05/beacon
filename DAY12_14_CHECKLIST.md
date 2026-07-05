# Day 12-14 Checklist — notifications, hardening, validation harness, wrap-up

Status snapshot. MVP is code-complete after this chunk.

## `src/beacon/notify/notifier.py` (Day 12)
- [x] Slack (webhook) + email (SMTP) fan-out on new verdicts, configured
  entirely via .env; unset channels are skipped (configuration, not error).
- [x] Failure isolation: a notification failure is caught, logged, and
  reported per-channel ("sent" / "failed: ..." / "skipped") — never
  raised. The verdict is already persisted; a downed webhook loses a
  ping, not data.
- [x] Wired into POST /events/{id}/reevaluate; response includes the
  per-channel notification status.
- [x] Verified with injected fake transports: send, failure isolation,
  mixed success/failure, unconfigured skip, multi-recipient parsing.
- [ ] **Never tested against real Slack/SMTP** — no credentials in this
  environment. Message formatting untested against Slack's renderer.
- Every notification body states "no telescope has been pointed or
  scheduled" — reinforcing the decision-support-only boundary.

## Outage hardening (Day 12)
- [x] `gcn_listener`: per-message try/except — a malformed payload costs
  one alert (logged with the raw head for post-mortem), not the listener.
- [x] `galaxies.py`: GLADE VizieR query retries once after a 3s backoff
  before raising `CatalogUnavailableError`. **Verified against the real,
  still-ongoing VizieR outage**: attempt 1 fails → warning → retry →
  explicit error. Mocked success path unaffected.

## `tests/validation/run_harness.py` (Day 13)
- [x] Replays every fixture under `fixtures/` through the full pipeline:
  skymap parse → coincidence + galaxies (degraded, VizieR down) →
  visibility (3 sites) → reasoning session → citation check → SQLite
  persistence.
- [x] Auto-selects LLM: real client if ANTHROPIC_API_KEY is set, else a
  deterministic ScriptedClient that cites the real evidence IDs it
  collects. The report header states which mode ran.
- [x] **Result: 20/20 fixtures OK** (10 O3 + 10 O4), zero failures, all
  citations valid, latency 3.5-66s/event vs the <300s target — the 66s
  outlier was a slow VizieR timeout, not skymap size.
- [ ] **Scripted-mode latency excludes real LLM inference** (a Haiku
  multi-turn session would add roughly tens of seconds). Re-run with a
  live key before claiming the <5 min criterion unconditionally.
- [ ] **Counterpart-accuracy criterion (PRD §16) is structurally N/A**:
  none of the 20 fixtures has a confirmed EM counterpart — only GW170817
  does, and it's an O2 event outside the current O3/O4 fetch windows.
  Options: fetch GW170817 (S170817...) explicitly as a fixture, or define
  a synthetic-counterpart convention. Decide before the pilot demo.

## Wrap-up (Day 14)
- [x] `README.md`: setup, credentials, common operations (fixtures,
  listener, harness, API + key bootstrap), architecture summary, cost
  discipline + auditability + no-telescope-control statements.
- [x] CLAUDE.md acceptance-criteria checklist updated with honest
  per-item status (4 of 6 verifiably met; latency met with the
  scripted-mode caveat; counterpart accuracy N/A as above).
- [x] Full regression at wrap-up: all module imports, reasoning-loop
  tests, verdict/persistence e2e, API suite, notify tests, 20-fixture
  harness — green.

## Environment-blocked follow-ups (the complete list)
1. Live Anthropic run (needs ANTHROPIC_API_KEY) — then re-run the harness
   live for real latency + verdict quality.
2. Live GLADE/VizieR retest (their outage persisted through Days 2-14).
3. Real-Postgres retest + switch JSON → JSONB (needs a Postgres server).
4. Live Slack/SMTP notification test (needs credentials).
5. GW170817 fixture or synthetic-counterpart convention for the accuracy
   criterion.
6. Gemini/Groq fallback adapters (stubs today).
7. Celery-ify re-evaluation + wire Kafka listener → triage pipeline
   (listener currently logs alerts; triage is fixture/API-driven).
