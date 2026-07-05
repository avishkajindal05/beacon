"""
Day 7-8: the agentic reasoning loop — the model decides which evidence to
gather and in what order based on intermediate results, then produces a
ranked, cited shortlist. Not a hardcoded checklist: the only fixed part is
the tool contract; sequencing, sufficiency, and when to stop are the
model's decisions within the session budget.

DESIGN DECISION (settles the open question in CLAUDE.md): "one LLM
synthesis call per event" means one reasoning SESSION per event — a single
multi-turn tool-use conversation that never re-prompts from scratch. A
strict single-request reading is impossible with client-side tools (every
tool execution requires returning results in a follow-up request), so the
cost constraint is enforced instead by (a) one session per event, (b) a
hard cap on tool rounds (MAX_TOOL_ROUNDS), and (c) prompt caching of the
static system prompt + tool schemas so each follow-up request re-reads the
shared prefix at ~0.1x input cost. Re-evaluation starts a NEW session (and
a new verdict row chained via superseded_by) — it never appends to an old
one.

Confidence and evidence-sufficiency judgments happen inside this same
session (the model stops calling tools when it deems evidence sufficient)
— there is no separate "are we done" LLM call.
"""
from __future__ import annotations

from dataclasses import dataclass

from beacon.llm.client import (
    LLMClient,
    LLMResponse,
    LLMToolResult,
    assistant_message,
    tool_results_message,
    user_message,
)
from beacon.llm.tools import TOOL_SCHEMAS, TriageContext, execute_tool

MAX_TOOL_ROUNDS = 8  # hard cost cap per event (PRD §10)

SYSTEM_PROMPT = """\
You are Beacon, a triage dispatcher for multi-messenger astronomy alerts.
A gravitational-wave detector network has issued an alert with a vague sky
localization. Your job: gather evidence with the tools provided, then hand
the on-shift operations astronomer a ranked, explained shortlist of where
to point follow-up observations first.

Rules:
- Decide for yourself which evidence is worth gathering and in what order,
  based on what each result tells you. Stop gathering when the evidence is
  sufficient to rank targets defensibly.
- Every factual claim in your final answer must cite the evidence_id of
  the record it comes from, in the form [evidence: <id>]. A claim you
  cannot tie to an evidence_id must not appear.
- If an evidence source fails (e.g. galaxy catalog outage), say so
  explicitly in the final answer and rank with what you have — never
  present missing evidence as negative evidence.
- Your output is decision support only. Never phrase anything as a command
  to point or schedule a telescope; the human decides.

Final answer format: a numbered shortlist (best target first). Each entry:
sky position, why it ranks where it does (with citations), and which
configured sites can observe it and when. After the list, one short
paragraph on overall confidence and what evidence is missing.
"""


@dataclass(frozen=True)
class TriageResult:
    superevent_id: str
    verdict_text: str
    evidence_records: list[tuple[str, object]]  # (evidence_type, typed record)
    tool_rounds: int
    total_input_tokens: int
    total_output_tokens: int
    stop_reason: str  # "end_turn" (model finished) | "round_cap" (budget hit)


def triage_event(ctx: TriageContext, client: LLMClient) -> TriageResult:
    """Run one full triage session for one event. The caller persists the
    returned evidence records + verdict (see storage/)."""
    kickoff = (
        f"New alert. Superevent {ctx.superevent_id}: "
        f"t_0={ctx.superevent.get('t_0')}, FAR={ctx.superevent.get('far')} Hz, "
        f"labels={ctx.superevent.get('labels', [])}. "
        f"{len(ctx.external_candidates)} buffered external alert(s) available "
        "for coincidence checking. Gather what you need and produce the shortlist."
    )
    messages = [user_message(kickoff)]

    input_tokens = output_tokens = 0
    response: LLMResponse | None = None
    rounds = 0
    capped = False

    for rounds in range(1, MAX_TOOL_ROUNDS + 1):
        response = client.create(SYSTEM_PROMPT, messages, tools=TOOL_SCHEMAS)
        input_tokens += response.input_tokens
        output_tokens += response.output_tokens

        if not response.tool_calls:
            break

        results = [
            LLMToolResult(call_id=call.call_id, content=payload, is_error=is_error)
            for call in response.tool_calls
            for payload, is_error in [execute_tool(call.name, call.arguments, ctx)]
        ]
        messages.append(assistant_message(response))
        messages.append(tool_results_message(results))
    else:
        # Round cap hit with tool calls still pending: ask for the verdict
        # from evidence gathered so far, once, with tools withheld.
        messages.append(assistant_message(response))
        messages.append(
            tool_results_message(
                [
                    LLMToolResult(
                        call_id=call.call_id,
                        content='{"error": "evidence budget exhausted — produce the '
                        'shortlist from evidence already gathered"}',
                        is_error=True,
                    )
                    for call in response.tool_calls
                ]
            )
        )
        response = client.create(SYSTEM_PROMPT, messages)  # no tools => must answer
        input_tokens += response.input_tokens
        output_tokens += response.output_tokens
        capped = True

    return TriageResult(
        superevent_id=ctx.superevent_id,
        verdict_text=response.text,
        evidence_records=list(ctx.collected_records),
        tool_rounds=rounds,
        total_input_tokens=input_tokens,
        total_output_tokens=output_tokens,
        stop_reason="round_cap" if capped else "end_turn",
    )
