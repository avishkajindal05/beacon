# Day 1 Checklist — GCN ingestion + historical fixtures

Status snapshot before changing `CLAUDE.md`. Nothing below is committed to git yet.

## Repo layout
- [x] `src/beacon/ingestion/gcn_listener.py` (+ `src/beacon/__init__.py`, `src/beacon/ingestion/__init__.py`)
- [x] `scripts/fetch_historical_fixtures.py`
- [x] `fixtures/` output directory (`fixtures/O3/`, `fixtures/O4/`)
- [x] `requirements.txt`, `env.example`, `.env` (gitignored), `.gitignore`

## Dependencies
- [x] Installed: `gcn-kafka`, `python-dotenv`, `astropy`, `ligo-gracedb`, `astroquery`, `astroplan`
- [x] Fixed `requirements.txt`: `gcn-kafka>=0.5` doesn't exist on PyPI (latest is 0.3.4) → pinned `>=0.3`
- [ ] `healpy` — **not installed**. No Windows wheel, fails building from source (no C toolchain/cfitsio). Not needed until Day 2 (skymap parsing). Needs a plan: WSL, conda-forge, or Docker for this dependency.

## GCN Kafka listener (`src/beacon/ingestion/gcn_listener.py`)
- [x] Connects with credentials already in `.env` (`GCN_CLIENT_ID` / `GCN_CLIENT_SECRET`)
- [x] Smoke-tested live: subscribes successfully to all 4 topics (`igwn.gwalert`, `ICECUBE_ASTROTRACK_GOLD`, `ICECUBE_ASTROTRACK_BRONZE`, `ICECUBE_CASCADE`)
- [ ] Not yet observed handling a real/mock alert end-to-end (none arrived in the smoke-test window — LVK mock alerts land roughly hourly)

## Historical fixtures script (`scripts/fetch_historical_fixtures.py`)
Rewritten in several places — the original GraceDB query logic was stale/wrong:
- [x] Fixed: GraceDB has **no `group:` search facet** — was causing HTTP 400s. Group (CBC vs. Burst) is now filtered client-side from `preferred_event_data`.
- [x] Fixed: `is_gw: True` currently matches **zero** superevents on GraceDB's live deployment — dropped it.
- [x] Fixed: replaced manual GPS-time window math with GraceDB's own `runid:` query facet (`runid: O3` / `runid: O4`) — simpler and correct.
- [x] Fixed: `GET /events/<graceid>` (individual event detail) requires auth even for public superevents → 401 anonymously. Now uses the already-public `preferred_event_data` embedded in the superevent record instead of re-fetching.
- [x] Fixed: skymap file detection was matching on the literal substring `"skymap"` in filenames, which never matches — real files are named after their pipeline (e.g. `bayestar.fits.gz`, `LALInference.multiorder.fits`). Fixed to match by extension.
- [x] Verified live: fetched **10 real O3 CBC superevents** and **10 real O4 CBC superevents** from GraceDB, each with `superevent.json`, `preferred_event.json`, and a real multi-order FITS skymap saved to disk.
- [x] Satisfies PRD §16 acceptance criteria (10 archived events) for both O3 and O4.

## Known follow-ups (not blocking Day 1, flagging for Day 2 planning)
- `healpy` install path on Windows is unresolved.
- Listener hasn't processed a real/mock GW alert payload yet (connectivity only).
- Nothing in this checklist is committed to git — all new files/dirs are currently untracked.
