# Day 10-11 Checklist — REST API, org-scoped auth, re-evaluation, audit

Status snapshot.

## Storage additions (Day 10 prerequisites)
- [x] `ApiKey` model: SHA-256 key hash (primary key), org_name, role,
  revoked_at. Raw keys are 43-char urlsafe tokens shown once at creation.
- [x] `Event.skymap_path` column: re-evaluation must re-run parse_skymap,
  so the event row now records where its FITS skymap lives. Ingestion
  must populate this when Kafka → triage gets wired.

## `src/beacon/api/auth.py` (Day 10)
- [x] `X-API-Key` header auth; `require_api_key` returns an AuthContext
  (org, role); `require_role("infra_admin")` gates admin routes.
  Role hierarchy: ops_user < infra_admin.
- [x] Revoked keys rejected (revoked_at check); unknown keys 401.
- [x] `scripts/create_api_key.py` bootstraps the first key directly
  against the DB — deliberate chicken-and-egg: the provisioning endpoint
  itself requires infra_admin.

## `src/beacon/api/routes.py` + `app.py` (Days 10-11)
- [x] App factory injects engine + LLM-client factory (tests run SQLite +
  fake provider; prod reads .env). Run:
  `PYTHONPATH=src uvicorn beacon.api.app:create_default_app --factory`
- [x] GET /events, /events/{id} (with current verdict), /verdicts/{id}
  (with cited evidence resolved), /events/{id}/verdicts (full history,
  superseded preserved), /events/{id}/evidence (audit trail).
- [x] POST /admin/api-keys (infra_admin only) — org-scoped provisioning.
- [x] POST /events/{id}/reevaluate (Day 11): fresh triage session, new
  verdict, prior chained via superseded_by; 409 if no skymap_path; 502
  with explicit detail if the session fails (never silent). Synchronous
  for MVP — flag: move to Celery when a broker exists.
- [x] **No telescope pointing/scheduling/command endpoint exists** — per
  the PRD §16 hard constraint; stated in the OpenAPI description.

## Verified
- [x] TestClient suite: 401 (no key / bad key), 403 (ops_user on admin
  route), 201 provision + new key immediately works, 422 unknown role,
  404s, evidence/verdict audit reads, re-eval chain (v0 superseded by v1,
  both retrievable, evidence count grows per session), 409 re-eval
  without skymap, hallucinated citation surfaced in verdict detail.
- [x] Real uvicorn boot: /openapi.json serves 200.

## Known follow-ups
- Re-evaluation should become a Celery task (synchronous in-request now).
- Rate limiting / TLS termination are deployment concerns, not in scope
  for the MVP app layer.
- Unchanged from earlier days: live Anthropic run, live VizieR retest,
  real-Postgres retest, Gemini/Groq adapters.
- `notify/` (Day 12) is next.
