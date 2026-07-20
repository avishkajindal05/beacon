"""
Day 13 / V2 Day 17: historical validation harness (PRD §16). Replays every
archived superevent under fixtures/ through the full pipeline — skymap
parsing, galaxy cross-match, visibility, coincidence, reasoning session,
citation check, persistence — and reports per-event latency against the
<5 min end-to-end target, plus a counterpart-accuracy check where a known
counterpart position exists.

LLM selection:
- If a working provider's API key is set (GEMINI_API_KEY — primary, V2;
  or ANTHROPIC_API_KEY — pinned, see CLAUDE.md), the real client from
  `get_client()` is used and the verdict quality/accuracy columns are
  meaningful.
- Otherwise a deterministic ScriptedClient drives the same loop through a
  fixed evidence-gathering sequence and emits a verdict citing the real
  evidence IDs it collected. That validates the pipeline, latency, and
  citation plumbing — NOT ranking quality. The report header says which
  mode ran.

Counterpart-accuracy check (PRD §16 "top-ranked target matches known
counterpart"): none of the original 20 O3/O4 fixtures has a confirmed EM
counterpart. GW170817 (fetched separately — see
`scripts/fetch_gw170817_fixture.py`, V2 Day 17) does: AT2017gfo / NGC 4993
at RA=197.45, Dec=-23.38 deg. For any fixture with a known counterpart in
`KNOWN_COUNTERPARTS`, the harness extracts the first evidence_id the
verdict cites, resolves its position from the collected evidence records,
and reports the angular separation to the true counterpart. Note this
checks whichever record the model cited *first* in its free-text
narrative, not a structured "rank 1" field — `llm/verdict.py`'s
`narrative_v1` payload doesn't parse ranks out of the text (see Day 9
docstring, "structured target parsing deferred"), so this is a reasonable
proxy, not an exact implementation of the PRD wording.

Usage:
    PYTHONPATH=src python tests/validation/run_harness.py [--limit N] [--db PATH]
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import astropy.units as u
from astropy.coordinates import SkyCoord

from beacon.llm.client import LLMClient, LLMResponse, LLMToolCall, get_client
from beacon.llm.reasoning import triage_event
from beacon.llm.tools import TriageContext
from beacon.llm.verdict import check_citations, extract_citations, persist_triage_result
from beacon.storage.db import get_engine, get_session, init_db
from beacon.storage.models import Event

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
LATENCY_TARGET_S = 300.0

# superevent_id -> (ra_deg, dec_deg) of the confirmed EM counterpart.
KNOWN_COUNTERPARTS = {
    "GW170817": (197.45, -23.38),  # AT2017gfo / NGC 4993
}


class ScriptedClient(LLMClient):
    """Deterministic stand-in: parse skymap -> coincidence + galaxies ->
    visibility at the real peak -> verdict citing the real collected IDs."""

    def __init__(self, ctx: TriageContext):
        self.ctx = ctx
        self.turn = 0

    def create(self, system, messages, tools=None, max_tokens=4096):
        self.turn += 1
        if self.turn == 1:
            calls = [LLMToolCall("t1", "parse_skymap", {})]
        elif self.turn == 2:
            calls = [
                LLMToolCall("t2", "check_coincidences", {}),
                LLMToolCall("t3", "find_candidate_galaxies", {"credible_region": "90"}),
            ]
        elif self.turn == 3:
            sky = self.ctx.skymap_evidence
            calls = [
                LLMToolCall(
                    "t4",
                    "compute_visibility",
                    {"ra_deg": sky.max_prob_ra_deg, "dec_deg": sky.max_prob_dec_deg},
                )
            ]
        else:
            citations = " ".join(
                f"[evidence: {record.evidence_id}]"
                for _, record in self.ctx.collected_records[:4]
            )
            return LLMResponse(
                f"Scripted verdict for {self.ctx.superevent_id}: peak-probability "
                f"region first. {citations}",
                [], "end_turn", 0, 0, [{}],
            )
        return LLMResponse("", calls, "tool_use", 0, 0, [{}])


def discover_fixtures(limit: int | None) -> list[Path]:
    """Event directories under fixtures/, in either layout: nested under an
    observing-run directory (fixtures/O3/<sid>/, the Day 1 O3/O4 fetches)
    or flat (fixtures/GW170817/, the V2 counterpart fixture — it isn't
    naturally part of a numbered observing run, so nesting it under a fake
    one would be misleading)."""
    dirs = set()
    for top in FIXTURES_DIR.iterdir():
        if not top.is_dir():
            continue
        if (top / "superevent.json").exists():
            dirs.add(top)
        for sub in top.iterdir():
            if sub.is_dir() and (sub / "superevent.json").exists():
                dirs.add(sub)
    ordered = sorted(dirs)
    return ordered[:limit] if limit else ordered


def find_skymap(event_dir: Path) -> Path | None:
    fits = sorted(event_dir.glob("*.fits")) + sorted(event_dir.glob("*.fits.gz"))
    return fits[0] if fits else None


def _record_position(record) -> tuple[float, float] | None:
    """Best-effort (ra_deg, dec_deg) for whichever evidence dataclass this
    is — galaxy candidates and skymap evidence use different field names."""
    for ra_attr, dec_attr in (("ra_deg", "dec_deg"), ("max_prob_ra_deg", "max_prob_dec_deg")):
        if hasattr(record, ra_attr):
            return getattr(record, ra_attr), getattr(record, dec_attr)
    return None


def check_counterpart(sid: str, result) -> str:
    """If this event has a known counterpart, resolve the first evidence_id
    the verdict cites and report the angular separation to it. Returns a
    short status string; '-' if this event has no known counterpart."""
    if sid not in KNOWN_COUNTERPARTS:
        return "-"

    cited = extract_citations(result.verdict_text)
    if not cited:
        return "no citations in verdict"

    records_by_id = {record.evidence_id: record for _, record in result.evidence_records}
    first = records_by_id.get(cited[0])
    if first is None:
        return f"first citation {cited[0]!r} unresolvable"

    position = _record_position(first)
    if position is None:
        return f"first citation {cited[0]!r} has no sky position"

    true_ra, true_dec = KNOWN_COUNTERPARTS[sid]
    sep = SkyCoord(*position, unit="deg").separation(SkyCoord(true_ra, true_dec, unit="deg"))
    return f"{sep.to_value(u.deg):.2f} deg from counterpart (via {cited[0]})"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=None, help="Only run the first N fixtures")
    parser.add_argument("--db", default="sqlite:///:memory:", help="Database URL for results")
    parser.add_argument(
        "--scripted",
        action="store_true",
        help="Force the deterministic ScriptedClient even if a provider key is set "
        "(e.g. to avoid burning a rate-limited free-tier quota)",
    )
    args = parser.parse_args()

    provider = os.environ.get("LLM_PROVIDER", "gemini").lower()
    key_env = "ANTHROPIC_API_KEY" if provider == "anthropic" else "GEMINI_API_KEY"
    live = bool(os.environ.get(key_env)) and not args.scripted
    if live:
        mode = f"LIVE LLM ({provider}/{os.environ.get('LLM_MODEL', '<default>')})"
    else:
        mode = "SCRIPTED (pipeline/latency/citations only - not ranking quality)"
    print(f"Mode: {mode}")

    engine = get_engine(args.db)
    init_db(engine)

    rows = []
    for event_dir in discover_fixtures(args.limit):
        sid = event_dir.name
        with open(event_dir / "superevent.json") as f:
            superevent = json.load(f)
        skymap = find_skymap(event_dir)
        if skymap is None:
            rows.append((sid, "SKIP", "-", "-", "-", "no skymap file"))
            continue

        ctx = TriageContext(superevent=superevent, skymap_path=skymap)
        client = get_client() if live else ScriptedClient(ctx)

        start = time.monotonic()
        try:
            result = triage_event(ctx, client)
            with get_session(engine) as s:
                persist_triage_result(s, superevent, result)
                s.get(Event, sid).skymap_path = str(skymap)
                s.commit()
        except Exception as exc:
            rows.append((sid, "FAIL", "-", "-", "-", f"{type(exc).__name__}: {exc}"))
            continue
        elapsed = time.monotonic() - start

        check = check_citations(result)
        kinds: dict[str, int] = {}
        for kind, _ in result.evidence_records:
            kinds[kind] = kinds.get(kind, 0) + 1
        status = "OK" if elapsed < LATENCY_TARGET_S and not check["unknown"] else "WARN"
        note = f"citations valid={len(check['valid'])} unknown={len(check['unknown'])}"
        counterpart = check_counterpart(sid, result)
        if counterpart != "-":
            note += f" | counterpart: {counterpart}"
        rows.append((
            sid, status, f"{elapsed:.1f}s", str(result.tool_rounds),
            ",".join(f"{k}:{v}" for k, v in sorted(kinds.items())),
            note,
        ))

    print(f"\n{'event':<12} {'status':<6} {'latency':<9} {'rounds':<7} {'evidence':<40} notes")
    print("-" * 110)
    for row in rows:
        print(f"{row[0]:<12} {row[1]:<6} {row[2]:<9} {row[3]:<7} {row[4]:<40} {row[5]}")

    n_ok = sum(1 for r in rows if r[1] == "OK")
    n_fail = sum(1 for r in rows if r[1] == "FAIL")
    print(f"\n{n_ok}/{len(rows)} OK, {n_fail} failed, latency target <{LATENCY_TARGET_S:.0f}s per event")
    if KNOWN_COUNTERPARTS:
        print(
            f"Counterpart-accuracy check ran against: {sorted(KNOWN_COUNTERPARTS)} "
            "(see 'counterpart:' in notes above). All other fixtures have no confirmed "
            "EM counterpart, so the criterion is still N/A for them individually — see "
            "harness docstring."
        )
    else:
        print("Counterpart-accuracy column: N/A for this fixture set (see harness docstring).")
    raise SystemExit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
