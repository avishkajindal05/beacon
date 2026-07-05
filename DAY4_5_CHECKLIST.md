# Day 4 & 5 Checklist — coincidence checks, storage layer

Status snapshot. Nothing below is committed to git yet.

## `src/beacon/evidence/coincidence.py` (Day 4)
- [x] Discovered GraceDB superevent records already carry LVK's own
  external-trigger coincidence result: `em_type` (matched external
  graceid, or null), `time_coinc_far`, `space_coinc_far`. Free,
  structured, zero extra network dependency — reused instead of building
  a new external-archive integration.
- [x] Verified live against a real fixture (`fixtures/O3/S200316bj`): all
  three fields are null, as expected (no gamma-ray/neutrino match was
  found for this event by LVK's own pipeline).
- [x] Confirmed individual event detail still 401s anonymously even for
  `group: External` events, and an anonymous `/events/?query=...` search
  also 401s — same auth wall as Day 1's GW preferred-event gotcha. Stuck
  to what's embedded in the superevent record rather than re-fetching.
- [x] Added an independent check (`find_coincidences`): Δt-window filter
  plus credible-region membership test, against a caller-supplied list of
  `ExternalTriggerCandidate` (source-agnostic — IceCube Kafka notices,
  GraceDB external events, whatever). Explicitly documented as a
  simplification of LVK's own RAVEN significance/FAR combination, not a
  replacement.
- [x] Verified with synthetic candidates against `S200316bj`'s real t_0
  and 90% credible region: an in-window/in-region candidate matches and
  is flagged in-region; an in-window/out-of-region candidate matches but
  is flagged out-of-region; an out-of-window candidate is correctly
  dropped entirely.

## `src/beacon/storage/` (Day 5)
- [x] Checked for local Postgres tooling: no `psql`, and while the Docker
  CLI is installed, `docker ps` fails — the Docker Desktop daemon itself
  isn't running (only its internal, stopped WSL distro exists, same
  situation as the `healpy`/WSL gotcha from Day 1-2). No live Postgres
  available to test against directly.
- [x] Built `storage/models.py`: SQLAlchemy 2.0 typed ORM —
  `Event` (superevent), `EvidenceRecord` (generic JSON-payload row per
  Day 2-4 evidence dataclass, keyed by that dataclass's own
  `evidence_id`), `Verdict` (ranked targets + `superseded_by` chaining for
  re-evaluation, per the requirement that re-evaluation must preserve the
  prior verdict rather than overwrite it).
- [x] Used the generic `JSON` column type, not Postgres-only `JSONB`,
  specifically so the same models run against SQLite for local
  verification and Postgres in production without changes.
- [x] Built `storage/db.py`: engine/session setup reading `DATABASE_URL`,
  falling back to in-memory SQLite when unset.
- [x] **Found and fixed a real bug before it shipped**: plain
  `sqlite:///:memory:` hands a fresh, empty database to each new
  connection — a naive engine would silently lose all data between
  separate `Session` objects (e.g. write in one request, read in the
  next). Fixed by pinning the in-memory fallback to a single connection
  via `StaticPool`.
- [x] **Found and fixed a second real bug**: `dataclasses.asdict()`
  alone does not fully JSON-serialize the evidence dataclasses —
  `SkymapEvidence.credible_regions` nests `CredibleRegion.pixels_by_level`,
  a `dict[int, frozenset[int]]`, and `asdict()` leaves `frozenset` values
  untouched (it only recurses into nested *dataclass* instances, not
  arbitrary containers). Replaced with a custom `_json_safe()` that
  recurses through dataclasses/dicts/lists/sets itself and converts
  frozensets to lists.
- [x] Verified end-to-end against in-memory SQLite with real data: loaded
  a real fixture's `superevent.json`, parsed its real skymap, computed
  real coincidence evidence, stored an `Event` + 2 `EvidenceRecord`s +
  2 `Verdict`s (the second superseding the first) in one process, then
  opened a **fresh session** and confirmed everything round-trips
  correctly — including the frozenset-in-JSON edge case and the
  `superseded_by` chain.
- [x] Added `DATABASE_URL` to `env.example` and `sqlalchemy`/`psycopg[binary]`
  to `requirements.txt`.

## Known follow-ups (not blocking, flagging for later days)
- **`storage/` has never been tested against real Postgres.** The `JSON`
  column type should behave identically (it's dialect-generic), but this
  needs confirming once Postgres is actually available — and `JSONB`
  should replace `JSON` at that point for indexing/containment queries.
- Galaxy cross-match (Day 2) still needs a live VizieR retest — unchanged
  from `DAY2_3_CHECKLIST.md`.
- `llm/client.py` (Day 6) is next.
- Nothing in this checklist is committed to git — all new/modified files
  are currently untracked or unstaged.
