# Day 2 & 3 Checklist — skymap parsing, galaxy cross-match, visibility

Status snapshot. Nothing below is committed to git yet.

## Day 1 file cleanup (done before starting Day 2)
- [x] `scripts/fetch_historical_fixtures.py`: removed a duplicated/mangled
  docstring left over from a merge, fixed mojibake encoding (`Â§`, `â€”`)
  back to proper `§`/`—`. Logic unchanged and re-verified (10+10 O3/O4
  fixtures re-fetched successfully after the cleanup).
- [x] `requirements.txt`: `gcn-kafka>=0.3` confirmed already correct.

## Dependency resolution: `healpy` → `astropy-healpix`
- [x] Confirmed no `conda` and no usable general-purpose WSL Linux distro
  in this environment (only the internal, stopped `docker-desktop` WSL
  distro) — ruled out the conda-forge/WSL fallback paths noted in
  `DAY1_CHECKLIST.md`.
- [x] Installed `astropy-healpix` instead — pure-Cython, no external C
  deps, real `win_amd64` wheel on PyPI.
- [x] Verified it correctly parses a real multi-order FITS skymap fixture:
  decoded `UNIQ` → level/ipix → ra/dec via `uniq_to_level_ipix` /
  `healpix_to_lonlat`.
- [x] Updated `requirements.txt` (`healpy` → `astropy-healpix>=1.0`) and
  `CLAUDE.md` (stack description, gotchas, target layout, current status).

## `src/beacon/evidence/skymap.py` (Day 2)
- [x] `parse_skymap()`: reads a MOC FITS skymap, computes per-pixel
  probability mass from `PROBDENSITY` × pixel area, peak-probability
  sky position, a probability-weighted distance estimate from
  `DISTMU`/`DISTSIGMA` (explicitly documented as an approximation, not
  the true marginal-moment calculation), and 50%/90% credible regions.
- [x] `CredibleRegion.contains(ra, dec)`: point-in-region test that
  handles multi-resolution pixels correctly (checks the point's nested
  index against each level present in the region).
- [x] Verified live against `fixtures/O3/S200316bj/bayestar.multiorder.fits`:
  total probability sums to ~1.0, peak point falls inside its own 90% CR,
  the antipode correctly does not.

## `src/beacon/evidence/galaxies.py` (Day 2)
- [x] Real GLADE+ VizieR catalog ID confirmed: `VII/291/gladep` (not
  `VII/291/glade+`, which 404s). Columns used: `RAJ2000`, `DEJ2000`,
  `dL`, `e_dL`, `BMAG`, `M*`, `logRate` (GLADE+'s own BNS-merger-rate
  proxy — used as the primary ranking signal).
- [x] `find_candidate_galaxies()`: circular VizieR query around the
  skymap's peak, filtered to the actual (possibly non-circular) credible
  region via `CredibleRegion.contains()`, filtered by distance
  (configurable sigma vs. the skymap's distance estimate), ranked by
  `logRate` descending (missing values sorted last).
- [x] **Discovered VizieR (CDS) was experiencing a live Postgres backend
  outage** during this session — reproduced across multiple mirrors
  (primary, `vizier.cfa.harvard.edu`, `vizier.u-strasbg.fr`) and even for
  well-known catalogs/objects (2MASS × M31). `astroquery` silently turns
  the resulting VOTable error into an **empty `TableList`**, not an
  exception.
- [x] Added `CatalogUnavailableError`, raised when VizieR returns zero
  tables — treated as a service/query failure, not "no galaxies in this
  patch of sky," per the PRD's non-functional reliability requirement
  (catalog outages must degrade explicitly, never silently).
- [x] **Verified live against the actual outage**: `find_candidate_galaxies`
  correctly raised `CatalogUnavailableError` instead of silently returning
  `[]`.
- [x] Verified the filtering/ranking logic (region membership, distance
  cut, `logRate` sort with `None`s last) against a **mocked** VizieR
  response, since the real service was down for the whole session.
- [ ] **Not yet verified against a live, successful VizieR response.**
  Retest once the outage clears, before trusting this in the Day 13
  validation harness.

## `src/beacon/evidence/visibility.py` + `config/sites.yaml` (Day 3)
- [x] Decided the site config format: YAML, each site resolved via either
  `astropy_site: <name>` (astropy's built-in observatory registry) or
  explicit `latitude_deg`/`longitude_deg`/`elevation_m`, plus
  `min_altitude_deg` and `instrument`.
- [x] Seeded `config/sites.yaml` with 3 real sites: Palomar Observatory,
  La Silla Observatory, Roque de los Muchachos.
- [x] `compute_visibility()`: builds a time grid, evaluates
  `AltitudeConstraint` + `AtNightConstraint` (astronomical twilight by
  default, nautical/civil selectable), collapses contiguous `True` runs
  into `VisibilityWindow`s.
- [x] Verified against `S200316bj`'s peak position across all 3 sites:
  La Silla correctly excluded (target's max altitude there is ~27°,
  below the 30° floor, since the target is deep in the northern sky);
  Roque de los Muchachos gets real nightly windows; Palomar comes back
  "not observable" for the 72h horizon checked.
- [x] Hand-verified the Palomar result isn't a bug: max altitude ≈89°
  (expected — target dec ≈ site latitude, near-zenith transit) but the
  transit occurs at local daytime in early July, so there's genuinely no
  overlap between "above 30°" and "astronomically dark" in that window.

## Known follow-ups (not blocking, flagging for later days)
- Galaxy cross-match's success path needs a live retest once VizieR's
  outage clears.
- `evidence/coincidence.py` (Day 4) is next.
- Nothing in this checklist is committed to git — all new/modified files
  are currently untracked or unstaged.
