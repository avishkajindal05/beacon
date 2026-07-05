"""
Day 1 deliverable: pull real archived LIGO/Virgo/KAGRA public superevents
(O3 and O4) from GraceDB and save each one's metadata + preferred skymap
locally as a fixture, for the skymap/galaxy-overlap validation suite
(PRD §16 acceptance criteria: 10 archived events).

Usage:
    python scripts/fetch_historical_fixtures.py --run O3 --group CBC --limit 10
    python scripts/fetch_historical_fixtures.py --run O4 --group CBC --limit 10

Corrected after live testing against GraceDB (see DAY1_CHECKLIST.md):
- GraceDB has no `group:` search facet. Group (CBC/Burst) is filtered
  client-side from the embedded preferred_event_data instead.
- `is_gw: True` currently matches zero superevents on the live deployment
  — dropped. `is_public: True` is also omitted: anonymous credentials only
  ever see public superevents, so it's redundant (verified: identical
  result count with/without it).
- Use GraceDB's own `runid:` facet (`runid: O3`, `runid: O4`) instead of
  computing a GPS time window manually.
- Anonymous GET /events/<graceid> requires auth even for public
  superevents (401 otherwise). Use the preferred_event_data already
  embedded in the superevent record instead of re-fetching the event.
- Skymap files are named after their pipeline (bayestar.fits.gz,
  LALInference.multiorder.fits, ...), not literally "skymap" — matched
  by extension instead.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ligo.gracedb.rest import GraceDb

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def find_skymap_filename(file_index: dict) -> str | None:
    """Pick the most recent multi-order FITS skymap if present, else any FITS file."""
    candidates = [f for f in file_index if f.endswith((".fits", ".fits.gz"))]
    if not candidates:
        return None

    def version(name: str) -> int:
        return int(name.split(",")[-1]) if "," in name else 0

    multiorder = [f for f in candidates if "multiorder" in f.lower()]
    pool = multiorder or candidates
    return sorted(pool, key=version)[-1]


def fetch_fixtures(run: str, group: str, limit: int, gdb: GraceDb) -> None:
    run_dir = FIXTURES_DIR / run
    run_dir.mkdir(parents=True, exist_ok=True)

    query = f"category: Production runid: {run}"
    count = 0
    for superevent in gdb.superevents(query):
        preferred = superevent.get("preferred_event_data") or {}
        if preferred.get("group") != group:
            continue

        sid = superevent["superevent_id"]
        event_dir = run_dir / sid
        event_dir.mkdir(exist_ok=True)

        with open(event_dir / "superevent.json", "w") as f:
            json.dump(superevent, f, indent=2)

        with open(event_dir / "preferred_event.json", "w") as f:
            json.dump(preferred, f, indent=2)

        file_index = gdb.files(sid).json()
        skymap_name = find_skymap_filename(file_index)
        if skymap_name:
            response = gdb.files(sid, skymap_name)
            with open(event_dir / skymap_name.split(",")[0], "wb") as f:
                f.write(response.read())
        else:
            print(f"  [warn] no skymap found for {sid}")

        print(f"  saved {sid} -> {event_dir}")
        count += 1
        if count >= limit:
            break

    print(f"\n{count} {run} {group} superevents saved to {run_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", choices=["O3", "O4"], default="O3")
    parser.add_argument("--group", default="CBC", help="CBC or Burst")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--service-url", default="https://gracedb.ligo.org/api/")
    args = parser.parse_args()

    gdb = GraceDb(service_url=args.service_url)  # anonymous access works for public alerts
    fetch_fixtures(args.run, args.group, args.limit, gdb)


if __name__ == "__main__":
    main()
