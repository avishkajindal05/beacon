# Day 15-18 Checklist — V2 slice: Docker Postgres, Gemini primary, GW170817, dashboard

Status snapshot for the narrow V2 slice defined in `CLAUDE.md` ("V2 Scope
— Now In Progress"). Nothing below is committed to git yet at the time
this file is written.

## Day 15 — Local Postgres via Docker
- [x] `docker-compose.yml` at repo root (postgres:16, named volume,
  `beacon`/`beacon_dev` credentials).
- [x] Docker Desktop's daemon had to be launched explicitly (CLI present,
  daemon wasn't running) — started `Docker Desktop.exe`, waited for
  `docker ps` to respond, then `docker compose up -d` worked immediately.
- [x] `.env` updated: `DATABASE_URL=postgresql+psycopg://beacon:beacon_dev@localhost:5432/beacon`.
- [x] `storage/models.py`: evidence/verdict JSON columns switched to
  `JSON().with_variant(JSONB, "postgresql")` — real `JSONB` on Postgres,
  plain `JSON` still on SQLite, same models either way.
- [x] Verified: `docker compose exec db psql -U beacon -d beacon -c "\dt"`
  shows all 4 tables (events, evidence_records, verdicts, api_keys).
  Column-type introspection (`inspect(engine).get_columns(...)`) confirms
  `JSONB` is actually in effect, not silently falling back to `JSON`.
  Full round-trip re-run against real Postgres, including the Day 5
  frozenset-in-`pixels_by_level` edge case — passes identically to the
  original SQLite verification.

## Day 16 — Gemini as primary LLM provider
- [x] Installed `google-genai` (the current SDK — not the older
  `google-generativeai`).
- [x] `GeminiClient` fully implemented in `llm/client.py`: tool schema
  translation (`input_schema` → `FunctionDeclaration.parameters`),
  message-history translation (Anthropic-shaped `tool_result` blocks →
  Gemini `FunctionResponse` parts, keyed by name via a per-session
  `call_id → name` map since Gemini requires the name, not just the id),
  token usage extraction (including `thoughts_token_count`, which Gemini
  bills separately from visible output).
- [x] `get_client()` default flipped to `"gemini"` (still overridable by
  `.env`'s `LLM_PROVIDER`). `AnthropicClient` untouched — still fully
  implemented, just not exercised.
- [x] **Live end-to-end run verified**: real `triage_event()` session
  against `gemini-flash-latest`, real tool calls (skymap, coincidence,
  324-galaxy GLADE cross-match, 15 visibility computations), a complete
  ranked/cited verdict, zero unknown citations after fixes below.
- [x] Found and fixed two real bugs the live run surfaced:
  1. `DEFAULT_MAX_TOKENS = 4096` truncated the final verdict mid-citation
     once evidence context grew large. Bumped to 8192.
  2. Citation regex didn't split `[evidence: id1, id2, id3]` into
     individual IDs, falsely flagging valid multi-ID citations as
     unknown. Fixed in `llm/verdict.py::extract_citations`.
- [x] Confirmed both fixes: offline regression test for the multi-ID
  citation case, and re-verification against the actual captured
  live-Gemini verdict text (avoided burning further quota on a second
  live call — see below).
- [x] Discovered a real operational constraint: this API key's free tier
  is much tighter than the (now-corrected) "generous enough" assumption
  — hit a hard 20-requests/day quota on `gemini-3.5-flash` (what
  `gemini-flash-latest` resolves to), and every other currently-available
  flash-tier model was *also* already exhausted the same day
  (`gemini-2.5-flash`/`-flash-lite` return 404 "no longer available to
  new users" outright). Documented in Known Gotchas; `run_harness.py`
  gained a `--scripted` flag specifically so validation work doesn't
  depend on live quota.

## Day 17 — GW170817 counterpart fixture
- [x] Confirmed live: GraceDB has **no record of GW170817 at all** — the
  superevent concept postdates O2. Every `runid: O2` / `gpstime`-range /
  `t_0`-range query against the live GraceDB API returned zero rows.
- [x] Confirmed the real graceid (`G298048`) via GWOSC's public event
  API — but both `GET /events/G298048` and its `/files/` listing 401
  anonymously (same auth wall as every other individual-event gotcha).
- [x] `scripts/fetch_gw170817_fixture.py`: sources the real, official
  skymap from LIGO's public GWTC-1 skymap data release (DCC
  `LIGO-P1800381`) instead — no GraceDB auth needed at all. Metadata
  reconstructed from GWOSC's public JSON API, with `em_type`/
  `time_coinc_far`/`space_coinc_far` left null (accurately — GraceDB
  never computed these for a pre-O3 event) even though GW170817 is in
  fact the most famous real GW-gamma-ray coincidence on record
  (GRB 170817A) — that fact isn't fabricated into fields meant to hold
  GraceDB-computed values.
- [x] **Discovered a real format incompatibility**: GW170817's official
  skymap is a flat, fixed-`NSIDE` HEALPix map (`PROB` column, NESTED,
  IMPLICIT indexing) with no `UNIQ` column — every previous fixture used
  the multi-order (MOC) `UNIQ`/`PROBDENSITY` format. `parse_skymap` would
  have raised `KeyError`. Fixed by auto-detecting the format and treating
  a flat map as a single-level multi-order map internally, so every
  downstream consumer works unchanged.
- [x] Verified against the real skymap: 90% credible region = 16.16
  deg², matching the published GWTC-1 value; the real counterpart
  (AT2017gfo/NGC 4993, RA=197.45 Dec=-23.38) genuinely falls inside it.
- [x] `tests/validation/run_harness.py`: added `KNOWN_COUNTERPARTS` +
  `check_counterpart()` (resolves the first-cited evidence record's
  position, reports angular separation from the true counterpart).
  Fixed `discover_fixtures()`, which only walked the two-level
  `fixtures/<run>/<sid>/` layout and silently missed GW170817's flat
  `fixtures/GW170817/` layout.
- [x] **21/21 fixtures pass** in scripted mode (up from 20/20), including
  GW170817 with its counterpart check reporting a 2.33° separation
  (skymap peak vs. true counterpart — expected in scripted mode, which
  cites the first *collected* record mechanically, not a genuine ranked
  top target; see harness docstring).
- [ ] **Live-LLM run against GW170817 specifically is still pending** —
  blocked by the Day 16 quota exhaustion, not by missing code. A real
  ranked run would likely cite an actual matched galaxy (hopefully NGC
  4993 itself) rather than the raw skymap peak, giving a much tighter
  separation — worth re-running once quota resets.

## Day 18 — Simple local read-only dashboard
- [x] `src/beacon/dashboard/index.html`: single static page, vanilla
  JS, no build step, no new backend routes — only ever calls existing
  GET endpoints. API base URL + key stored in `localStorage`.
- [x] `api/app.py`: added `CORSMiddleware` (GET-only, any origin) so the
  standalone static page can call the API cross-origin — the only
  backend change this task required.
- [x] Views: event list (sidebar), event detail (metadata, current
  verdict narrative with inline citation highlighting — Mara's "why is
  this ranked here" need front and center — verdict history with
  current/superseded badges, full evidence audit trail with expandable
  raw payloads).
- [x] **No real browser is available in this environment** (no
  browser-automation tool). Verified instead, in order of rigor:
  1. `node --check` on the extracted `<script>` body — syntax-valid.
  2. Real end-to-end backend verification: booted the actual API against
     real seeded Postgres data, confirmed CORS preflight + real GET
     responses both carry `Access-Control-Allow-Origin`, and confirmed
     every JSON field name the dashboard's JS reads by name is actually
     present in the real response shape (a mismatch here would silently
     render `undefined` with no visible error).
  3. **Executed the actual, unmodified dashboard JS** against real
     captured API JSON via a minimal hand-rolled DOM stub (fake
     `document`/`localStorage`/`fetch`, no jsdom dependency added) —
     confirmed all 21 event rows render, the detail/verdict/evidence
     cards all populate with real values, and no `undefined` leaks
     anywhere in the rendered HTML.
  4. **Now done (Day 19)**: a real-browser check — see below. The
     "do this manually" caveat is closed.

## Day 19 — Autonomous ingestion → triage + real-browser dashboard check
- [x] `src/beacon/pipeline/tasks.py`: `triage_alert()` runs the full
  autonomous flow for one `igwn.gwalert` notice — normalize to a
  superevent-shaped dict (`alert_to_superevent`, ISO→GPS time, external_coinc
  mapping), decode the base64 `event.skymap` to `fixtures/_live/`
  (gitignored), run the Gemini reasoning session via `get_client()`,
  persist verdict + evidence, set `Event.skymap_path` for later
  re-evaluation, and fan out notifications. Retraction / no-skymap
  return None (expected no-ops, not errors).
- [x] `ingestion/gcn_listener.py` rewired: each non-retraction GW alert
  with a skymap is dispatched to a `ThreadPoolExecutor` (max_workers=2)
  so a slow reasoning session never blocks the Kafka consumer.
  `BEACON_AUTO_TRIAGE=0` falls back to log-only. A per-alert try/except
  in the worker means one failed triage is logged, never kills the
  consumer.
- [x] **Verified end-to-end** against real Postgres with a synthesized
  `igwn.gwalert` carrying a *real* base64-embedded fixture skymap:
  decoded byte-identically (777600 bytes), full reasoning loop, real
  325-galaxy GLADE cross-match, verdict + 329 evidence records persisted,
  `skymap_path` set, notifications fanned out (skipped — no Slack/SMTP
  configured). Retraction path and `handle_gw_alert` dispatch wiring
  (dispatches an alert, skips a retraction) both asserted.
- [x] Listener re-smoke-tested: still subscribes to all 4 topics with the
  new imports; the `BEACON_AUTO_TRIAGE` toggle logs correctly.
- [x] Used a scripted client for the end-to-end test (not live Gemini) so
  the wiring is proven deterministically without spending the day's
  exhausted free-tier quota — the live Gemini path itself is already
  proven (Day 16).
- [x] **Real-browser dashboard verification**: installed Playwright +
  Chromium, wrote a driver that seeds Postgres (scripted harness), boots
  the real API + a static server for the page, drives Chromium (enter
  creds → Connect → select GW170817), asserts the rendered DOM (22 event
  rows, verdict + evidence cards, no `undefined`, citations rendered),
  and screenshots it. Screenshot confirms the warm cream/serif layout,
  terracotta inline citation highlighting, current-verdict badge, and
  expandable evidence payloads all render correctly.

## Known follow-ups
- Live-LLM validation run against GW170817, and a real-Kafka-alert-
  triggered live auto-triage — both blocked only on Gemini quota reset,
  not code.
- Everything already flagged as pinned/deferred in `CLAUDE.md` (SMTP,
  live Anthropic, full V2/V3 scope beyond this slice) is unchanged.
