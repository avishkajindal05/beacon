"""
V2 Day 17: fetch GW170817 as an explicit counterpart-accuracy fixture
(PRD §16: "top-ranked target matches the known counterpart location where
one exists" — structurally untestable against the Day 1 O3/O4 fixtures
alone, since none of them has a confirmed EM counterpart).

Not the standard `fetch_historical_fixtures.py` path — GraceDB's
"superevent" concept postdates O2 (GW170817 is from 2017; superevents were
introduced for O3 in 2019), so `gdb.superevents()` search finds nothing in
that GPS window (verified live: every `gpstime`/`t_0` range query and
`runid: O2` returned zero rows). The individual-event graceid **does**
exist (`G298048`, confirmed via GWOSC's public event API) but
`GET /events/G298048` and its `/files/` listing both 401 anonymously —
same auth wall as every other Day 1/4 "individual event detail" gotcha,
just also blocking `/files/` this time (the O3/O4 fixtures never needed
per-event files since their skymaps came from the superevent's own
`files()` endpoint, which anonymous access does allow).

Source instead: LIGO's own public GWTC-1 skymap data release (DCC
LIGO-P1800381), which anonymously serves the real, official
`ligo-skymap-from-samples` FITS file — no GraceDB auth involved at all.

Usage:
    python scripts/fetch_gw170817_fixture.py
"""
from __future__ import annotations

import json
from pathlib import Path

import requests

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
SKYMAP_URL = "https://dcc.ligo.org/public/0157/P1800381/007/GW170817_skymap.fits.gz"

# Metadata confirmed via GWOSC's public event API
# (https://gwosc.org/eventapi/json/GWTC-1-confident/GW170817/v3/) since
# GraceDB has no reachable record for this pre-O3 event (see module
# docstring). GraceDB's own em_type/time_coinc_far/space_coinc_far fields
# don't exist for this event (it predates that automated cross-match), so
# they're left null here even though GW170817 is in fact the most famous
# real GW-gamma-ray coincidence on record (GRB 170817A, Fermi-GBM/INTEGRAL)
# — that coincidence isn't GraceDB-computed data, so it isn't fabricated
# into this fixture's coincidence fields.
SUPEREVENT_RECORD = {
    "superevent_id": "GW170817",
    "gw_id": "GW170817",
    "category": "Production",
    "t_0": 1187008882.4,
    "t_start": 1187008882.4 - 2.0,
    "t_end": 1187008882.4 + 2.0,
    "far": 1e-7 / (365.25 * 86400),  # published FAR: 1e-7 / yr, converted to Hz
    "em_type": None,
    "time_coinc_far": None,
    "space_coinc_far": None,
    "labels": ["ADVOK", "GWTC-1-confident"],
    "preferred_event_data": {
        "graceid": "G298048",
        "group": "CBC",
        "pipeline": "gstlal",
        "search": "AllSky",
        "gpstime": 1187008882.4,
        "far": 1e-7 / (365.25 * 86400),
        "instruments": "H1,L1,V1",
    },
    "source_note": (
        "Reconstructed from the public GWOSC event API + LIGO DCC "
        "LIGO-P1800381 skymap release, not from GraceDB (see script "
        "docstring) — this is not a raw GraceDB superevent.json dump like "
        "the other 20 fixtures."
    ),
}


def fetch_gw170817(overwrite: bool = False) -> None:
    event_dir = FIXTURES_DIR / "GW170817"
    event_dir.mkdir(parents=True, exist_ok=True)

    metadata_path = event_dir / "superevent.json"
    if metadata_path.exists() and not overwrite:
        print(f"  {metadata_path} already exists, skipping metadata write")
    else:
        with open(metadata_path, "w") as f:
            json.dump(SUPEREVENT_RECORD, f, indent=2)
        print(f"  wrote {metadata_path}")

    skymap_path = event_dir / "GW170817_skymap.fits.gz"
    if skymap_path.exists() and not overwrite:
        print(f"  {skymap_path} already exists, skipping download")
        return

    response = requests.get(SKYMAP_URL, timeout=60)
    response.raise_for_status()
    with open(skymap_path, "wb") as f:
        f.write(response.content)
    print(f"  downloaded {skymap_path} ({len(response.content)} bytes)")


if __name__ == "__main__":
    fetch_gw170817()
    print("\nGW170817 fixture ready at fixtures/GW170817/")
