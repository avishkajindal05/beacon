"""
Day 3: telescope visibility windows for a target during the upcoming
observing horizon, across a configurable site/instrument list
(config/sites.yaml — format decided this day, see that file's header).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml
import astropy.units as u
from astropy.coordinates import EarthLocation, SkyCoord
from astropy.time import Time
from astroplan import AltitudeConstraint, AtNightConstraint, FixedTarget, Observer

DEFAULT_SITES_CONFIG = Path(__file__).resolve().parents[3] / "config" / "sites.yaml"

_TWILIGHT_CONSTRAINTS = {
    "astronomical": AtNightConstraint.twilight_astronomical,
    "nautical": AtNightConstraint.twilight_nautical,
    "civil": AtNightConstraint.twilight_civil,
}


@dataclass(frozen=True)
class Site:
    name: str
    instrument: str
    min_altitude_deg: float
    location: EarthLocation


@dataclass(frozen=True)
class VisibilityWindow:
    start_utc: str
    end_utc: str
    duration_hours: float


@dataclass(frozen=True)
class VisibilityEvidence:
    evidence_id: str
    superevent_id: str
    site_name: str
    instrument: str
    ra_deg: float
    dec_deg: float
    twilight: str
    horizon_hours: float
    windows: list[VisibilityWindow]  # empty => not observable within the queried horizon


def load_sites(config_path: str | Path = DEFAULT_SITES_CONFIG) -> list[Site]:
    config_path = Path(config_path)
    with open(config_path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    sites = []
    for entry in raw["sites"]:
        if "astropy_site" in entry:
            location = EarthLocation.of_site(entry["astropy_site"])
        else:
            location = EarthLocation(
                lat=entry["latitude_deg"] * u.deg,
                lon=entry["longitude_deg"] * u.deg,
                height=entry["elevation_m"] * u.m,
            )
        sites.append(
            Site(
                name=entry["name"],
                instrument=entry.get("instrument", "generic"),
                min_altitude_deg=float(entry.get("min_altitude_deg", 30.0)),
                location=location,
            )
        )
    return sites


def _make_window(start: Time, end: Time) -> VisibilityWindow:
    return VisibilityWindow(
        start_utc=start.iso,
        end_utc=end.iso,
        duration_hours=float((end - start).to_value(u.hour)),
    )


def compute_visibility(
    site: Site,
    ra_deg: float,
    dec_deg: float,
    superevent_id: str,
    evidence_id: str,
    start_time: Time | None = None,
    horizon_hours: float = 48.0,
    time_resolution_minutes: float = 5.0,
    twilight: str = "astronomical",
) -> VisibilityEvidence:
    """Find contiguous windows where the target is above `site`'s altitude
    floor during night (per `twilight`), by evaluating both constraints on
    a regular time grid and collapsing consecutive True samples into
    windows — astroplan gives per-time booleans, not windows directly."""
    observer = Observer(location=site.location, name=site.name)
    target = FixedTarget(SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg), name=superevent_id)

    start_time = start_time or Time.now()
    n_steps = int(horizon_hours * 60 / time_resolution_minutes)
    grid = start_time + np.arange(n_steps) * time_resolution_minutes * u.min

    altitude_ok = AltitudeConstraint(min=site.min_altitude_deg * u.deg)(observer, target, times=grid)
    night_ok = _TWILIGHT_CONSTRAINTS[twilight]()(observer, target, times=grid)
    observable = altitude_ok & night_ok

    windows = []
    win_start = None
    for i, ok in enumerate(observable):
        if ok and win_start is None:
            win_start = grid[i]
        elif not ok and win_start is not None:
            windows.append(_make_window(win_start, grid[i]))
            win_start = None
    if win_start is not None:
        windows.append(_make_window(win_start, grid[-1]))

    return VisibilityEvidence(
        evidence_id=evidence_id,
        superevent_id=superevent_id,
        site_name=site.name,
        instrument=site.instrument,
        ra_deg=ra_deg,
        dec_deg=dec_deg,
        twilight=twilight,
        horizon_hours=horizon_hours,
        windows=windows,
    )
