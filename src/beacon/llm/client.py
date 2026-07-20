"""
Day 6 / V2 Day 16: provider-agnostic LLM client. This module is the ONLY
place in the codebase that touches a provider SDK (CLAUDE.md hard rule) —
application code imports LLMClient/get_client() and typed request/response
records, never `anthropic`/`google.genai`/a future Groq SDK directly.
Swapping providers is a config change (LLM_PROVIDER / LLM_MODEL in .env),
not a refactor (PRD §10, vendor independence) — which is exactly what
promoting Gemini to primary and pinning Anthropic (V2 scope) is: `.env`
sets `LLM_PROVIDER=gemini`, nothing else in the codebase changes.

**Gemini Flash is currently the primary provider; Anthropic is PINNED**
(no funded ANTHROPIC_API_KEY — see CLAUDE.md "LLM Provider — Gemini
Primary, Anthropic Pinned"). `AnthropicClient` stays fully implemented
and untouched; don't wire real calls against it until it's unpinned.

The canonical tool-schema format (`{name, description, input_schema}`)
stays Anthropic-shaped throughout `llm/tools.py` regardless of which
provider is primary — each adapter's job is to translate on the way out
and translate results back on the way in; `reasoning.py`/`verdict.py`
never change per-provider.
"""
from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = "claude-haiku-4-5"  # Anthropic default — pinned, cost-cheapest tier
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"  # alias that tracks Google's current flash model
# 4096 was too tight for real live traffic: a live Gemini run (V2 Day 16)
# truncated the final verdict mid-citation once dozens of galaxy/visibility
# records had accumulated in context. Tool-calling rounds barely use this
# budget (short tool_use responses); the final narrative answer is what
# needs the headroom.
DEFAULT_MAX_TOKENS = 8192


@dataclass(frozen=True)
class LLMToolCall:
    """The model requested a tool invocation."""

    call_id: str  # provider's tool_use id — must be echoed back in the result
    name: str
    arguments: dict


@dataclass(frozen=True)
class LLMToolResult:
    """A completed tool invocation, to be fed back into the conversation."""

    call_id: str
    content: str  # JSON-serialized structured evidence record
    is_error: bool = False


@dataclass(frozen=True)
class LLMResponse:
    text: str  # concatenated text blocks ("" if the model only called tools)
    tool_calls: list[LLMToolCall]
    stop_reason: str  # normalized: "end_turn" | "tool_use" | "max_tokens" | "refusal" | ...
    input_tokens: int
    output_tokens: int
    # Provider-native content payload for the assistant turn, passed back
    # verbatim on the next request in the session. Opaque to callers.
    raw_assistant_content: object = field(repr=False, default=None)


class LLMClient(ABC):
    """One reasoning session = one conversation. Callers build the message
    list themselves (via new_session/add_* helpers) so the session state
    lives with the caller, keeping this transport stateless."""

    @abstractmethod
    def create(
        self,
        system: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMResponse:
        """One request within a session. `tools` uses the Anthropic tool-
        schema shape ({name, description, input_schema}) as the canonical
        cross-provider format — adapters for other providers translate."""


def user_message(text: str) -> dict:
    return {"role": "user", "content": text}


def assistant_message(response: LLMResponse) -> dict:
    """Echo the assistant turn back into the session verbatim — required
    for tool-use continuations."""
    return {"role": "assistant", "content": response.raw_assistant_content}


def tool_results_message(results: list[LLMToolResult]) -> dict:
    """All tool results for one assistant turn go back in a single user
    message (splitting them degrades the model's parallel tool use)."""
    return {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": r.call_id,
                "content": r.content,
                **({"is_error": True} if r.is_error else {}),
            }
            for r in results
        ],
    }


class AnthropicClient(LLMClient):
    """Claude via the official anthropic SDK. Primary provider."""

    def __init__(self, model: str | None = None):
        import anthropic  # deferred so other providers don't require it

        self._anthropic = anthropic
        self._client = anthropic.Anthropic()  # key from ANTHROPIC_API_KEY / ant profile
        self.model = model or os.environ.get("LLM_MODEL", DEFAULT_MODEL)

    def create(
        self,
        system: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMResponse:
        kwargs: dict = {
            "model": self.model,
            "max_tokens": max_tokens,
            # Cache the system prompt + tool definitions: every request in a
            # session (and across events, since both are static per deploy)
            # reuses the prefix at ~0.1x input cost.
            "system": [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
            ],
            "messages": messages,
        }
        if tools:
            kwargs["tools"] = tools

        response = self._client.messages.create(**kwargs)

        text = "".join(b.text for b in response.content if b.type == "text")
        tool_calls = [
            LLMToolCall(call_id=b.id, name=b.name, arguments=dict(b.input))
            for b in response.content
            if b.type == "tool_use"
        ]
        return LLMResponse(
            text=text,
            tool_calls=tool_calls,
            stop_reason=response.stop_reason or "end_turn",
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            raw_assistant_content=response.content,
        )


class GeminiClient(LLMClient):
    """Gemini via the `google-genai` SDK — **the current primary provider**
    (V2 scope: Anthropic is pinned, no funded key). Translates the
    Anthropic-shaped tool schema / message history at the boundary only;
    the reasoning loop and verdict logic are provider-agnostic.

    Gemini function-calling shape differences handled here:
    - Tool schemas: `input_schema` -> `FunctionDeclaration.parameters`
      (same JSON-schema dict, just a field rename).
    - A `FunctionCall` carries its own `id` (Gemini's correlation handle,
      analogous to Anthropic's `tool_use.id`) — `_call_names` remembers
      call_id -> function name for this session, since Gemini's
      `FunctionResponse` must be re-sent keyed by *name*, not just id,
      unlike Anthropic's tool_result (id only).
    - The model's own turn (`candidate.content`, a `types.Content` with
      role="model") is stored as `raw_assistant_content` and echoed back
      verbatim by `assistant_message()` — opaque to the reasoning loop,
      exactly like the Anthropic adapter's `response.content`.
    """

    def __init__(self, model: str | None = None):
        from google import genai  # deferred so other providers don't require it
        from google.genai import types

        self._types = types
        self._client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        self.model = model or os.environ.get("LLM_MODEL", DEFAULT_GEMINI_MODEL)
        self._call_names: dict[str, str] = {}

    def _to_gemini_tools(self, tools: list[dict]):
        types = self._types
        return [
            types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name=t["name"],
                        description=t["description"],
                        parameters=t["input_schema"],
                    )
                    for t in tools
                ]
            )
        ]

    def _translate_messages(self, messages: list[dict]) -> list:
        types = self._types
        contents = []
        for msg in messages:
            role, content = msg["role"], msg["content"]

            if role == "assistant":
                # raw_assistant_content IS the model's own types.Content
                # (role="model") from a prior response — pass through as-is.
                contents.append(content)
                continue

            if isinstance(content, str):
                contents.append(
                    types.Content(role="user", parts=[types.Part.from_text(text=content)])
                )
                continue

            # Anthropic-shaped tool_result blocks -> Gemini FunctionResponse parts
            parts = []
            for block in content:
                call_id = block["tool_use_id"]
                name = self._call_names.get(call_id, call_id)
                try:
                    payload = json.loads(block["content"])
                except (TypeError, ValueError):
                    payload = None
                if not isinstance(payload, dict):
                    payload = {"result": block["content"]}
                parts.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=call_id, name=name, response=payload
                        )
                    )
                )
            contents.append(types.Content(role="user", parts=parts))
        return contents

    def create(
        self,
        system: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMResponse:
        types = self._types
        contents = self._translate_messages(messages)

        config_kwargs: dict = {"system_instruction": system, "max_output_tokens": max_tokens}
        if tools:
            config_kwargs["tools"] = self._to_gemini_tools(tools)
        config = types.GenerateContentConfig(**config_kwargs)

        response = self._client.models.generate_content(
            model=self.model, contents=contents, config=config
        )
        candidate = response.candidates[0]
        parts = candidate.content.parts or []

        text = "".join(p.text for p in parts if p.text)
        tool_calls = []
        for i, p in enumerate(parts):
            if p.function_call:
                call_id = p.function_call.id or f"{p.function_call.name}-{i}"
                self._call_names[call_id] = p.function_call.name
                tool_calls.append(
                    LLMToolCall(
                        call_id=call_id,
                        name=p.function_call.name,
                        arguments=dict(p.function_call.args or {}),
                    )
                )

        finish_reason = str(candidate.finish_reason or "")
        if tool_calls:
            stop_reason = "tool_use"
        elif "MAX_TOKENS" in finish_reason:
            stop_reason = "max_tokens"
        else:
            stop_reason = "end_turn"

        usage = response.usage_metadata
        return LLMResponse(
            text=text,
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            input_tokens=(usage.prompt_token_count or 0) if usage else 0,
            # Gemini bills "thinking" tokens separately from visible output
            # tokens; both count against cost, so both are included here.
            output_tokens=(
                ((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0))
                if usage
                else 0
            ),
            raw_assistant_content=candidate.content,
        )


_PROVIDERS: dict[str, type[LLMClient]] = {
    "anthropic": AnthropicClient,
    "gemini": GeminiClient,
}


def get_client(provider: str | None = None, model: str | None = None) -> LLMClient:
    # Default flipped to "gemini" for V2 (Anthropic pinned — see module
    # docstring); .env's LLM_PROVIDER is still authoritative when set.
    name = (provider or os.environ.get("LLM_PROVIDER", "gemini")).lower()
    if name not in _PROVIDERS:
        raise ValueError(f"Unknown LLM_PROVIDER {name!r}; options: {sorted(_PROVIDERS)}")
    return _PROVIDERS[name](model=model)
