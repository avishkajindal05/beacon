"""
Day 2: cross-match a skymap's credible region against the GLADE+ galaxy
catalog (VII/291/gladep on VizieR) to produce a ranked, structured list of
candidate host-galaxy evidence records.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import numpy as np
import astropy.units as u
from astropy.coordinates import SkyCoord
from astroquery.vizier import Vizier

from beacon.evidence.skymap import SkymapEvidence

log = logging.getLogger("beacon.evidence.galaxies")

GLADE_CATALOG_ID = "VII/291/gladep"
GLADE_COLUMNS = ["GLADE+", "RAJ2000", "DEJ2000", "dL", "e_dL", "BMAG", "M*", "logRate"]


class CatalogUnavailableError(RuntimeError):
    """The galaxy catalog query failed or the service is unreachable — kept
    distinct from a query that legitimately succeeded with zero matching
    rows. VizieR has been observed returning HTTP 200 with an embedded
    QUERY_STATUS=ERROR VOTable (Postgres backend outage on their end) that
    astroquery silently turns into an empty TableList rather than raising —
    so a zero-table result is treated here as a failure, per PRD's
    non-functional requirement that catalog outages must degrade
    explicitly, never silently."""


@dataclass(frozen=True)
class GalaxyCandidate:
    evidence_id: str
    superevent_id: str
    catalog: str
    catalog_id: str
    ra_deg: float
    dec_deg: float
    distance_mpc: float | None
    distance_error_mpc: float | None
    abs_b_mag: float | None
    stellar_mass_1e10_msun: float | None
    log_merger_rate: float | None  # GLADE+'s own BNS-merger-rate proxy — primary ranking signal


def _masked_to_optional_float(row, column: str) -> float | None:
    value = row[column]
    return None if np.ma.is_masked(value) else float(value)


def find_candidate_galaxies(
    skymap: SkymapEvidence,
    superevent_id: str,
    evidence_id_prefix: str,
    credible_region_key: str = "90",
    max_distance_sigma: float = 3.0,
    row_limit: int = 2000,
) -> list[GalaxyCandidate]:
    """Query GLADE+ in a circle bounding the skymap's credible region, keep
    only galaxies that actually fall inside the (possibly non-circular)
    region and within `max_distance_sigma` of the skymap's distance
    estimate, and rank by GLADE+'s own merger-rate proxy (`logRate`)."""
    region = skymap.credible_regions[credible_region_key]
    center = SkyCoord(ra=skymap.max_prob_ra_deg * u.deg, dec=skymap.max_prob_dec_deg * u.deg)
    # Circle radius from equal-area equivalent, padded for irregular CR shape.
    radius_deg = float(np.sqrt(region.area_deg2 / np.pi)) * 1.5

    vizier = Vizier(columns=GLADE_COLUMNS, row_limit=row_limit)

    # One retry after a short backoff (Day 12 hardening): VizieR outages
    # observed in testing were sometimes backend blips, and a single retry
    # is cheap relative to losing the galaxy evidence for the event. Still
    # raises CatalogUnavailableError if both attempts fail — the reasoning
    # loop handles that as an explicit degraded state.
    result = None
    last_failure = None
    for attempt in (1, 2):
        try:
            result = vizier.query_region(
                center, radius=radius_deg * u.deg, catalog=GLADE_CATALOG_ID
            )
        except Exception as exc:
            last_failure = f"GLADE query via VizieR raised: {exc}"
        else:
            if len(result) > 0:
                break
            last_failure = (
                f"VizieR returned zero result tables for GLADE+ ({GLADE_CATALOG_ID}) "
                "around the skymap's peak-probability position — treating as a "
                "service/query failure, not as 'no galaxies in region'."
            )
        if attempt == 1:
            log.warning("GLADE query attempt 1 failed (%s); retrying once", last_failure)
            time.sleep(3)
    else:
        raise CatalogUnavailableError(last_failure)

    table = result[0]
    candidates: list[GalaxyCandidate] = []
    for i, row in enumerate(table):
        ra, dec = float(row["RAJ2000"]), float(row["DEJ2000"])
        if not region.contains(ra, dec):
            continue

        distance = _masked_to_optional_float(row, "dL")
        if (
            distance is not None
            and skymap.distance_mean_mpc is not None
            and skymap.distance_std_mpc
        ):
            sigma_offset = abs(distance - skymap.distance_mean_mpc) / skymap.distance_std_mpc
            if sigma_offset > max_distance_sigma:
                continue

        candidates.append(
            GalaxyCandidate(
                evidence_id=f"{evidence_id_prefix}-{i}",
                superevent_id=superevent_id,
                catalog="GLADE+",
                catalog_id=str(row["GLADE+"]),
                ra_deg=ra,
                dec_deg=dec,
                distance_mpc=distance,
                distance_error_mpc=_masked_to_optional_float(row, "e_dL"),
                abs_b_mag=_masked_to_optional_float(row, "BMAG"),
                stellar_mass_1e10_msun=_masked_to_optional_float(row, "M*"),
                log_merger_rate=_masked_to_optional_float(row, "logRate"),
            )
        )

    candidates.sort(
        key=lambda c: (c.log_merger_rate is None, -(c.log_merger_rate or float("-inf")))
    )
    return candidates
