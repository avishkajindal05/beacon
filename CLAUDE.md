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
   This constraint is permanent — it does NOT change as V2 scope opens up.
2. **One LLM synthesis call per event** — not one call per pipeline stage.
   Cost predictability is a stated design goal (PRD §10). See "LLM
   Reasoning Core" below for how this interacts with agentic tool-calling.
3. **No RAG, no vector DB.** All retrieval is structured API/catalog
   queries (GraceDB, GLADE, astroplan). If you're reaching for embeddings
   or a vector store, stop — that's scope creep.
4. **No building/operating a detector. No real-time bidding for telescope
   time.** Out of scope indefinitely, not just for MVP.
5. **V2/V3 items are no longer blanket-forbidden** — see "V2 Scope — Now
   In Progress" below for exactly what's been pulled forward and why.
   Anything not explicitly listed there is still deferred; don't build it
   early because it looks like a quick add.

## V2 Scope — Now In Progress

MVP (Phase 1, Days 1-14) is code-complete. The project is moving into a
deliberately **narrow slice of V2**, not the full V2 scope from PRD §17.
Only the items below are in scope right now. Everything else in V2/V3
(multi-org account management, confidence scoring, audit log export,
scheduling integration, SkyPortal/Treasure Map) is still deferred — don't
build it just because it's adjacent to what's listed here.

1. **Local Postgres via Docker** — replace the in-memory SQLite dev
   fallback with a real local Postgres instance, running in Docker, for
   day-to-day development. This finally lets the Day 5 storage layer be
   verified against real Postgres (including switching the evidence JSON
   column to `JSONB`) instead of just SQLite. See "Local Dev Environment
   (Docker)" below for the concrete setup.
2. **Gemini as the primary LLM provider — Anthropic PINNED.** A funded
   `ANTHROPIC_API_KEY` isn't available yet, but a `GEMINI_API_KEY` is.
   Restructure `beacon.llm.client` so **Gemini Flash is the primary
   provider**, not the fallback — flip the roles described in the
   original architecture doc. See "LLM Provider — Gemini Primary,
   Anthropic Pinned" below for the concrete restructuring plan. The
   Anthropic adapter (`AnthropicClient`) stays in the codebase as-is,
   fully implemented, just not exercised live until it's unpinned — do
   not delete it, do not let it bit-rot silently either (keep it passing
   whatever offline/scripted tests it currently passes).
3. **Simple local dashboard** — a minimal, read-only local view of
   events/verdicts/evidence, for local use only (not the PRD §17 Phase 3
   multi-org dashboard UI). No auth beyond what already exists, no
   multi-org concerns, no new API surface beyond what `api/routes.py`
   already exposes. Purpose is purely "let me see triage output without
   curling the API by hand." Keep it to a single page hitting the
   existing read endpoints.
4. **SMTP notification — PINNED, do not build yet.** Slack webhook
   notification stays as-is (already implemented, verified against fake
   transport). SMTP/email notification is intentionally paused: don't
   wire real SMTP credentials, don't test against a live mail server,
   don't spend time on this until explicitly unpinned. The stubbed/fake
   path from Day 12 is sufficient for now.
5. **GW170817 counterpart fixture** — add GW170817 as an explicit
   fixture (via its G-prefixed graceid, NOT the standard `superevents()`
   query path used for the other 20 fixtures — see Known Gotchas) so the
   PRD §16 counterpart-accuracy acceptance criterion becomes testable
   instead of structurally N/A. This is a data/fixture task, not a new
   feature — reuse the existing `evidence/` and validation harness code
   paths unchanged. Task: extend
   `scripts/fetch_historical_fixtures.py` (or add a small sibling
   script) to pull GW170817 by its known graceid, store it alongside the
   other 20 fixtures, and confirm the harness's top-ranked target
   comparison logic runs against it end-to-end.

## Local Dev Environment (Docker)

Docker is available locally and is now the standard way to run Postgres
for development — this replaces the "no local/Docker Postgres available"
gotcha from Day 5 going forward. The steps below are the actual setup —
run them, don't just reference them.

**1. `docker-compose.yml` at the repo root** (create if not present yet):

```yaml
services:
  db:
    image: postgres:16
    restart: unless-stopped
    environment:
      POSTGRES_USER: beacon
      POSTGRES_PASSWORD: beacon_dev
      POSTGRES_DB: beacon
    ports:
      - "5432:5432"
    volumes:
      - beacon_pgdata:/var/lib/postgresql/data

volumes:
  beacon_pgdata:
```

**2. Start it:**
```bash
docker compose up -d
```

**3. Confirm it's healthy:**
```bash
docker compose ps
docker compose logs db --tail 20
```

**4. Update `.env`:**
```
DATABASE_URL=postgresql+psycopg://beacon:beacon_dev@localhost:5432/beacon
```
`storage/db.py`'s existing fallback logic (SQLite when `DATABASE_URL` is
unset) doesn't need to change — it just won't be exercised locally
anymore once this is set.

**5. Create the tables** (reuse whatever `storage/models.py` already
calls for SQLite — no migration framework like Alembic yet; that's a
separate, not-yet-scoped decision if/when schema changes need to ship
without data loss):
```bash
python -c "from beacon.storage.db import get_engine; from beacon.storage.models import Base; Base.metadata.create_all(get_engine())"
```

**6. Sanity check you're actually hitting Postgres, not the SQLite
fallback:**
```bash
docker compose exec db psql -U beacon -d beacon -c "\dt"
```
Expect to see `events`, `evidence_records`, `verdicts` (or whatever the
actual table names are) in the output.

**7. Stop/reset when needed:**
```bash
docker compose down          # stop, keep data
docker compose down -v       # stop, wipe the volume (fresh DB)
```

No separate Postgres download is needed — `docker compose up` pulls the
`postgres:16` image itself the first time it runs.

**Once the above is verified working:**
- Switch the evidence JSON column from generic `JSON` to Postgres's
  `JSONB` (already flagged as a Day 5 follow-up) and re-run the
  round-trip test that covers the `pixels_by_level`
  frozenset-serialization edge case.
- Update the Day 5 status notes: "verified against real Postgres"
  instead of "SQLite only, Postgres retest pending."

## LLM Provider — Gemini Primary, Anthropic Pinned

A funded `ANTHROPIC_API_KEY` isn't available yet. A `GEMINI_API_KEY` is
available now. Restructure the provider setup accordingly rather than
sitting blocked:

- **Anthropic is PINNED, not removed.** Don't delete `AnthropicClient` or
  its tests. Don't spend new effort on it. Don't wire real Anthropic
  calls or spend credit against it until it's explicitly unpinned. The
  vendor-independence design (PRD §10) is exactly what makes this safe —
  swapping which adapter is "primary" is a config change, not a rewrite.
- **Gemini becomes the primary provider.** Set `LLM_PROVIDER=gemini` and
  `GEMINI_API_KEY` in `.env`. The existing `GeminiClient` stub
  (previously "fallback only, NotImplementedError") needs to be
  implemented for real now — this is no longer a stub path, it's the
  main path every event's reasoning session runs through.
- **Implementing the Gemini adapter means translating tool-call shapes,
  not redesigning the reasoning loop.** Per the Day 6-9 gotcha, the
  codebase-canonical tool-schema format is Anthropic's. The Gemini
  adapter's job is to translate `beacon.llm.tools` contracts into
  Gemini's function-calling format on the way out, and translate
  Gemini's function-call responses back into the same structured records
  `llm/reasoning.py` and `llm/verdict.py` already expect on the way in.
  `reasoning.py`'s loop logic, `MAX_TOOL_ROUNDS = 8` cap, and
  forced-verdict-on-cap behavior don't change — only the adapter layer
  does.
- **Groq stays as secondary fallback**, still a stub, still not
  prioritized — implement it after Gemini is verified working, not
  before.
- **Rate-limit awareness**: Gemini's free tier (Flash/Flash-Lite) is
  generous enough for the 8-round tool loop (high TPM ceiling) — don't
  add artificial round-limiting or caching workarounds for rate limits
  unless a live run actually hits them.
- **Once Gemini is live and verified**: update the "Functional
  Requirements → Where They Live" table (item 6) and the Day 6-9 status
  notes to say "verified against live Gemini," and update the sprint
  plan's "Live LLM API run end-to-end" row to point at Gemini instead of
  Anthropic.

## Who This Is For (shapes design decisions)

| Persona | Role | What they need from the system |
|---|---|---|
| **Mara** | On-shift ops astronomer (primary user) | Fast, defensible, human-readable shortlist within minutes. Must be able to see *why* each target is ranked where it is. |
| **Dev** | Infra/integration lead | Documented API, org-scoped auth, low-maintenance, auditable — not a black box he has to babysit. |
| **Priya** | Ops director / budget owner | Demonstrated accuracy against historical events before she signs off on spend. |

When in doubt about an output-format or API-design choice, default to what
serves Mara (clarity + defensibility) and Dev (auditability) over
cleverness. The local dashboard (see V2 scope above) should be built with
Mara's "why is this ranked here" need in mind, even though it's a
throwaway local tool for now.

## Architecture & Stack

Python monolith. FastAPI (API layer) + PostgreSQL (evidence/verdict
storage, now run locally via Docker — see above) + Celery (async evidence
gathering). Domain libraries: astropy, astropy-healpix, astroquery
(GLADE), astroplan (visibility). Ingestion: gcn-kafka, ligo-gracedb.

LLM calls go through **one** abstracted interface (`beacon.llm.client`) —
**Gemini Flash primary, Groq as secondary free-tier fallback, Anthropic
(Claude Haiku) PINNED** (see "LLM Provider — Gemini Primary, Anthropic
Pinned" below for why and how). Never call a provider SDK directly from
application code. This exists specifically so swapping providers is a
config change, not a refactor (PRD §10, vendor independence) — the
Gemini-primary switch below is exactly that kind of config change, not a
rewrite, which is the whole point of having built the abstraction this
way.

## Target Repo Layout

```
beacon/
  beacon_prd.md
  CLAUDE.md
  requirements.txt        .env.example
  docker-compose.yml       # local Postgres (V2 — new)
  src/beacon/
    ingestion/             # GCN Kafka listener → auto-triage    (Day 1 + V2 autonomous — done)
    pipeline/
      tasks.py                # alert → skymap → triage → persist → notify (V2 — done)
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
    notify/                      # Slack (live) / email (stubbed+pinned) on new verdict (Day 12 — done, SMTP pinned)
    dashboard/                    # simple local read-only view (V2 Day 18 — done)
      index.html                    # single static page, own JS, no build step
  scripts/
    fetch_historical_fixtures.py   # done, Day 1
    fetch_gw170817_fixture.py       # V2 Day 17 counterpart fixture — done
    create_api_key.py               # bootstrap org-scoped keys (Day 10 — done)
  fixtures/                        # O3/O4 events pulled from GraceDB + GW170817 (V2 — done)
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
  GW170817 specifically is fetched by its known G-prefixed graceid, not
  through the `superevents()` search path used for the other 20 fixtures
  (see Known Gotchas and the V2 GW170817 task above).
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
  via `DATABASE_URL` (`postgresql+psycopg://...`) — now run locally via
  Docker (see "Local Dev Environment" above); falls back to in-memory
  SQLite only if `DATABASE_URL` is unset.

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

- **No local or Docker Postgres was available in the original dev
  environment** — `storage/models.py` and `storage/db.py` were verified
  against an **in-memory SQLite** database instead. This is now resolved
  going forward — see "Local Dev Environment (Docker)" above — but
  don't assume old test runs were against real Postgres; they weren't,
  until the V2 Docker setup is completed and the retest is done.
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
  come back as JSON lists, not an error. Re-run this specific test once
  Postgres/`JSONB` is in place (V2) — don't assume it behaves identically
  without checking.

Hard-won from Day 6-9:

- **No `ANTHROPIC_API_KEY` (or `ant` CLI profile) exists in this dev
  environment** — the whole LLM layer is verified offline with a scripted
  `FakeLLMClient` driving the real reasoning loop and real evidence tools
  against real fixtures. The `AnthropicClient` adapter itself (SDK call,
  content-block parsing, prompt-cache header) has **never made a live
  API call**, and Anthropic is now explicitly **pinned** (see "LLM
  Provider — Gemini Primary, Anthropic Pinned") — don't chase a live
  Anthropic run until it's unpinned. A `GEMINI_API_KEY` **is** available;
  do one end-to-end run against real Gemini before the Day 13 validation
  harness instead.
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
- **Gemini/Groq were originally stubs** — `LLM_PROVIDER=gemini` used to
  fail loudly with NotImplementedError. This is now being implemented
  for real, Gemini first (see "LLM Provider — Gemini Primary, Anthropic
  Pinned"), since Anthropic is pinned and a `GEMINI_API_KEY` is
  available. Implementing it means translating the Anthropic tool-schema
  shape (the codebase-canonical format) in the adapter, nowhere else —
  `reasoning.py` and `verdict.py` stay untouched. Groq remains a stub
  until Gemini is verified working.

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
  events per org. Multi-org data isolation is still V2/V3 scope, don't
  build it early.

Hard-won from V2 Days 15-18:

- **Docker Desktop's daemon has to be launched, not just installed** — the
  CLI (`docker`, `docker compose`) was present but `docker ps` failed with
  a named-pipe connection error until `Docker Desktop.exe` itself was
  started and given ~15s to bring the daemon up. `docker-compose.yml` +
  `docker compose up -d` then worked immediately once the daemon
  responded — Postgres 16 confirmed healthy, all 4 tables
  (events/evidence_records/verdicts/api_keys) present via `psql \dt`.
- **`JSON().with_variant(JSONB, "postgresql")`** is the correct
  SQLAlchemy idiom to get real `JSONB` on Postgres while keeping the same
  models running on SQLite (which has no `JSONB`) — confirmed via column-
  type introspection (`inspect(engine).get_columns(...)` reports `JSONB`
  on the Postgres connection) and a full round-trip including the
  frozenset-in-`pixels_by_level` edge case from Day 5.
- **`google-genai` is the current SDK** (not the older
  `google-generativeai`). Function calling: tool schemas map almost 1:1
  (`input_schema` → `FunctionDeclaration.parameters`, same JSON-schema
  dict) but **`FunctionResponse` must be re-sent keyed by name, not just
  id** — unlike Anthropic's `tool_result` (id-only), so the adapter has to
  remember call_id → function name for the session (`GeminiClient._call_names`).
- **`gemini-2.5-flash` (and `-lite`) return 404 "no longer available to
  new users"** despite appearing in `client.models.list()` — use the
  `gemini-flash-latest` alias instead, which tracks whatever Google's
  current recommended flash model actually is (resolved to
  `gemini-3.5-flash` at time of testing).
- **This API key's free tier is far tighter than assumed** — the original
  "generous enough, don't add rate-limit workarounds" assumption in this
  file was wrong. Hit a hard 429 (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`,
  limit **20 requests/day**) after ~2 full 8-round triage sessions plus a
  few exploratory calls — and that limit is **per-model**, but every
  other available flash-tier model (`gemini-2.0-flash`, `-flash-lite`)
  was *also* already exhausted the same day, and `gemini-2.5-flash`/
  `-flash-lite` 404 outright (previous bullet). Practical effect: budget
  for roughly one full validation-harness-scale live session per day on
  the free tier; use `tests/validation/run_harness.py --scripted` for
  everything else. This is a real operational constraint, not a code bug
  — don't try to "fix" it with retries/backoff beyond what's already
  there.
- **The first live Gemini run found two real bugs**, both fixed and
  re-verified:
  1. The forced final-verdict call (after `MAX_TOOL_ROUNDS` is hit) used
     `DEFAULT_MAX_TOKENS = 4096`, which truncated the narrative mid-
     citation once ~300 galaxy candidates had accumulated in context.
     Bumped to 8192 (tool-calling rounds barely use this budget; only the
     final narrative needs the headroom).
  2. `llm/verdict.py`'s citation regex treated `[evidence: id1, id2, id3]`
     (a real pattern the model produces) as one malformed ID instead of
     three valid ones, silently flagging correct citations as unknown.
     Fixed by splitting each bracket's contents on commas.
- **GraceDB has no record of GW170817 at all** — the "superevent"
  concept postdates O2 (introduced for O3 in 2019), so every
  `gpstime`/`t_0`-range query against `runid: O2` (or any category)
  returns zero rows (verified live). The individual-event graceid **does**
  exist (`G298048`, confirmed via GWOSC's public event API,
  `https://gwosc.org/eventapi/json/GWTC-1-confident/GW170817/v3/`) but
  both `GET /events/G298048` and its `/files/` listing 401 anonymously —
  the same auth wall as every other individual-event gotcha, just also
  blocking `/files/` this time (the O3/O4 fixtures never needed that
  endpoint directly). Sourced the real, official skymap instead from
  LIGO's public GWTC-1 skymap data release (DCC `LIGO-P1800381`,
  anonymously downloadable, no GraceDB involved) — see
  `scripts/fetch_gw170817_fixture.py`.
- **O1/O2-era public skymaps use a different FITS format** than every
  O3/O4 fixture so far: a flat, fixed-`NSIDE` HEALPix map (`PROB` column,
  already a probability mass, NESTED ordering, IMPLICIT indexing — row
  `i` *is* nested pixel `i`) with **no `UNIQ` column at all**, vs. the
  multi-order (MOC) `UNIQ`/`PROBDENSITY` format every previous fixture
  used. `evidence/skymap.py::parse_skymap` would have raised `KeyError`
  on `table["UNIQ"]` — fixed by auto-detecting the format (presence of a
  `UNIQ` column) and treating a flat map as a single-level multi-order
  map internally, so every downstream consumer (`CredibleRegion.contains()`,
  galaxy cross-match, the reasoning loop) works unchanged. Verified
  against the real GW170817 skymap: 90% CR area **16.16 deg²** matches
  the published GWTC-1 value, and the real counterpart (AT2017gfo/NGC
  4993) genuinely falls inside that 90% region.
- **The VizieR/GLADE+ outage from Day 2 has resolved** — real galaxy
  cross-matches (hundreds of candidates) returned successfully across
  many O3/O4/GW170817 fixtures during both the live Gemini run and the
  scripted harness re-run. The `CatalogUnavailableError` retry path is
  still there and still correct; it just isn't the common case anymore.
- **The Day 18 dashboard is now verified in a real browser** — Playwright
  + Chromium (`pip install playwright && python -m playwright install
  chromium`; Chromium lands in `~/AppData/Local/ms-playwright/`). A
  driver boots the real API against real Postgres, serves the static
  page, enters creds → Connect → selects GW170817, asserts the rendered
  DOM (22 event rows, verdict + evidence cards, no `undefined` leaks),
  and screenshots it. The warm cream/serif layout, the terracotta inline
  `[evidence: …]` citation highlighting, the current/superseded verdict
  badges, and the expandable evidence payloads all render correctly. The
  earlier DOM-stub verification stands as the fast/offline check; this is
  the real-browser confirmation that supersedes the "do a manual
  once-over" caveat.

Hard-won from V2 autonomous pipeline:

- **The autonomous path is `beacon.pipeline.tasks.triage_alert`** — the
  Day 1 listener TODO (`from beacon.pipeline.tasks import triage_event`)
  is now real. `gcn_listener` dispatches each non-retraction GW alert
  with a skymap to a `ThreadPoolExecutor` (max_workers=2) so a slow
  reasoning session never blocks the Kafka consumer from polling. The
  full flow is alert → normalize to a superevent-shaped dict → decode
  the base64 skymap from `event.skymap` → reasoning session via
  `get_client()` (Gemini) → persist verdict + evidence → notify. Set
  `BEACON_AUTO_TRIAGE=0` to fall back to log-only.
- **`igwn.gwalert` embeds its skymap as base64 in `event.skymap`** — the
  decoded bytes are the multi-order FITS file (astropy auto-detects gzip
  by magic number, so one `.multiorder.fits` extension is fine either
  way). Decoded skymaps are written to `fixtures/_live/` (gitignored,
  regenerated at runtime, not fixtures to commit). Some early
  PRELIMINARY notices legitimately have no skymap yet — that returns
  None and is skipped, not an error.
- **The alert has no GraceDB `category` and its time is ISO, not GPS** —
  `alert_to_superevent()` normalizes: ISO `event.time` → GPS via
  `astropy.time.Time(...).gps`, `category` defaulted to `"Production"`,
  and LVK's `external_coinc` block mapped into the same
  em_type/time_coinc_far/space_coinc_far fields the fixtures use, so
  nothing downstream needs an alert-specific path.
- **Autonomous triage burns Gemini quota fast** — ~8 LLM calls per
  session × the free tier's ~20 requests/day ≈ two auto-triaged alerts
  per day before a 429. The wiring was verified end-to-end with a
  scripted client against a synthesized alert carrying a *real*
  base64-embedded fixture skymap (decoded byte-identically, full
  reasoning loop, real 325-galaxy GLADE cross-match, persisted to real
  Postgres with `skymap_path` set) — deterministic, no quota spent. A
  live-Gemini triage triggered by a *real* Kafka alert hasn't been
  observed yet (needs a real alert to arrive *and* spare quota), but
  every component on that path is individually verified live.
- **Re-evaluation-readiness is handled**: `triage_alert` sets
  `Event.skymap_path` after persisting, so an auto-triaged event can
  later be re-evaluated via `POST /events/{id}/reevaluate` without the
  409-missing-skymap_path error from the Day 10-11 gotcha.

## Functional Requirements → Where They Live

| # | Requirement (PRD §9) | Module | Sprint day |
|---|---|---|---|
| 1 | Ingest GW + neutrino alerts | `ingestion/` + `pipeline/` | 1 (done); **now autonomous (V2)** — a live GW alert with a skymap is auto-triaged end-to-end (alert → verdict → notification), no human in the loop; see Known Gotchas |
| 2 | Parse VOEvent/JSON + HEALPix skymaps | `evidence/skymap.py` | 2 (done) |
| 3 | Galaxy catalog cross-match | `evidence/galaxies.py` | 2 (done — **live GLADE retest now passed**, V2 Day 16-17: the VizieR outage from Day 2 has resolved, hundreds of real galaxies returned across many fixtures; see Known Gotchas) |
| 4 | Telescope visibility windows | `evidence/visibility.py` | 3 (done) |
| 5 | Coincidence checks | `evidence/coincidence.py` | 4 (done) |
| 6 | Agentic reasoning loop | `llm/reasoning.py` | 7-8 (done — verified offline with scripted fake provider; **now also verified live against real Gemini**, V2 Day 16 — see Known Gotchas. Live Claude call still unverified/pinned, no funded key) |
| 7 | Ranked, explained, cited verdict | `llm/verdict.py` | 9 (done — citation extraction/validation + persistence verified) |
| 8 | Documented, org-scoped REST API | `api/` | 10 (done — auth matrix verified via TestClient + real uvicorn boot) |
| 9 | Manual re-evaluation | `api/routes.py` | 11 (done — new verdict, prior preserved + chained, verified over HTTP) |
| 10 | Slack/email notification | `notify/` | 12 (done — Slack live-capable, failure-isolated fan-out; email/SMTP intentionally pinned, see V2 Scope) |
| 11 | Full evidence/verdict audit history | `storage/` + `api/routes.py` | 5, 11 (done — /verdicts + /evidence audit endpoints; Postgres retest now in progress, see V2 Scope) |
| — | **Autonomous ingestion → triage** | `pipeline/tasks.py` + `ingestion/gcn_listener.py` | V2 (done — live alert auto-triaged to a stored, cited verdict + notification; thread-pool dispatch keeps the consumer non-blocking; verified end-to-end with a real embedded skymap against real Postgres) |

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

## Suggested Sprint Plan (Track A, solo)

MVP (Days 1-14) is complete — see status below. V2 slice work continues
from Day 15.

| Day | Focus | Status |
|---|---|---|
| 1 | GCN Kafka listener + GraceDB historical fixtures | **Done** |
| 2 | HEALPix skymap parsing + GLADE galaxy cross-match | **Done** (galaxy cross-match logic verified via mocked catalog — see Known Gotchas) |
| 3 | Telescope visibility windows (astroplan) | **Done** |
| 4 | Multi-detector coincidence checks | **Done** |
| 5 | Evidence/verdict data model + Postgres storage | **Done** (verified on SQLite — see Known Gotchas) |
| 6 | LLM provider-agnostic client + tool contracts | **Done** (Anthropic adapter built and pinned — no funded key, not being exercised; Gemini being promoted from stub to primary — see V2 Scope) |
| 7 | Agentic reasoning loop v1 (decide what to gather) | **Done** (verified offline: fake provider driving real tools) |
| 8 | Reasoning loop v2 (sufficiency, confidence, citation enforcement) | **Done** (round cap + forced-verdict path + citation check verified) |
| 9 | Ranked, explained verdict generation | **Done** (narrative_v1 payload; structured target parsing deferred) |
| 10 | REST API: verdicts, event detail, org-scoped auth | **Done** |
| 11 | Re-evaluation endpoint + audit history | **Done** (re-eval is synchronous for MVP — move to Celery when the worker exists) |
| 12 | Slack/email notifications + outage-handling hardening | **Done** (Slack live-capable; SMTP pinned, see V2 Scope) |
| 13 | Validation harness: run all 10 fixtures end-to-end | **Done** (20/20 fixtures pass in scripted mode; live-LLM run pending API key) |
| 14 | Bug fixes, latency tuning to <5 min, docs, MVP wrap-up | **Done** (README.md; latency 3.5-66s/event scripted — excludes LLM inference) |
| 15 | Docker Postgres setup + retest storage layer against real Postgres | **Done** (JSONB confirmed via column-type introspection + full round-trip, incl. the frozenset edge case) |
| 16 | Implement `GeminiClient` as primary provider (real function-calling, tool-schema translation) + live end-to-end run | **Done** (live run against `gemini-flash-latest`; found + fixed 2 real bugs — see Known Gotchas) |
| 17 | GW170817 fixture fetch + counterpart-accuracy harness retest | **Done** (21/21 fixtures pass; counterpart check verified against the real EM counterpart position) |
| 18 | Simple local dashboard (read-only verdict/evidence viewer) | **Done** (CORS + full JSON-field contract verified against real Postgres data; **now also verified in real Chromium via Playwright** — screenshot confirms full render, see Known Gotchas) |
| 19 | Autonomous ingestion → triage pipeline (`pipeline/tasks.py`, listener rewired) + real-browser dashboard verification | **Done** (V2 — end-to-end alert→verdict→notify verified with a real embedded skymap; listener dispatches via thread pool, `BEACON_AUTO_TRIAGE` toggle) |
| — | Live Anthropic API run end-to-end | **Pinned — do not start** (blocked on funded key; superseded by Gemini as primary for now) |
| — | SMTP notification | **Pinned — do not start** |

## Acceptance Criteria Checklist (PRD §16)

- [x] Replayed historical GW alert → ranked, explained verdict in <5 min
      (20/20 fixtures at 3.5-66s each in scripted mode — **excludes real
      LLM inference time**; re-verify with a live key)
- [x] Across 10 archived O3/O4 events, top-ranked target matches/closely
      approximates the known counterpart location where one exists —
      **now testable** (V2 Day 17): GW170817 added as an explicit fixture
      (its skymap, not sourced via GraceDB — see Known Gotchas) with its
      real counterpart (AT2017gfo/NGC 4993, RA=197.45 Dec=-23.38)
      hardcoded in the harness's `KNOWN_COUNTERPARTS`. Verified in
      scripted mode: 2.33° separation between the skymap peak and the
      true counterpart (expected — scripted mode cites the first
      *collected* record mechanically, not a genuine ranked top target;
      see harness docstring). **A live-LLM run against GW170817
      specifically is still pending** — blocked by today's Gemini
      free-tier quota exhaustion (see Known Gotchas), not by missing
      code. The other 20 O3/O4 fixtures still have no confirmed EM
      counterpart, so the criterion remains individually N/A for them.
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
- Local Postgres runs via Docker (see "Local Dev Environment" above) —
  don't reintroduce a hard dependency on the SQLite fallback for anything
  beyond quick throwaway scripts.

## Do Not

- Add any telescope pointing/scheduling/control code path — ever. This
  is the one constraint that never opens up, V1 or V2.
- Add a second LLM call per event without flagging the cost impact first.
- Build V2/V3 scope beyond what's explicitly listed in "V2 Scope — Now In
  Progress" — multi-org account management, confidence scoring, audit
  log export, scheduling integration, SkyPortal/Treasure Map integration
  are all still out of scope.
- Wire real SMTP credentials or send a real email — SMTP is pinned.
- Make a live Anthropic API call or spend Anthropic credit — Anthropic is
  pinned. `AnthropicClient` stays in the codebase, just unused for now.
- Introduce a vector DB or RAG pattern for retrieval.

## Current Status

Days 1-14 (MVP) complete, and the full V2 slice (Days 15-18) is also
complete — see `DAY1_CHECKLIST.md` through `DAY12_14_CHECKLIST.md` for
MVP detail and `DAY15_18_CHECKLIST.md` for V2 detail.

- **Local Postgres via Docker (V2 Day 15) — done.** `docker-compose.yml`
  + real Postgres 16, `JSONB` confirmed via column introspection, full
  storage round-trip re-verified against it (including the Day 5
  frozenset-serialization edge case).
- **Gemini promoted to primary LLM provider, Anthropic pinned (V2 Day
  16) — done.** `GeminiClient` fully implemented against `google-genai`
  and verified with a real live triage session (real tool calls, real
  324-galaxy GLADE cross-match, real citations, zero unknown after
  fixing the two bugs the live run surfaced — see Known Gotchas).
  `AnthropicClient` untouched, still fully implemented, not exercised.
- **GW170817 counterpart fixture (V2 Day 17) — done.** Sourced from
  LIGO's public GWTC-1 skymap release (GraceDB has no record of this
  pre-O3 event at all), `evidence/skymap.py` extended to auto-detect and
  handle its flat/legacy FITS format, and the harness now checks the
  real counterpart position — 21/21 fixtures pass.
- **Simple local read-only dashboard (V2 Day 18) — done, and now verified
  in a real browser.** Single static page (`dashboard/index.html`), CORS
  added to the API for it, full JSON-field contract verified against real
  Postgres data, and — via Playwright + Chromium (V2 Day 19) — driven in
  an actual browser end-to-end (Connect → select event → assert
  DOM → screenshot). The earlier "no real browser available, do a manual
  check" caveat is closed.
- **Autonomous ingestion → triage (V2 Day 19) — done.** The Kafka
  listener is no longer log-only: each non-retraction GW alert with a
  skymap is dispatched (via a thread pool, so the consumer never blocks)
  to `pipeline/tasks.triage_alert`, which decodes the embedded skymap,
  runs the Gemini reasoning session, persists a cited verdict, sets
  `Event.skymap_path` for later re-evaluation, and fires notifications.
  Verified end-to-end with a synthesized alert carrying a real
  base64-embedded fixture skymap against real Postgres; `BEACON_AUTO_TRIAGE=0`
  falls back to log-only. A live-Gemini triage triggered by a *real*
  Kafka alert is the one thing not yet observed (needs a real alert to
  land plus spare quota) — every component on that path is verified live
  individually.
- SMTP notification — still explicitly pinned, not being worked.
- Live Anthropic API run — still explicitly pinned, superseded by
  Gemini as the live-LLM path.
- Live-LLM run against GW170817 specifically, and a real-Kafka-alert-
  triggered live auto-triage — both pending only on Gemini free-tier
  quota (≈20 requests/day, spent today), not on missing code.
