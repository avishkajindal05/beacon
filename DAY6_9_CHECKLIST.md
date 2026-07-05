# Day 6-9 Checklist — LLM client, tool contracts, reasoning loop, verdict

Status snapshot. Days 1-5 are committed; nothing below is committed yet.

## Environment reality check (shaped everything below)
- [x] No `ANTHROPIC_API_KEY` in the environment and no `ant` CLI profile —
  the LLM layer therefore ships **verified offline** (scripted fake
  provider driving the real loop + real tools + real fixtures), with the
  live Anthropic call path explicitly flagged as unverified. Same honest
  pattern as VizieR (Day 2) and Postgres (Day 5).
- [x] Installed `anthropic>=0.116`; added to `requirements.txt`. Added
  `LLM_PROVIDER` / `LLM_MODEL` / `ANTHROPIC_API_KEY` to `env.example`.

## Design decision settled (was an open question in CLAUDE.md)
- [x] **"One LLM call per event" = one reasoning session per event**, not
  one API request. A strict one-request reading is impossible with
  client-side tools (each tool result must be returned in a follow-up
  request). Cost is bounded by: one session per event, a hard
  `MAX_TOOL_ROUNDS = 8` cap (on cap: one final tools-withheld request
  forces a verdict from partial evidence), and prompt caching of the
  static system prompt (~0.1x input cost on follow-ups). Re-evaluation =
  new session + `superseded_by` chain, never appending to an old session.
  Recorded in CLAUDE.md → LLM Reasoning Core.

## `src/beacon/llm/client.py` (Day 6)
- [x] Provider-agnostic `LLMClient` ABC with typed records (`LLMResponse`,
  `LLMToolCall`, `LLMToolResult`) — the only module allowed to touch a
  provider SDK. Message-building helpers (`user_message`,
  `assistant_message`, `tool_results_message`) keep session state with the
  caller; the transport stays stateless.
- [x] `AnthropicClient`: Claude via the official SDK, default model
  `claude-haiku-4-5` per the PRD §10 cost constraint (overridable via
  `LLM_MODEL`), system prompt sent with `cache_control: ephemeral` so
  every request in a session re-reads the shared prefix from cache.
- [ ] **`AnthropicClient` has never made a live API call** — needs one
  end-to-end run against real Claude before the Day 13 harness.
- [ ] `GeminiClient` is a loud-failure stub (`NotImplementedError`), so
  `LLM_PROVIDER=gemini` can't silently fall through. Groq not started.
- [x] Provider registry + `get_client()` reading `LLM_PROVIDER` from env.

## `src/beacon/llm/tools.py` (Day 6)
- [x] Anthropic-shaped tool schemas as the codebase-canonical format
  (adapters translate for other providers): `parse_skymap`,
  `find_candidate_galaxies`, `compute_visibility`, `check_coincidences` —
  each wrapping the corresponding Day 2-4 evidence function.
- [x] `TriageContext` accumulates typed evidence records; tools never
  touch the DB (persistence happens once, in `verdict.py`).
- [x] Every tool payload carries the underlying record's `evidence_id`
  (citation contract). Galaxy results capped at top-10 shown to the model
  (all candidates still collected/stored) — token cost control.
- [x] Recoverable failures return `is_error: true` tool results instead of
  raising: sequencing errors (galaxies before skymap — verified) and
  `CatalogUnavailableError` (verified against the *still-live* VizieR
  outage, which persisted through this session).
- [x] **Fixed a real bug caught by test**: evidence IDs were only unique
  within a session; a re-evaluation regenerated the same IDs and collided
  on the primary key (real IntegrityError). `TriageContext` now mints a
  per-session `session_token` baked into every ID:
  `<superevent>-<token>-<kind>-<nnn>`.

## `src/beacon/llm/reasoning.py` (Days 7-8)
- [x] Genuinely agentic loop: the model chooses tools and sequencing;
  sufficiency/confidence judged inside the same session (no separate
  "are we done" call). Parallel tool calls executed and returned in one
  message.
- [x] `MAX_TOOL_ROUNDS = 8` hard cap; on cap, pending tool calls get an
  "evidence budget exhausted" error result and one final tools-withheld
  request forces the verdict. Verified: cap triggers at exactly 8, final
  request offers no tools, `stop_reason == "round_cap"`.
- [x] **Fixed a real bug caught by test**: the stop-reason expression
  misclassified the round-cap path as `end_turn` because the forced final
  response never has tool calls — replaced with an explicit `capped` flag.
- [x] Full happy path verified offline: parse → (coincidence ∥ galaxies) →
  visibility → verdict; 1 skymap + 1 coincidence + 3 visibility records
  collected, token totals accumulated, every record ID prefixed with the
  superevent ID.

## `src/beacon/llm/verdict.py` (Day 9)
- [x] `[evidence: <id>]` citation extraction (ordered, deduped,
  whitespace-tolerant) + `check_citations()` splitting valid vs unknown
  (hallucinated) IDs against the session's actual records.
- [x] Policy: unknown citations are **stored and flagged**
  (`citation_check.unknown` + warning log), not re-prompted — a
  corrective re-prompt would be a second synthesis pass per event
  (forbidden by the cost rule without sign-off).
- [x] `persist_triage_result()`: event (if new) + all evidence records +
  verdict in one transaction; `supersedes_verdict_id` chains
  re-evaluations while preserving the prior verdict.
- [x] End-to-end verified on SQLite: 2 sessions on the same event, 3
  evidence records, v1→v2 `superseded_by` chain intact, hallucinated
  citation stored under `citation_check.unknown`, session stats
  (`tool_rounds`, token totals, stop reason) persisted with the verdict.
- [ ] Verdict payload is `narrative_v1` (text + citations), not
  structured per-target rows — parsing free text into structured targets
  was deferred; revisit with structured outputs if the API layer needs it.

## Known follow-ups
- Live Anthropic run (blocked on an API key).
- Gemini/Groq fallback adapters (stub only).
- VizieR/GLADE live retest (outage persisted through this session).
- Real-Postgres retest (unchanged from Day 5).
- `api/` (Day 10) is next.
- Day 6-9 files not yet committed to git.
