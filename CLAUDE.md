# Beacon — Project Memory (CLAUDE.md)

Read this at the start of every session. Full spec lives in `beacon_prd.md`
at the repo root — this file is the working summary + engineering contract,
not a replacement for it.

## What This Is

Agentic, explainable triage layer for multi-messenger astronomy alerts
(gravitational waves + neutrinos). 911-dispatcher metaphor: when a detector
reports a vague sky-localization alert, Beacon autonomously decides what
evidence to gather (skymaps, galaxy catalogs, telescope visibility,
coincident detections), reasons over it, and hands a human ops team a
ranked, explained shortlist of where to look first. **Beacon never points,
schedules, or commands a telescope — decision-support only, always.**

Positioned as production infrastructure for telescope networks and
alert-broker platforms — not a research tool for individual astronomers.

## Non-Negotiable Constraints

These override convenience, elegance, or "the obvious way to do it":

1. **Never** write a code path that points, schedules, or commands a
   telescope. Not behind a flag, not for testing, not "just to see." This
   is a liability/contractual boundary (PRD §15), not a style preference.
2. **One LLM synthesis call per event** — not one call per pipeline stage.
   Cost predictability is a stated design goal (PRD §10). See "LLM
   Reasoning Core" below for how this interacts with agentic tool-calling.
3. **No RAG, no vector DB.** All retrieval is structured API/catalog
   queries (GraceDB, GLADE, astroplan). If you're reaching for embeddings
   or a vector store, stop — that's scope creep.
4. **No building/operating a detector. No real-time bidding for telescope
   time.** Out of scope indefinitely, not just for MVP.
5. Everything else in "MVP-only, deferred" (dashboard UI, multi-org
   accounts, confidence scoring, audit log export, scheduling integration,
   SkyPortal/Treasure Map) is **V2/V3**. Don't build it early because it
   seems easy to bolt on — it isn't in scope until pilot feedback says it
   matters (PRD §5, §17).

## Who This Is For (shapes design decisions)

| Persona | Role | What they need from the system |
|---|---|---|
| **Mara** | On-shift ops astronomer (primary user) | Fast, defensible, human-readable shortlist within minutes. Must be able to see *why* each target is ranked where it is. |
| **Dev** | Infra/integration lead | Documented API, org-scoped auth, low-maintenance, auditable — not a black box he has to babysit. |
| **Priya** | Ops director / budget owner | Demonstrated accuracy against historical events before she signs off on spend. |

When in doubt about an output-format or API-design choice, default to what
serves Mara (clarity + defensibility) and Dev (auditability) over
cleverness.

## Architecture & Stack

Python monolith. FastAPI (API layer) + PostgreSQL (evidence/verdict
storage) + Celery (async evidence gathering). Domain libraries: astropy,
astropy-healpix, astroquery (GLADE), astroplan (visibility). Ingestion:
gcn-kafka, ligo-gracedb.

LLM calls go through **one** abstracted interface (`beacon.llm.client`) —
Claude Haiku primary, Gemini Flash / Groq as free-tier fallback. Never call
a provider SDK directly from application code. This exists specifically so
swapping providers is a config change, not a refactor (PRD §10, vendor
independence).

## Target Repo Layout

```
beacon/
  beacon_prd.md
  CLAUDE.md
  requirements.txt        .env.example
  src/beacon/
    ingestion/             # GCN Kafka + GraceDB pull            (Day 1 — done)
    evidence/
      skymap.py             # HEALPix / multi-order FITS parsing  (Day 2 — done)
      galaxies.py            # GLADE+ cross-match via astroquery   (Day 2 — done)
      visibility.py           # astroplan telescope visibility      (Day 3 — done)
      coincidence.py           # cross-detector temporal/spatial match (Day 4 — done)
    storage/                 # Postgres models: events, evidence, verdicts (Day 5 — done)
      models.py                # Event / EvidenceRecord / Verdict ORM models
      db.py                     # engine/session setup, DATABASE_URL
    llm/
      client.py               # provider-agnostic interface (Day 6 — done)
      tools.py                 # tool contracts + TriageContext (Day 6 — done)
      reasoning.py              # agentic loop: what to gather, sufficiency (Day 7-8 — done)
      verdict.py                 # citation enforcement + persistence (Day 9 — done)
    api/
      app.py                    # FastAPI factory, engine + LLM injection (Day 10 — done)
      routes.py                  # verdicts, detail, audit, re-eval (Day 10-11 — done)
      auth.py                     # org-scoped API key, role separation (Day 10 — done)
    notify/                      # Slack / email on new verdict (Day 12 — done)
  scripts/
    fetch_historical_fixtures.py   # done, Day 1
    create_api_key.py               # bootstrap org-scoped keys (Day 10 — done)
  fixtures/                        # O3/O4 events pulled from GraceDB
  config/
    sites.yaml                     # site/instrument list for visibility.py (Day 3 — done)
  tests/validation/                # 20-event historical harness (Day 13 — done)
```

Treat this as the target shape, not a rigid mandate — adjust as real
constraints show up, but flag deviations rather than silently drifting.

## Data Sources

- **GCN Kafka**: `igwn.gwalert` (LVK unified alert stream, JSON) + IceCube
  topics. See `src/beacon/ingestion/gcn_listener.py`. Credentials at
  https://gcn.nasa.gov/quickstart.
- **GraceDB** (`ligo-gracedb`): superevent metadata, preferred-event
  details, skymap files. Public alerts are readable anonymously.
- **GLADE+ galaxy catalog** via `astroquery.vizier`, catalog ID
  `VII/291/gladep` (NOT `VII/291/glade+` — that identifier 404s). Key
  columns: `RAJ2000`/`DEJ2000`, `dL`/`e_dL` (luminosity distance, Mpc),
  `BMAG` (absolute B mag), `M*` (stellar mass, 1e10 Msun), and `logRate` —
  GLADE+'s own BNS-merger-rate proxy, used as the primary galaxy-ranking
  signal in `evidence/galaxies.py`. See Known Gotchas for a VizieR
  reliability caveat.
- **astroplan**: visibility windows for a configurable site/instrument
  list, `config/sites.yaml` (format decided Day 3 — see that file's
  header comment). Each site resolves via `astropy_site: <name>`
  (astropy's built-in site registry) or explicit
  `latitude_deg`/`longitude_deg`/`elevation_m`.
- **Coincidence checks** (`evidence/coincidence.py`): two structured
  sources, not one external archive. (1) GraceDB's own
  `em_type`/`time_coinc_far`/`space_coinc_far` superevent fields — LVK's
  low-latency pipeline already cross-matches every superevent against
  external gamma-ray/neutrino triggers, for free, no extra network call.
  (2) An independent Δt-window + credible-region-membership check against
  a caller-supplied candidate list (e.g. IceCube notices buffered from
  the Day 1 GCN Kafka listener) — a simplification of LVK's own RAVEN
  significance/FAR combination, not a replacement for it.
- **Storage** (`storage/models.py`, `storage/db.py`): SQLAlchemy 2.0
  ORM, `Event` / `EvidenceRecord` / `Verdict` tables. Targets PostgreSQL
  via `DATABASE_URL` (`postgresql+psycopg://...`); falls back to
  in-memory SQLite if unset (dev convenience only — see Known Gotchas).

## Known Gotchas & Environment Notes (update as you learn more)

Hard-won from Day 1 — don't waste time rediscovering these:

- **GraceDB has no `group:` search facet.** Filter CBC vs. Burst
  client-side from the `preferred_event_data` embedded in the superevent
  record, not via the query string.
- **`is_gw: True` currently matches zero superevents** on the live
  GraceDB deployment. Don't use it. Use `category: Production runid: O3`
  (or `O4`) instead — GraceDB's own run facet, not manual GPS-time-window
  math.
- **Anonymous `GET /events/<graceid>` returns 401**, even for public
  superevents. Use the `preferred_event_data` already embedded in the
  superevent record instead of re-fetching the event by ID.
- **Skymap files are named after their pipeline** (`bayestar.fits.gz`,
  `LALInference.multiorder.fits`, ...), never literally "skymap" — match
  by file extension, not substring.
- **`gcn-kafka` on PyPI tops out around 0.3.x** — there is no 0.5 release;
  pin `>=0.3`.
- **`healpy` has no Windows wheel and fails building from source** here
  (no C toolchain/cfitsio), and neither `conda` nor a usable WSL Linux
  distro is set up in this environment (only the internal, stopped
  `docker-desktop` WSL distro). Resolved by switching to
  **`astropy-healpix`** instead — pure-Cython, no external C deps, has a
  real `win_amd64` wheel on PyPI, and was verified to parse a real
  multi-order FITS skymap fixture (`UNIQ` → level/ipix → ra/dec via
  `uniq_to_level_ipix` / `healpix_to_lonlat`). Use `astropy_healpix`, not
  `healpy`, in `evidence/skymap.py`.
- **The GCN listener has only been smoke-tested for topic subscription**,
  not yet observed parsing a real/mock `igwn.gwalert` payload end-to-end —
  don't assume `handle_gw_alert` is validated against real data yet.
- **Nothing is committed to git yet.** Don't assume any file here is
  under version control until it's confirmed.

Hard-won from Day 2:

- **VizieR (CDS) had a live Postgres backend outage** while building
  `evidence/galaxies.py` — every mirror either returned HTTP 200 with an
  embedded `QUERY_STATUS=ERROR` VOTable, or timed out. **`astroquery`
  silently turns that into an empty `TableList` rather than raising** — a
  zero-table result looks identical to "the region legitimately has no
  matching rows." `find_candidate_galaxies` treats zero returned tables
  as `CatalogUnavailableError`, not "no galaxies here" (verified live
  against the actual outage). If a future run needs galaxy data and gets
  this exception, it's very likely another outage, not a code bug — retry
  the live call before assuming otherwise.
- **The correct VizieR catalog ID for GLADE+ is `VII/291/gladep`** — not
  `VII/291/glade+` (that string 404s). Columns used:
  `RAJ2000`/`DEJ2000`/`dL`/`e_dL`/`BMAG`/`M*`/`logRate`.
- **`evidence/galaxies.py`'s success path (real rows returned) is only
  verified against a mocked VizieR response** (synthetic table matching
  GLADE+'s real column names), because VizieR was down for the entire Day
  2 session — the region-membership/distance-filter/ranking logic was
  exercised and passed, but re-run once against a live, working VizieR
  call before trusting it in the validation harness (Day 13).
- **`CredibleRegion.contains()` (in `evidence/skymap.py`) works per-pixel
  level**, not at one fixed resolution — a multi-order skymap mixes
  pixels from different HEALPix orders, and a query point falls inside
  exactly one native pixel of the original tessellation, so checking its
  nested index against that one level's pixel set is correct without
  needing to reconcile resolutions.

Hard-won from Day 3:

- **Site visibility can legitimately be "not observable" for days at a
  time** — this is a real astronomical fact (a target's RA can transit
  during a site's daytime for an entire season), not a bug. Verified by
  hand for Palomar against `S200316bj`'s peak position: max altitude
  ~89° (near-zenith, as expected since target dec ≈ site latitude), but
  it occurs at local daytime in early July, so the 72h window is
  correctly empty. Don't "fix" an empty `windows` list without checking
  the underlying altitude/night arrays first.
- **`astropy.coordinates.EarthLocation.of_site()` resolves known
  observatory names fine in this environment** (Palomar, La Silla, Roque
  de los Muchachos all confirmed) — no need to hardcode lat/lon for
  well-known sites; reserve explicit `latitude_deg`/`longitude_deg` in
  `config/sites.yaml` for sites outside astropy's registry.

Hard-won from Day 4:

- **GraceDB superevents already carry an external-trigger coincidence
  result** (`em_type`/`time_coinc_far`/`space_coinc_far`, all null when no
  match was found — confirmed on every O3/O4 fixture pulled so far).
  Read this before reaching for a new external archive/API — it's
  free, structured, and already sitting in every fetched
  `superevent.json`.
- Individual event detail (`GET /events/<graceid>`) still requires auth
  even for events tagged `group: External` — same 401 behavior as Day
  1's gotcha for GW preferred-events. Anonymous search on `/events/` with
  a query string also 401s. Stick to what's embedded in the superevent
  record.

Hard-won from Day 5:

- **No local or Docker Postgres is available in this dev environment**
  (`docker ps` fails — the Docker Desktop daemon itself isn't running,
  only its internal, stopped WSL distro exists; see Day 1/2's `healpy`
  gotcha for the parallel WSL situation). `storage/models.py` and
  `storage/db.py` are verified against an **in-memory SQLite** database
  instead — real inserts/reads of real Day 2-4 evidence dataclasses,
  verdict re-evaluation chaining, and foreign keys all confirmed working.
  **Not yet verified against real Postgres.** Before trusting this in
  production: confirm the `JSON` column type behaves the same on
  Postgres (it should — `JSON` is dialect-generic, unlike `JSONB`), and
  swap to `JSONB` once on real Postgres for indexing/containment queries.
- **Plain `sqlite:///:memory:` hands out a fresh, empty database per
  connection** — a naive engine would silently lose everything between
  separate `Session` objects. `get_engine()` special-cases the in-memory
  fallback URL with `StaticPool` so one connection persists for the
  engine's lifetime. This only matters for the SQLite dev fallback; a
  real Postgres URL doesn't have this problem.
- **`dataclasses.asdict()` alone is not enough to JSON-serialize the
  evidence dataclasses** — `SkymapEvidence.credible_regions` nests
  `CredibleRegion.pixels_by_level`, a `dict[int, frozenset[int]]`, and
  `asdict()` leaves the `frozenset` values untouched (it only converts
  nested *dataclass* instances, not arbitrary containers). A JSON column
  then fails to serialize them. `storage/models.py`'s `_json_safe()`
  recurses through dataclasses/dicts/lists/sets itself rather than
  relying on `asdict()`, converting frozensets to lists. Verified via a
  round-trip test that specifically checks `pixels_by_level`'s values
  come back as JSON lists, not an error.

Hard-won from Day 6-9:

- **No `ANTHROPIC_API_KEY` (or `ant` CLI profile) exists in this dev
  environment** — the whole LLM layer is verified offline with a scripted
  `FakeLLMClient` driving the real reasoning loop and real evidence tools
  against real fixtures. The `AnthropicClient` adapter itself (SDK call,
  content-block parsing, prompt-cache header) has **never made a live
  API call** — do one end-to-end run against real Claude Haiku before the
  Day 13 validation harness.
- **Evidence IDs must be session-scoped.** `evidence_id` is a global
  primary key, but a re-evaluation runs a fresh session whose per-kind
  counters would regenerate the first session's IDs and collide on
  insert (caught by a real IntegrityError in testing). `TriageContext`
  now mints a per-session `session_token` baked into every evidence ID:
  `<superevent>-<token>-<kind>-<nnn>`.
- **Unknown citations are flagged, not re-prompted.** If the model cites
  an evidence ID that doesn't exist, `verdict.py` stores it under
  `citation_check.unknown` and logs a warning. A corrective re-prompt
  would be a second synthesis pass per event — forbidden by the cost
  rule without explicit sign-off.
- **Recoverable tool failures go back to the model as tool errors**
  (`is_error: true`), not raised exceptions: bad sequencing (galaxies
  before skymap) and `CatalogUnavailableError` both let the session
  adapt and rank with partial evidence. Anything else raises — a crash
  is better than a silently degraded verdict.
- **Gemini/Groq fallback is a stub** — `LLM_PROVIDER=gemini` fails
  loudly with NotImplementedError. Implementing it means translating
  the Anthropic tool-schema shape (the codebase-canonical format) in
  the adapter, nowhere else.

Hard-won from Day 10-11:

- **The first infra_admin key can't come from the API** — the
  provisioning endpoint itself requires infra_admin. Bootstrap with
  `scripts/create_api_key.py` (direct DB write). Deliberate, not a bug.
- **Re-evaluation needs `Event.skymap_path`** (added Day 10) — a fresh
  triage session must re-run parse_skymap, so events ingested without a
  stored skymap path 409 on POST /events/{id}/reevaluate. The ingestion
  pipeline must populate it when wiring Kafka → triage.
- **Re-evaluation is synchronous in the MVP** — the PRD architecture
  calls for Celery, but no broker exists in this environment; the
  endpoint runs the session in-request. Move to a Celery task when the
  worker/broker is set up, keeping the same persist/chain semantics.
- **requests are org-authenticated but data is not org-partitioned** —
  GW alerts are public astronomy data; keys gate access and identify
  the org (and will scope notification/config later), they don't shard
  events per org. Multi-org data isolation is V2 scope, don't build it
  early.

## Functional Requirements → Where They Live

| # | Requirement (PRD §9) | Module | Sprint day |
|---|---|---|---|
| 1 | Ingest GW + neutrino alerts | `ingestion/` | 1 (done) |
| 2 | Parse VOEvent/JSON + HEALPix skymaps | `evidence/skymap.py` | 2 (done) |
| 3 | Galaxy catalog cross-match | `evidence/galaxies.py` | 2 (done — logic verified, live GLADE retest pending; see Known Gotchas) |
| 4 | Telescope visibility windows | `evidence/visibility.py` | 3 (done) |
| 5 | Coincidence checks | `evidence/coincidence.py` | 4 (done) |
| 6 | Agentic reasoning loop | `llm/reasoning.py` | 7-8 (done — loop verified offline with scripted fake provider + real tools; live Claude call unverified, no API key in env) |
| 7 | Ranked, explained, cited verdict | `llm/verdict.py` | 9 (done — citation extraction/validation + persistence verified) |
| 8 | Documented, org-scoped REST API | `api/` | 10 (done — auth matrix verified via TestClient + real uvicorn boot) |
| 9 | Manual re-evaluation | `api/routes.py` | 11 (done — new verdict, prior preserved + chained, verified over HTTP) |
| 10 | Slack/email notification | `notify/` | 12 (done — failure-isolated fan-out, fake transports; no live Slack/SMTP creds to test against) |
| 11 | Full evidence/verdict audit history | `storage/` + `api/routes.py` | 5, 11 (done — /verdicts + /evidence audit endpoints; live Postgres retest pending) |

## Non-Functional Requirements (hold as hard constraints while coding)

- **Latency**: end-to-end verdict in **under 5 minutes**. Evidence
  gathering (steps 2-5 above) can and should run in parallel where
  independent — the "one LLM call" constraint is about the *synthesis*
  step, not about serializing everything.
- **Auditability**: every claim in a verdict must trace to a specific
  stored evidence record. If the LLM asserts something that isn't backed
  by a record with an ID, that's a bug, not a style issue.
- **Security**: per-org API key auth, `ops_user` vs `infra_admin` role
  separation, TLS in transit, encryption at rest.
- **Reliability**: GCN/GraceDB/catalog outages must degrade gracefully
  (cached last-known-good, explicit error state) — never fail silently.
- **Scalability**: bursty, event-driven load (dozens of GW alerts + weekly
  neutrino alerts per observing run). Don't over-build for throughput this
  doesn't need.

## LLM Reasoning Core — Design Contract

- **Genuine agentic-ness** means the model decides which evidence-gathering
  tools to call and in what sequence based on intermediate results — not a
  hardcoded checklist with an LLM wrapper on top. This is the whole point
  of the product; don't flatten it into a fixed pipeline for convenience.
- **Cost discipline** means one LLM *synthesis session* per event, not a
  fresh prompt per pipeline stage. Reconcile these by keeping the agentic
  loop's tool-calls inside a single multi-turn conversation/session per
  event, rather than re-invoking the LLM endpoint separately for each
  evidence type.
  **DECIDED (Day 7-8, see `llm/reasoning.py` docstring):** "one call"
  means one reasoning **session** per event — a single multi-turn
  tool-use conversation that never re-prompts from scratch. A strict
  one-API-request reading is physically impossible with client-side
  tools (every tool execution requires a follow-up request carrying its
  result). Cost is bounded instead by: (a) one session per event, (b) a
  hard cap on tool rounds (`MAX_TOOL_ROUNDS = 8`; on cap, one final
  tools-withheld request forces a verdict from partial evidence), and
  (c) prompt caching of the static system prompt so follow-up requests
  re-read the shared prefix at ~0.1x input cost. Re-evaluation starts a
  NEW session with a new `session_token` and chains the verdict via
  `superseded_by` — it never appends to an old session.
- Every evidence-gathering tool the LLM can call must return a
  **structured, typed record** (not a raw string) with a stable ID, so the
  verdict's citations can point at something concrete.
- Confidence and "evidence sufficient" determinations happen inside this
  same reasoning session — no separate LLM call just to decide "are we
  done yet."

## Suggested 14-Day Sprint Plan (Track A, solo)

This is a proposed pacing derived from the functional requirements order
in PRD §17 ("ingestion → evidence gathering → reasoning core → validated
against 10 historical events") — adjust freely, but update this section
when the plan changes so it stays a reliable source of truth.

| Day | Focus | Status |
|---|---|---|
| 1 | GCN Kafka listener + GraceDB historical fixtures | **Done** |
| 2 | HEALPix skymap parsing + GLADE galaxy cross-match | **Done** (galaxy cross-match logic verified via mocked catalog — see Known Gotchas) |
| 3 | Telescope visibility windows (astroplan) | **Done** |
| 4 | Multi-detector coincidence checks | **Done** |
| 5 | Evidence/verdict data model + Postgres storage | **Done** (verified on SQLite — see Known Gotchas) |
| 6 | LLM provider-agnostic client + tool contracts | **Done** (Anthropic adapter's live path unverified — no API key; Gemini fallback stub only) |
| 7 | Agentic reasoning loop v1 (decide what to gather) | **Done** (verified offline: fake provider driving real tools) |
| 8 | Reasoning loop v2 (sufficiency, confidence, citation enforcement) | **Done** (round cap + forced-verdict path + citation check verified) |
| 9 | Ranked, explained verdict generation | **Done** (narrative_v1 payload; structured target parsing deferred) |
| 10 | REST API: verdicts, event detail, org-scoped auth | **Done** |
| 11 | Re-evaluation endpoint + audit history | **Done** (re-eval is synchronous for MVP — move to Celery when the worker exists) |
| 12 | Slack/email notifications + outage-handling hardening | **Done** |
| 13 | Validation harness: run all 10 fixtures end-to-end | **Done** (20/20 fixtures pass in scripted mode; live-LLM run pending API key) |
| 14 | Bug fixes, latency tuning to <5 min, docs, MVP wrap-up | **Done** (README.md; latency 3.5-66s/event scripted — excludes LLM inference) |

## Acceptance Criteria Checklist (PRD §16)

- [x] Replayed historical GW alert → ranked, explained verdict in <5 min
      (20/20 fixtures at 3.5-66s each in scripted mode — **excludes real
      LLM inference time**; re-verify with a live key)
- [ ] Across 10 archived O3/O4 events, top-ranked target matches/closely
      approximates the known counterpart location where one exists —
      **structurally N/A for the current fixture set**: none of the 20
      fixtures has a confirmed EM counterpart (only GW170817 does, and
      it's not in the set). Needs GW170817 added as a fixture or a
      synthetic-counterpart convention. See harness docstring.
- [x] Every verdict claim traces to a specific stored evidence record
      (citation extraction + validation; hallucinated IDs stored under
      citation_check.unknown and flagged, never silently accepted)
- [x] API rejects requests without a valid, org-scoped API key
      (401 no/bad/revoked key, 403 role violations — verified)
- [x] Re-evaluation produces a new verdict while preserving the prior one
      (superseded_by chain, verified over HTTP)
- [x] No code path allows Beacon to point, schedule, or command a
      telescope (no such endpoint or function exists anywhere)

## Conventions

- Typed dataclasses/pydantic models for alert payloads and evidence
  records — not raw dicts — from Day 2 onward.
- Config/secrets via `.env` + `python-dotenv`. Never hardcoded.
- LLM calls only via `beacon.llm.client`. No direct provider SDK calls
  anywhere else in the codebase.
- The 10-event historical validation harness (Day 13) is the real source
  of truth for "does this work" — prioritize it over unit-test coverage in
  the early days.

## Do Not

- Add any telescope pointing/scheduling/control code path — ever.
- Add a second LLM call per event without flagging the cost impact first.
- Build V2/V3 scope (dashboard, multi-org accounts, confidence scoring,
  audit export, scheduling integration, SkyPortal/Treasure Map) into the
  MVP, even if it looks like a quick add.
- Introduce a vector DB or RAG pattern for retrieval.

## Current Status

Days 1-5 complete (see `DAY1_CHECKLIST.md` / `DAY2_3_CHECKLIST.md` /
`DAY4_5_CHECKLIST.md` for detail). Day 1: GCN Kafka listener subscribes
successfully to all 4 topics; fixtures script fetched 10 real O3 CBC and
10 real O4 CBC superevents from GraceDB, each with metadata + a real
multi-order FITS skymap. Day 2: `evidence/skymap.py` parses those real
skymap fixtures correctly (probability sums to ~1.0, point-in-region test
verified); `evidence/galaxies.py` cross-matches against GLADE+ via
VizieR — filtering/ranking logic verified against a mocked catalog
response because VizieR itself was down for the whole session (confirmed
live: our `CatalogUnavailableError` path correctly caught the real outage
instead of silently returning zero galaxies — retest against a live,
working VizieR call before trusting this in the Day 13 validation
harness). Day 3: `evidence/visibility.py` + `config/sites.yaml` compute
real, physically sensible visibility windows for a fixture event's peak
position across 3 sites (verified by hand against raw altitude/night
arrays). Day 4: `evidence/coincidence.py` combines GraceDB's own
`em_type`/`time_coinc_far`/`space_coinc_far` fields (verified null on a
real fixture, as expected) with an independent Δt-window +
credible-region check (verified against synthetic candidates). Day 5:
`storage/models.py` + `storage/db.py` (SQLAlchemy 2.0, `Event` /
`EvidenceRecord` / `Verdict`) verified end-to-end against in-memory
SQLite — real Day 2-4 evidence dataclasses stored and round-tripped
(including the frozenset-serialization edge case), verdict re-evaluation
chaining confirmed (`superseded_by`); **not yet tested against real
Postgres** (none available in this dev environment — see Known Gotchas).
`healpy` is replaced by `astropy-healpix` throughout (see Known Gotchas).
Days 6-9 (see `DAY6_9_CHECKLIST.md`): `llm/client.py` (provider-agnostic
interface, Anthropic adapter, Gemini stub), `llm/tools.py` (tool contracts
wrapping the Day 2-4 evidence functions, session-scoped evidence IDs),
`llm/reasoning.py` (agentic loop, MAX_TOOL_ROUNDS=8 cap with forced-verdict
fallback — the "one call" design question is now settled, see LLM Reasoning
Core), and `llm/verdict.py` (citation extraction/validation + one-
transaction persistence). All verified offline via a scripted FakeLLMClient
driving real tools against real fixtures; **the live Anthropic call path is
unverified — no API key in this environment**. Days 10-11 (see
`DAY10_11_CHECKLIST.md`): FastAPI app factory with injected engine + LLM
client, org-scoped API-key auth (SHA-256-hashed keys, ops_user <
infra_admin roles, bootstrap via `scripts/create_api_key.py`), read
endpoints (events, detail, verdict history, evidence audit, verdict detail
with resolved citations), and POST /events/{id}/reevaluate (fresh session,
prior verdict preserved + chained). Verified via TestClient (full auth
matrix, 404/409/422 paths, re-eval chain over HTTP) and a real uvicorn
boot serving /openapi.json. Days 12-14 (see `DAY12_14_CHECKLIST.md`):
`notify/` (Slack webhook + SMTP fan-out, failure-isolated, wired into
re-evaluation; verified with fake transports — no live Slack/SMTP creds),
outage hardening (listener survives malformed payloads; GLADE query
retries once — verified against the still-live VizieR outage), the Day 13
validation harness (`tests/validation/run_harness.py`: 20/20 fixtures
end-to-end in scripted mode, all citations valid, 3.5-66s/event), and
README.md. **MVP is code-complete; the remaining gaps are all
environment-blocked**: live LLM run (no API key), live GLADE retest
(VizieR outage), real-Postgres retest (no server), live Slack/SMTP test
(no creds), counterpart-accuracy criterion (fixture set has no
counterpart events). Committed through Day 14.