"""
Tool: Anthropic Claude API wrapper
Layer: T (Tool) — stateless, input in / output out

Used by agents (never call the Anthropic SDK directly elsewhere):
  - model_for()                 : which model a job uses (MODEL_DEFAULTS, overridable by env var)
  - load_prompt()               : reads a system prompt from agent_docs/prompts/
  - run_agent()                 : one call, returns the text
  - run_agent_json()            : one call, returns the parsed JSON dict
  - run_agent_with_web_search() : call with server-side web search, returns the final text
All calls retry on rate limits (_call_with_retry).
"""

import json
import os
import re
import time
from pathlib import Path

import anthropic

PROMPTS_DIR = Path(__file__).parent.parent / "agent_docs" / "prompts"

# One model per job. Override any of them with the env var <ROLE>_MODEL (e.g. SCREENER_MODEL).
#   research: market/team web research + short description — high volume, simple → cheap model.
#             Haiku 5.5 is 10x cheaper than Haiku 4.5 and thinks by default (thinking counts toward max_tokens).
#   screener: the scoring decision — judgment-heavy → most capable Opus (low volume: one call per deal).
#             Opus 5.5 always thinks; thinking counts toward max_tokens, so callers give it room.
#   refiner:  edits system prompts from analyst feedback — judgment-heavy; Haiku produced
#             contradicting and off-target rules in testing (2026-11-27)
MODEL_DEFAULTS = {
    "research": "claude-haiku-5-5",
    "screener": "claude-opus-5-5",
    "refiner": "claude-sonnet-4-6",
}


def model_for(role: str) -> str:
    """Resolve the model for a job role: <ROLE>_MODEL env var, else MODEL_DEFAULTS[role]."""
    return os.environ.get(f"{role.upper()}_MODEL", "").strip() or MODEL_DEFAULTS[role]

_client: anthropic.Anthropic | None = None


def _call_with_retry(client: "anthropic.Anthropic", **kwargs) -> "anthropic.types.Message":
    """Call client.messages.create with up to 3 retries on rate limit errors (60s wait)."""
    max_retries = 3
    for attempt in range(max_retries):
        try:
            return client.messages.create(**kwargs)
        except anthropic.RateLimitError as e:
            if attempt == max_retries - 1:
                raise
            wait = 60
            print(f"[claude_client] Rate limit hit, waiting {wait}s before retry {attempt + 2}/{max_retries}...")
            time.sleep(wait)


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise EnvironmentError("ANTHROPIC_API_KEY is not set in .env")
        _client = anthropic.Anthropic(api_key=api_key)
    return _client


def load_prompt(filename: str) -> str:
    """Load a system prompt from agent_docs/prompts/<filename>."""
    path = PROMPTS_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def run_agent(
    system: str,
    user: str,
    model: str | None = None,
    max_tokens: int = 2048,
    effort: str | None = None,
) -> str:
    """
    Call Claude and return the text response.
    model: defaults to the "research" model.
    effort: "low" | "medium" | "high" | "xhigh" | "max" — reasoning depth on models that support it.
    """
    resolved_model = model or model_for("research")
    client = _get_client()

    kwargs: dict = {
        "model": resolved_model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }

    if effort:
        kwargs["output_config"] = {"effort": effort}

    response = _call_with_retry(client, **kwargs)

    # Collect all text blocks from the response
    text_parts = []
    for block in response.content:
        if hasattr(block, "text"):
            text_parts.append(block.text)

    return "\n".join(text_parts).strip()


def run_agent_with_web_search(
    system: str,
    user: str,
    model: str | None = None,
    max_tokens: int = 8000,
    max_iterations: int = 3,
    max_searches: int = 3,
) -> str:
    """
    Call Claude with the server-side web_search tool enabled.

    Web search runs on Anthropic's servers inside one request, so the response never stops with
    'tool_use'. A long search can stop with 'pause_turn' instead: we send the conversation back
    (no extra user message) and the server resumes. max_iterations caps those resumes (lessons.md #2).
    Only the final turn's text is returned (lessons.md #1 — paused turns hold narration fragments).

    max_searches caps searches per request (max_uses): each search costs $0.01 plus the result tokens.
    If a response carries a container (code-execution-backed tools), a resumed turn reuses its id.
    """
    resolved_model = model or model_for("research")
    client = _get_client()

    # Basic web search on purpose: the newer dynamic-filtering versions (_20260209+) run several
    # searches at once inside a code container and, with max_uses=3, burned the budget and
    # reported "search failed" (tested 2026-12-08, lessons.md #15).
    web_search_tool = {"type": "web_search_20250305", "name": "web_search", "max_uses": max_searches}
    messages = [{"role": "user", "content": user}]

    container_id = None
    for attempt in range(max_iterations):
        extra = {"container": container_id} if container_id else {}
        response = _call_with_retry(
            client,
            model=resolved_model,
            max_tokens=max_tokens,
            system=system,
            tools=[web_search_tool],
            messages=messages,
            **extra,
        )
        container = getattr(response, "container", None)
        if container is not None and getattr(container, "id", None):
            container_id = container.id  # keep the last id seen; a later response may omit it
        if response.stop_reason != "pause_turn":
            break
        print(f"[claude_client] Web search paused, resuming ({attempt + 1}/{max_iterations})...")
        messages.append({"role": "assistant", "content": response.content})
    else:
        print(f"[claude_client] WARNING: web search still paused after {max_iterations} resumes — no result")
        return ""

    if response.stop_reason == "max_tokens":
        print(f"[claude_client] WARNING: web search answer hit max_tokens={max_tokens} and may be cut off")
    elif response.stop_reason == "refusal":
        print("[claude_client] WARNING: model refused the web search request")

    final_text = "".join(block.text for block in response.content if block.type == "text")
    return strip_citation_tags(final_text).strip()


# Matches citation markup the model sometimes writes inline after web search, incl. malformed variants:
# <cite index="10-1">, (cite index="10-1">, </cite>
_CITE_TAG = re.compile(r'[<(]/?cite(?:\s+index="[^"]*")?\s*>', re.IGNORECASE)


def strip_citation_tags(text: str) -> str:
    """Remove inline citation tags, keeping the cited text itself."""
    return _CITE_TAG.sub("", text)


def run_agent_json(
    system: str,
    user: str,
    model: str | None = None,
    max_tokens: int = 2048,
    effort: str | None = None,
) -> dict:
    """
    Call Claude and parse the response as JSON.
    Claude is instructed to respond with a JSON object only.
    """
    json_instruction = "\n\nIMPORTANT: Respond with a valid JSON object only. No markdown, no explanation outside the JSON."
    text = run_agent(system + json_instruction, user, model=model, max_tokens=max_tokens, effort=effort)

    # Strip markdown code fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text.strip())
    text = re.sub(r"\s*```$", "", text.strip())

    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"[claude_client] Failed to parse JSON response: {e}\nRaw: {text[:500]}")
