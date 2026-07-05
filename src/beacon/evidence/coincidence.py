"""
Day 4: multi-detector coincidence checks. Combines two structured evidence
sources rather than one:

1. GraceDB's own `em_type`/`time_coinc_far`/`space_coinc_far` fields — LVK's
   low-latency EM-follow-up pipeline already cross-matches every superevent
   against external (gamma-ray/neutrino) triggers and stores the result
   directly on the superevent record (null when no match was found). This
   is free, structured, and already present in every fetched fixture — see
   `gracedb_coincidence_from_superevent()`.
2. An independent temporal + spatial check against a caller-supplied list of
   external-trigger candidates (e.g. IceCube notices buffered from the Day 1
   GCN Kafka listener) — see `find_coincidences()`. This is a simplified
   Δt-window + credible-region-membership check, not the full RAVEN
   significance/FAR combination LVK's own pipeline uses internally.
"""
from __future__ import annotations

from dataclasses import dataclass

from beacon.evidence.skymap import CredibleRegion

# Standard coincidence windows used by LVK's own external-trigger search
# (RAVEN): short-GRB-like searches use ~60-1000s, GW-neutrino (HEN) searches
# commonly use ±500s. Not a physical constant — pick per messenger type.
DEFAULT_TIME_WINDOW_SECONDS = 500.0


@dataclass(frozen=True)
class ExternalTriggerCandidate:
    """A single candidate external (non-GW) detection to test for
    coincidence, however sourced (live GCN Kafka stream, GraceDB external
    event, archive query)."""

    source: str  # "IceCube", "Fermi-GBM", "Swift-BAT", ...
    external_id: str
    gpstime: float
    ra_deg: float | None = None
    dec_deg: float | None = None


@dataclass(frozen=True)
class CoincidenceMatch:
    evidence_id: str
    superevent_id: str
    source: str
    external_id: str
    time_offset_seconds: float
    within_credible_region: bool | None  # None if candidate reported no position


@dataclass(frozen=True)
class CoincidenceEvidence:
    evidence_id: str
    superevent_id: str
    gracedb_em_type: str | None  # graceid of the externally-matched event, if any
    gracedb_time_coinc_far: float | None  # Hz — lower is more significant
    gracedb_space_coinc_far: float | None
    independent_matches: list[CoincidenceMatch]


def gracedb_coincidence_from_superevent(
    superevent: dict,
) -> tuple[str | None, float | None, float | None]:
    """Extract LVK's own already-computed external-trigger coincidence
    result from a superevent record (as returned by GraceDb.superevent()
    or saved to fixtures/<run>/<id>/superevent.json)."""
    return (
        superevent.get("em_type"),
        superevent.get("time_coinc_far"),
        superevent.get("space_coinc_far"),
    )


def find_coincidences(
    superevent_id: str,
    superevent_t0_gps: float,
    evidence_id_prefix: str,
    candidates: list[ExternalTriggerCandidate],
    credible_region: CredibleRegion | None = None,
    time_window_seconds: float = DEFAULT_TIME_WINDOW_SECONDS,
) -> list[CoincidenceMatch]:
    """Keep only candidates within `time_window_seconds` of the superevent's
    t_0, and note whether each also falls inside the skymap's credible
    region (when both a region and a candidate position are available)."""
    matches = []
    for i, candidate in enumerate(candidates):
        offset = candidate.gpstime - superevent_t0_gps
        if abs(offset) > time_window_seconds:
            continue

        within_region = None
        if (
            credible_region is not None
            and candidate.ra_deg is not None
            and candidate.dec_deg is not None
        ):
            within_region = credible_region.contains(candidate.ra_deg, candidate.dec_deg)

        matches.append(
            CoincidenceMatch(
                evidence_id=f"{evidence_id_prefix}-{i}",
                superevent_id=superevent_id,
                source=candidate.source,
                external_id=candidate.external_id,
                time_offset_seconds=offset,
                within_credible_region=within_region,
            )
        )
    return matches


def gather_coincidence_evidence(
    superevent: dict,
    evidence_id: str,
    candidates: list[ExternalTriggerCandidate] | None = None,
    credible_region: CredibleRegion | None = None,
    time_window_seconds: float = DEFAULT_TIME_WINDOW_SECONDS,
) -> CoincidenceEvidence:
    superevent_id = superevent["superevent_id"]
    em_type, time_far, space_far = gracedb_coincidence_from_superevent(superevent)

    independent_matches = (
        find_coincidences(
            superevent_id=superevent_id,
            superevent_t0_gps=superevent["t_0"],
            evidence_id_prefix=f"{evidence_id}-match",
            candidates=candidates,
            credible_region=credible_region,
            time_window_seconds=time_window_seconds,
        )
        if candidates
        else []
    )

    return CoincidenceEvidence(
        evidence_id=evidence_id,
        superevent_id=superevent_id,
        gracedb_em_type=em_type,
        gracedb_time_coinc_far=time_far,
        gracedb_space_coinc_far=space_far,
        independent_matches=independent_matches,
    )
