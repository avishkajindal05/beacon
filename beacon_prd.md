# Beacon — Product Requirements Document (PRD)

## 1. Executive Summary

Beacon is an agentic, explainable triage layer for multi-messenger astronomy alerts. When a gravitational-wave or neutrino detector reports an event, it can only localize the source to a region spanning hundreds to thousands of square degrees. Beacon ingests these alerts, autonomously decides what evidence to gather (sky localization, coincident detections, candidate host galaxies, telescope visibility), and produces a ranked, human-readable, explained shortlist of where to look first — handing the final decision and action to a human team. Beacon does not point or schedule telescopes; it is a decision-support layer, not an autonomous actor.

Beacon is positioned as industry/production infrastructure for telescope networks and alert-broker platforms that currently lack the in-house tooling that large collaborations (LIGO/Virgo, IceCube) build for themselves internally.

## 2. Problem Statement

Outside of large, well-resourced collaborations, astronomy operators (telescope networks, alert-broker platforms, mid-size observatories with target-of-opportunity duty) lack an accessible way to quickly turn a vague sky-localization alert into a clear, explained, prioritized observation target. The necessary cross-referencing happens across several disconnected public data systems (GCN, GraceDB, galaxy catalogs, telescope scheduling), and existing automated pipelines (GWCelery, AMON) were built for internal use by major collaborations — not packaged as a general, auditable, SLA-driven tool that smaller or mid-size operators can adopt without building this infrastructure themselves.

## 3. Business Goals

- Establish Beacon as a trusted, explainable triage layer for a niche-but-durable B2B infrastructure market (estimated dozens-to-low-hundreds of relevant organizations globally).
- Build toward production-grade reliability slowly and deliberately, prioritizing trust and auditability over rapid feature growth, given the trust-sensitive nature of the target market.
- Generate revenue via subscription licensing (tiered by org size/fleet) plus integration services, with an open-core component as an adoption/trust-building wedge.
- Convert at least one design-partner pilot into a paying customer within 12 months of pilot start.

## 4. Project Objectives

- Ship a working MVP (ingestion → evidence gathering → reasoning → verdict) within 14 days of solo development (Track A).
- Validate MVP correctness against at least 10 real archived LIGO/Virgo (O3/O4) historical events.
- Secure 1–2 design-partner organizations for shadow-mode pilots on live alerts (Track B, paced externally).
- Reach a state where pilot partners rate Beacon's reasoning trace as "as good or better than" their current manual process.

## 5. Scope

**In scope (MVP):**
- Ingestion of public GW (LIGO/Virgo/KAGRA via GraceDB/GCN) and neutrino (IceCube via GCN) alerts.
- Sky localization parsing, galaxy catalog cross-matching, telescope visibility checks, multi-detector coincidence checks.
- An LLM-driven reasoning core that decides what evidence to gather and when evidence is sufficient.
- A ranked, explained, auditable verdict, delivered via API, with optional Slack/email notification.

**Out of scope (deliberately, indefinitely):**
- Actually pointing, scheduling, or operating any telescope.
- Building or operating any detector or raw data source.
- Real-time bidding/auctioning of telescope time.

**Out of scope (MVP only, deferred to V2/V3):**
- Dashboard UI, multi-org account management, historical archive/search, confidence scoring, audit log export, scheduling integration, third-party platform integrations (SkyPortal, Treasure Map).

## 6. Target Users

- **Primary user**: on-shift operations astronomer at a telescope network or alert-broker platform, responsible for real-time triage decisions.
- **Secondary user**: infrastructure/engineering lead responsible for integrating and maintaining Beacon as part of a larger ops pipeline.
- **Buyer (distinct from user)**: operations director / budget owner making a build-vs-buy decision.

## 7. User Personas

**Mara — Ops Astronomer**
Night/on-call operations astronomer. Goal: get a fast, defensible answer on where to point next without missing a fading counterpart. Frustrated by manually cross-checking multiple disconnected systems under time pressure.

**Dev — Infrastructure Lead**
Owns the org's alert-handling pipeline. Goal: reliable, auditable, low-maintenance tooling. Frustrated by bespoke internal scripts nobody wants to own, and the lack of any productized alternative.

**Priya — Ops Director / Budget Owner**
Decides whether to build internal tooling or license something external. Goal: minimize total cost of ownership and risk of missed high-value events. Needs a clear cost/value case versus building in-house.

## 8. User Stories

- As **Mara**, I want to receive a ranked, explained shortlist of observation targets within minutes of an alert, so that I can act before a transient counterpart fades.
- As **Mara**, I want to see exactly which evidence supports each ranked target, so that I can defend my decision later if questioned.
- As **Dev**, I want to integrate Beacon via a documented API with org-scoped authentication, so that I can plug it into our existing ops pipeline without exposing other orgs' data.
- As **Dev**, I want every verdict and its underlying evidence stored and retrievable, so that the system is auditable and not a black box.
- As **Priya**, I want clear, demonstrated accuracy against historical events before committing budget, so that I can justify a build-vs-buy decision.
- As **Mara**, I want to trigger a re-evaluation if conditions change (e.g. new visibility window), so that the verdict stays current without restarting the whole process.

## 9. Functional Requirements

1. Ingest GW and neutrino alerts from GCN (Kafka stream) and GraceDB (REST API).
2. Parse VOEvent/JSON alert payloads and HEALPix/FITS skymaps.
3. Cross-match localization regions against galaxy catalogs (GLADE, via astroquery).
4. Compute telescope visibility windows for configured sites/instruments (astroplan).
5. Check for temporally/spatially coincident alerts across detectors (GCN/TAN archive).
6. Run an agentic reasoning loop that decides which evidence to gather, determines if evidence is sufficient, and loops back to gather more if not.
7. Produce a ranked, explained verdict with confidence and references to specific evidence records.
8. Expose verdicts and event detail via a documented REST API, scoped per organization.
9. Support manual re-evaluation of an event's verdict on demand.
10. Notify users of a new verdict via Slack/email.
11. Store full evidence and verdict history per event for audit purposes.

## 10. Non-Functional Requirements

- **Latency**: end-to-end verdict generation in under 5 minutes per event (acceptable given the comparison baseline is manual cross-checking, not real-time systems).
- **Auditability**: every verdict must be traceable to the specific evidence records that informed it — no unattributed claims.
- **Security**: per-organization API key authentication; role separation (ops_user vs infra_admin); TLS in transit; encryption at rest for stored data.
- **Cost control**: one LLM synthesis call per event (not per evidence-gathering step), to keep inference cost low and predictable regardless of provider.
- **Vendor independence**: LLM provider abstracted behind an interface to avoid lock-in.
- **Reliability**: graceful handling of upstream data source outages (GCN/GraceDB/catalog downtime) without silent failure.
- **Scalability**: must comfortably handle bursty, event-driven load (a few dozen GW alerts and weekly-ish neutrino alerts per active observing run) — no need for high-throughput architecture at MVP stage.

## 11. Feature List (MoSCoW)

| Must Have | Should Have | Could Have | Won't Have |
|---|---|---|---|
| Alert ingestion | Multi-org dashboard | Scheduling integration (gwemopt-style) | Actually pointing/scheduling telescopes |
| Sky localization parsing | Historical archive/search | Slack-bot style alerting | Building our own detector |
| Galaxy catalog cross-match | Confidence scoring | Fine-tuned domain model | Real-time bidding for telescope time |
| Coincidence check | Audit log export | SkyPortal/Treasure Map integration | |
| Telescope visibility check | Configurable per-org evidence rules | | |
| LLM reasoning core | | | |
| Ranked, explained output | | | |

## 12. Success Metrics

- Time-to-verdict: < 5 minutes per processed alert.
- Verdict accuracy against known historical counterpart locations (benchmarked against archived events).
- Evidence-sufficiency calibration: low rate of premature "sufficient" calls.
- Cost per event, validated against the single-synthesis-call design.
- Design-partner trust rating: "as good or better" than current manual process, in structured comparison.
- Pilot-to-paid conversion: ≥1 of 2 pilots within 12 months.

## 13. Assumptions

- Public data sources (GCN, GraceDB, GLADE, astroquery-backed catalogs) remain stable, available, and within their current public-access terms.
- Target organizations have some existing ops workflow Beacon can plug into via API, rather than needing a fully custom integration each time.
- Alert volume remains bursty and bounded (tied to LIGO/Virgo/KAGRA observing run schedules), not continuous high-throughput.
- A general-purpose LLM (not fine-tuned) is sufficient for the reasoning/synthesis step given well-structured tool inputs.

## 14. Constraints

- Solo development for the MVP phase — no team to parallelize build work.
- Adoption/pilot timeline (Track B) is paced by external organizations, not compressible by engineering effort.
- Market size is inherently small (estimated dozens-to-low-hundreds of relevant orgs globally) — growth strategy must account for this rather than assume venture-scale growth.
- No access to LVK-internal (pre-public-release) alert data; MVP scoped strictly to public-tier data.

## 15. Risks

| Risk | Mitigation |
|---|---|
| LLM hallucinates or misjudges evidence sufficiency | Tool-grounded reasoning, required citation of evidence per claim, confidence thresholds, human sign-off before any action |
| Market too small to sustain the business | Validate with design partners early; keep burn low (open-core + services model) |
| Ops teams distrust a third-party tool in a time-critical decision chain | Lead with full reasoning-trace explainability; start with pilot relationships, not cold sales |
| Dependency on public data sources changing format or access terms | Schema version-pinning, monitoring, cached last-known-good data |
| Vendor lock-in to one LLM provider | LLM calls abstracted behind a swappable interface |
| Liability if a customer acts on a flawed recommendation | Contractually frame as decision-support only; Beacon never acts autonomously |

## 16. Acceptance Criteria

- Given a replayed historical GW alert, Beacon produces a ranked, explained verdict in under 5 minutes.
- Given a set of 10 archived LIGO/Virgo events, Beacon's top-ranked target matches or closely approximates the known counterpart location where one exists in the historical record.
- Every claim in a verdict's reasoning text is traceable to a specific stored evidence record.
- The API rejects requests without a valid, org-scoped API key.
- A re-evaluation request produces a new verdict while preserving the prior verdict for audit purposes.
- No code path exists that allows Beacon to act on (point, schedule, or command) a telescope directly.

## 17. Release Plan

**Phase 1 — MVP (Track A, solo, ~14 days)**
Ingestion → evidence gathering → reasoning core → validated against 10 historical events. Output via API/logs only; no UI.

**Phase 2 — Pilot (Track B, externally paced)**
Outreach to 2–3 candidate design-partner organizations; shadow-mode deployment on live alerts for 1–2 partners; iterate on evidence-sufficiency tuning based on real feedback.

**Phase 3 — V2**
Dashboard UI, audit log export, confidence scoring, multi-org account management — built once pilot feedback indicates which of these matter most.

**Phase 4 — V3 / Commercial**
Scheduling integration, third-party platform integrations (SkyPortal, Treasure Map), first paid contract, configurable per-org rules.
