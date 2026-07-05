"""
Day 13: historical validation harness (PRD §16). Replays every archived
superevent under fixtures/ through the full pipeline — skymap parsing,
galaxy cross-match, visibility, coincidence, reasoning session, citation
check, persistence — and reports per-event latency against the <5 min
end-to-end target.

LLM selection:
- If ANTHROPIC_API_KEY is set (or LLM_PROVIDER resolves to a working
  provider), the real client is used and the verdict quality/accuracy
  columns are meaningful.
- Otherwise a deterministic ScriptedClient drives the same loop through a
  fixed evidence-gathering sequence and emits a verdict citing the real
  evidence IDs it collected. That validates the pipeline, latency, and
  citation plumbing — NOT ranking quality. The report header says which
  mode ran.

Accuracy caveat (PRD §16 "top-ranked target matches known counterpart"):
none of the 20 archived O3/O4 fixtures has a confirmed EM counterpart
(the only GW event with one is GW170817, outside our fixture set), so the
counterpart-match column is structurally N/A for this fixture set — the
criterion needs either GW170817 added as a fixture or a synthetic-
counterpart convention. Flagged in DAY12_14_CHECKLIST.md.

Usage:
    PYTHONPATH=src python tests/validation/run_harness.py [--limit N] [--db PATH]
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from beacon.llm.client import LLMClient, LLMResponse, LLMToolCall, get_client
from beacon.llm.reasoning import triage_event
from beacon.llm.tools import TriageContext
from beacon.llm.verdict import check_citations, persist_triage_result
from beacon.storage.db import get_engine, get_session, init_db
from beacon.storage.models import Event

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
LATENCY_TARGET_S = 300.0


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
    dirs = sorted(
        p for run in FIXTURES_DIR.iterdir() if run.is_dir()
        for p in run.iterdir() if p.is_dir() and (p / "superevent.json").exists()
    )
    return dirs[:limit] if limit else dirs


def find_skymap(event_dir: Path) -> Path | None:
    fits = sorted(event_dir.glob("*.fits")) + sorted(event_dir.glob("*.fits.gz"))
    return fits[0] if fits else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=None, help="Only run the first N fixtures")
    parser.add_argument("--db", default="sqlite:///:memory:", help="Database URL for results")
    args = parser.parse_args()

    live = bool(os.environ.get("ANTHROPIC_API_KEY"))
    print(f"Mode: {'LIVE LLM (' + os.environ.get('LLM_MODEL', 'claude-haiku-4-5') + ')' if live else 'SCRIPTED (pipeline/latency/citations only - not ranking quality)'}")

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
        rows.append((
            sid, status, f"{elapsed:.1f}s", str(result.tool_rounds),
            ",".join(f"{k}:{v}" for k, v in sorted(kinds.items())),
            f"citations valid={len(check['valid'])} unknown={len(check['unknown'])}",
        ))

    print(f"\n{'event':<12} {'status':<6} {'latency':<9} {'rounds':<7} {'evidence':<40} notes")
    print("-" * 110)
    for row in rows:
        print(f"{row[0]:<12} {row[1]:<6} {row[2]:<9} {row[3]:<7} {row[4]:<40} {row[5]}")

    n_ok = sum(1 for r in rows if r[1] == "OK")
    n_fail = sum(1 for r in rows if r[1] == "FAIL")
    print(f"\n{n_ok}/{len(rows)} OK, {n_fail} failed, latency target <{LATENCY_TARGET_S:.0f}s per event")
    print("Counterpart-accuracy column: N/A for this fixture set (no event has a "
          "confirmed EM counterpart; see harness docstring).")
    raise SystemExit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
