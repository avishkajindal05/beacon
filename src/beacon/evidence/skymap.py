"""
Day 2 / V2 Day 17: parse an LVK HEALPix skymap FITS file into a
structured, typed evidence record — credible-region area, a point-in-region
test usable by galaxy cross-match, peak-probability sky position, and a
distance estimate.

Uses astropy-healpix, not healpy (see CLAUDE.md Known Gotchas: healpy has
no Windows wheel and fails to build from source in this environment).

Supports two on-disk skymap formats, auto-detected by column name:
- **Multi-order (MOC)**: `UNIQ` + `PROBDENSITY` columns, variable
  resolution — what O3/O4 pipelines (bayestar, LALInference multiorder)
  produce, and what every fixture through Day 13 used.
- **Flat, fixed-order**: `PROB` column (already a per-pixel probability,
  not a density) at one `NSIDE` from the FITS header, NESTED ordering,
  IMPLICIT indexing (row `i` *is* nested pixel `i`) — what O1/O2-era
  LIGO/Virgo public data releases use (discovered fetching GW170817's
  official skymap, `LIGO-P1800381`, for the V2 counterpart fixture: it
  has no `UNIQ` column at all and would otherwise crash `parse_skymap`
  with a `KeyError`). Treated as a single-level multi-order map internally
  (one level, `ah.nside_to_level(NSIDE)`) so every downstream consumer —
  `CredibleRegion.contains()`, galaxy cross-match, the reasoning loop —
  works unchanged regardless of which format the fixture came from.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import astropy.units as u
from astropy.table import Table
import astropy_healpix as ah


@dataclass(frozen=True)
class CredibleRegion:
    """A credible probability region, stored as native-resolution HEALPix
    pixels (a multi-order skymap mixes pixels from different levels, so
    membership is tracked per level rather than at one fixed resolution)."""

    prob_threshold: float
    area_deg2: float
    pixels_by_level: dict[int, frozenset[int]]

    def contains(self, ra_deg: float, dec_deg: float) -> bool:
        """Point-in-region test. A query point falls inside exactly one
        native pixel of the original tessellation, so checking the point's
        nested index at each level present in the region against that
        level's pixel set is sufficient — no need to reconcile resolutions."""
        for level, ipix_set in self.pixels_by_level.items():
            nside = ah.level_to_nside(level)
            ipix = ah.lonlat_to_healpix(
                ra_deg * u.deg, dec_deg * u.deg, nside, order="nested"
            )
            if int(ipix) in ipix_set:
                return True
        return False


@dataclass(frozen=True)
class SkymapEvidence:
    evidence_id: str
    superevent_id: str
    source_file: str
    total_prob_check: float  # sanity check: should be ~1.0
    max_prob_ra_deg: float
    max_prob_dec_deg: float
    distance_mean_mpc: float | None
    distance_std_mpc: float | None
    credible_regions: dict[str, CredibleRegion]  # keyed "50", "90", ...


def _read_pixels(table: Table) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (level, ipix, area_deg2, prob) arrays for either skymap
    format. `prob` is always an actual per-pixel probability (mass), never
    a density — the multi-order branch converts PROBDENSITY itself."""
    if "UNIQ" in table.colnames:
        level, ipix = ah.uniq_to_level_ipix(table["UNIQ"])
        nside = ah.level_to_nside(level)
        area_deg2 = ah.nside_to_pixel_area(nside).to_value(u.deg**2)
        prob = np.asarray(table["PROBDENSITY"]) * ah.nside_to_pixel_area(nside).to_value(u.sr)
        return level, ipix, area_deg2, prob

    # Flat, fixed-order format (e.g. GW170817's official O1/O2-era release):
    # row i is nested pixel i at the header's NSIDE; PROB is already a mass.
    nside = table.meta["NSIDE"]
    if table.meta.get("ORDERING", "NESTED").upper() != "NESTED":
        raise ValueError(
            f"flat skymap uses {table.meta.get('ORDERING')!r} ordering, "
            "expected NESTED — parse_skymap only handles NESTED flat maps"
        )
    n_pix = len(table)
    level = np.full(n_pix, ah.nside_to_level(nside), dtype=int)
    ipix = np.arange(n_pix, dtype=np.int64)
    area_deg2 = np.full(n_pix, ah.nside_to_pixel_area(nside).to_value(u.deg**2))
    prob = np.asarray(table["PROB"])
    return level, ipix, area_deg2, prob


def parse_skymap(
    path: str | Path,
    superevent_id: str,
    evidence_id: str,
    credible_levels: tuple[float, ...] = (0.5, 0.9),
) -> SkymapEvidence:
    path = Path(path)
    table = Table.read(path)
    level, ipix, area_deg2, prob = _read_pixels(table)

    order = np.argsort(-prob)
    cumulative = np.cumsum(prob[order])
    total_prob_check = float(cumulative[-1])

    nside = ah.level_to_nside(level)
    ra, dec = ah.healpix_to_lonlat(ipix, nside, order="nested")
    peak = order[0]
    max_prob_ra_deg = float(ra[peak].to_value(u.deg))
    max_prob_dec_deg = float(dec[peak].to_value(u.deg))

    # Probability-weighted mean of the per-pixel DISTMU ansatz — an
    # approximation of the true marginal distance (which needs numerical
    # integration of the conditional Gaussian ansatz per PROBDENSITY/DISTMU/
    # DISTSIGMA/DISTNORM), good enough for MVP ranking, not a precise moment.
    distmu = np.asarray(table["DISTMU"])
    finite = np.isfinite(distmu)
    if finite.any():
        weights = prob[finite]
        distance_mean_mpc = float(np.average(distmu[finite], weights=weights))
        distsigma = np.asarray(table["DISTSIGMA"])[finite]
        distance_std_mpc = float(np.average(distsigma, weights=weights))
    else:
        distance_mean_mpc = None
        distance_std_mpc = None

    credible_regions: dict[str, CredibleRegion] = {}
    for threshold in credible_levels:
        cutoff = min(int(np.searchsorted(cumulative, threshold)) + 1, len(order))
        selected = order[:cutoff]

        pixels_by_level: dict[int, set[int]] = {}
        for lvl, px in zip(level[selected], ipix[selected]):
            pixels_by_level.setdefault(int(lvl), set()).add(int(px))

        credible_regions[str(int(threshold * 100))] = CredibleRegion(
            prob_threshold=threshold,
            area_deg2=float(area_deg2[selected].sum()),
            pixels_by_level={k: frozenset(v) for k, v in pixels_by_level.items()},
        )

    return SkymapEvidence(
        evidence_id=evidence_id,
        superevent_id=superevent_id,
        source_file=str(path),
        total_prob_check=total_prob_check,
        max_prob_ra_deg=max_prob_ra_deg,
        max_prob_dec_deg=max_prob_dec_deg,
        distance_mean_mpc=distance_mean_mpc,
        distance_std_mpc=distance_std_mpc,
        credible_regions=credible_regions,
    )
