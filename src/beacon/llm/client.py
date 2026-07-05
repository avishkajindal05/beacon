"""
Day 6: provider-agnostic LLM client. This module is the ONLY place in the
codebase that touches a provider SDK (CLAUDE.md hard rule) — application
code imports LLMClient/get_client() and typed request/response records,
never `anthropic` (or any future Gemini/Groq SDK) directly. Swapping
providers is a config change (LLM_PROVIDER / LLM_MODEL in .env), not a
refactor (PRD §10, vendor independence).

Cost discipline (PRD §10): the default model is Claude Haiku
(claude-haiku-4-5), the cheapest current-generation Claude model. See
`reasoning.py` for how the one-synthesis-session-per-event constraint is
enforced; this module just provides the transport.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = "claude-haiku-4-5"
DEFAULT_MAX_TOKENS = 4096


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
    """Gemini Flash free-tier fallback — planned, not yet implemented.
    Exists so LLM_PROVIDER=gemini fails loudly with a clear message rather
    than silently falling through to Anthropic."""

    def __init__(self, model: str | None = None):
        raise NotImplementedError(
            "Gemini fallback adapter is not implemented yet — set "
            "LLM_PROVIDER=anthropic (or unset it) for now. Flagged in "
            "DAY6_9_CHECKLIST.md."
        )

    def create(self, system, messages, tools=None, max_tokens=DEFAULT_MAX_TOKENS):
        raise NotImplementedError


_PROVIDERS: dict[str, type[LLMClient]] = {
    "anthropic": AnthropicClient,
    "gemini": GeminiClient,
}


def get_client(provider: str | None = None, model: str | None = None) -> LLMClient:
    name = (provider or os.environ.get("LLM_PROVIDER", "anthropic")).lower()
    if name not in _PROVIDERS:
        raise ValueError(f"Unknown LLM_PROVIDER {name!r}; options: {sorted(_PROVIDERS)}")
    return _PROVIDERS[name](model=model)
