"""
Day 6: tool contracts for the reasoning loop. Each tool wraps one Day 2-4
evidence-gathering function; every execution returns a JSON payload whose
claims all carry the underlying typed record's evidence_id, so the final
verdict's citations point at concrete stored records (PRD auditability
rule). The typed records themselves are accumulated on the TriageContext
for persistence by the reasoning loop — tools never write to the DB.

The schemas use the Anthropic tool shape ({name, description,
input_schema}) as the codebase-canonical format; non-Anthropic provider
adapters in client.py are responsible for translating.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from beacon.evidence.coincidence import ExternalTriggerCandidate, gather_coincidence_evidence
from beacon.evidence.galaxies import CatalogUnavailableError, find_candidate_galaxies
from beacon.evidence.skymap import SkymapEvidence, parse_skymap
from beacon.evidence.visibility import compute_visibility, load_sites
from beacon.storage.models import _json_safe

MAX_GALAXIES_SHOWN_TO_MODEL = 10  # all candidates are stored; the model sees the top N


@dataclass
class TriageContext:
    """Everything one triage session needs: the event under consideration,
    where its skymap lives, any buffered external-trigger candidates, plus
    accumulators for the typed evidence records each tool produces."""

    superevent: dict
    skymap_path: str | Path
    external_candidates: list[ExternalTriggerCandidate] = field(default_factory=list)
    sites_config_path: str | Path | None = None

    # Distinguishes evidence from different triage sessions of the same
    # event: evidence_id is a global primary key, and a re-evaluation runs
    # a fresh session whose per-kind counters would otherwise regenerate
    # the first session's IDs and collide on insert.
    session_token: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    skymap_evidence: SkymapEvidence | None = None  # cached after parse_skymap
    collected_records: list[tuple[str, object]] = field(default_factory=list)  # (type, record)

    @property
    def superevent_id(self) -> str:
        return self.superevent["superevent_id"]

    def _next_evidence_id(self, kind: str) -> str:
        n = sum(1 for k, _ in self.collected_records if k == kind) + 1
        return f"{self.superevent_id}-{self.session_token}-{kind}-{n:03d}"


TOOL_SCHEMAS: list[dict] = [
    {
        "name": "parse_skymap",
        "description": (
            "Parse this event's HEALPix probability skymap. Returns the "
            "peak-probability sky position, credible-region areas (50% and "
            "90%), and a luminosity-distance estimate. Must be called "
            "before find_candidate_galaxies (the galaxy search is bounded "
            "by the credible region)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "find_candidate_galaxies",
        "description": (
            "Cross-match the skymap's credible region against the GLADE+ "
            "galaxy catalog. Returns candidate host galaxies inside the "
            "region and within the distance estimate, ranked by GLADE+'s "
            "BNS-merger-rate proxy. Requires parse_skymap to have run "
            "first. May fail with a catalog-outage error — that is a "
            "service failure, not evidence of zero galaxies."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "credible_region": {
                    "type": "string",
                    "enum": ["50", "90"],
                    "description": "Which credible region to search (default 90).",
                }
            },
            "required": [],
        },
    },
    {
        "name": "compute_visibility",
        "description": (
            "Compute upcoming telescope visibility windows for a sky "
            "position across every configured observatory site. An empty "
            "window list for a site is a real result (the target can be "
            "genuinely unobservable from a site for days), not an error."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ra_deg": {"type": "number", "description": "Right ascension (J2000, degrees)."},
                "dec_deg": {"type": "number", "description": "Declination (J2000, degrees)."},
                "horizon_hours": {
                    "type": "number",
                    "description": "How far ahead to search (default 48h).",
                },
            },
            "required": ["ra_deg", "dec_deg"],
        },
    },
    {
        "name": "check_coincidences",
        "description": (
            "Check for temporally/spatially coincident external detections "
            "(gamma-ray, neutrino). Combines LVK's own already-computed "
            "coincidence fields from GraceDB with an independent time-"
            "window + credible-region check against buffered external "
            "alerts. Null GraceDB fields mean LVK's pipeline found no "
            "match — meaningful negative evidence."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]


def _run_parse_skymap(ctx: TriageContext, args: dict) -> dict:
    evidence = parse_skymap(
        ctx.skymap_path, ctx.superevent_id, ctx._next_evidence_id("skymap")
    )
    ctx.skymap_evidence = evidence
    ctx.collected_records.append(("skymap", evidence))
    return {
        "evidence_id": evidence.evidence_id,
        "max_prob_ra_deg": evidence.max_prob_ra_deg,
        "max_prob_dec_deg": evidence.max_prob_dec_deg,
        "distance_mean_mpc": evidence.distance_mean_mpc,
        "distance_std_mpc": evidence.distance_std_mpc,
        "credible_region_areas_deg2": {
            key: region.area_deg2 for key, region in evidence.credible_regions.items()
        },
    }


def _run_find_candidate_galaxies(ctx: TriageContext, args: dict) -> dict:
    if ctx.skymap_evidence is None:
        raise ToolSequencingError("parse_skymap must be called before find_candidate_galaxies")

    region_key = args.get("credible_region", "90")
    candidates = find_candidate_galaxies(
        ctx.skymap_evidence,
        ctx.superevent_id,
        evidence_id_prefix=ctx._next_evidence_id("galaxy"),
        credible_region_key=region_key,
    )
    for candidate in candidates:
        ctx.collected_records.append(("galaxy", candidate))
    return {
        "total_candidates": len(candidates),
        "credible_region": region_key,
        "top_candidates": [_json_safe(c) for c in candidates[:MAX_GALAXIES_SHOWN_TO_MODEL]],
    }


def _run_compute_visibility(ctx: TriageContext, args: dict) -> dict:
    sites = load_sites(ctx.sites_config_path) if ctx.sites_config_path else load_sites()
    results = []
    for site in sites:
        evidence = compute_visibility(
            site,
            ra_deg=args["ra_deg"],
            dec_deg=args["dec_deg"],
            superevent_id=ctx.superevent_id,
            evidence_id=ctx._next_evidence_id("visibility"),
            horizon_hours=args.get("horizon_hours", 48.0),
        )
        ctx.collected_records.append(("visibility", evidence))
        results.append(_json_safe(evidence))
    return {"sites": results}


def _run_check_coincidences(ctx: TriageContext, args: dict) -> dict:
    region = (
        ctx.skymap_evidence.credible_regions.get("90") if ctx.skymap_evidence else None
    )
    evidence = gather_coincidence_evidence(
        ctx.superevent,
        evidence_id=ctx._next_evidence_id("coincidence"),
        candidates=ctx.external_candidates,
        credible_region=region,
    )
    ctx.collected_records.append(("coincidence", evidence))
    return _json_safe(evidence)


class ToolSequencingError(RuntimeError):
    """The model called tools in an order that can't work (recoverable —
    reported back as a tool error so it can re-sequence)."""


_EXECUTORS = {
    "parse_skymap": _run_parse_skymap,
    "find_candidate_galaxies": _run_find_candidate_galaxies,
    "compute_visibility": _run_compute_visibility,
    "check_coincidences": _run_check_coincidences,
}


def execute_tool(name: str, args: dict, ctx: TriageContext) -> tuple[str, bool]:
    """Run one tool call. Returns (json_payload, is_error). Recoverable
    failures (bad sequencing, catalog outage) are reported to the model as
    tool errors rather than raised, so the reasoning session can adapt —
    e.g. proceed without galaxy evidence and say so in the verdict."""
    if name not in _EXECUTORS:
        return json.dumps({"error": f"unknown tool {name!r}"}), True
    try:
        return json.dumps(_EXECUTORS[name](ctx, args)), False
    except (ToolSequencingError, CatalogUnavailableError) as exc:
        return json.dumps({"error": str(exc)}), True
