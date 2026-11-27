"""
Tool: Prompt edit applier
Layer: T (Tool) — stateless, no AI

Applies find-and-replace edits (proposed by the prompt refiner agent) to prompt texts,
and validates that every prompt still contains the markers the code depends on.

Why edits instead of full rewrites: a full rewrite of all prompts grows with every run until it
exceeds the model's output limit, and can silently drop rules. An edit can only touch the exact
text it names, and is rejected if that text is not found exactly once.
"""

# Markers that must survive any edit. Each one is something code parses or slices on,
# or a section the scoring logic depends on.
REQUIRED_MARKERS: dict[str, list[str]] = {
    "screener_system": [
        '"decision"', '"conviction"', '"comment"', '"data_sufficiency"', '"data_gaps"',
        "## RELIABILITY", "## FACTORS", "## DISQUALIFIERS", "## SCORING",
    ],
    "market_research_system": [
        "## MARKET", "## PRODUCT & COMPETITION",
        "Market data cannot be reliably determined",  # agents.market_researcher.SKIP_MESSAGE
    ],
    "team_research_system": [
        "## TEAM RESEARCH",  # agents.team_researcher slices on this
    ],
}


def missing_markers(prompt_key: str, text: str) -> list[str]:
    """Return the required markers that are absent from text (empty list = valid)."""
    return [m for m in REQUIRED_MARKERS.get(prompt_key, []) if m not in text]


def lost_markers(prompt_key: str, before: str, after: str) -> list[str]:
    """
    Return required markers that appear fewer times after the edit than before.
    Stricter than missing_markers: a marker can occur more than once (e.g. in a format template
    AND an example), and deleting one occurrence still removes a section.
    """
    return [m for m in REQUIRED_MARKERS.get(prompt_key, []) if after.count(m) < max(before.count(m), 1)]


def apply_edits(prompts: dict[str, str], edits: list[dict]) -> tuple[dict[str, str], list[dict], list[dict]]:
    """
    Apply edits [{file, old, new, reason}] to a copy of prompts {key: text}.

    Each edit is checked independently:
      - file must be a known prompt key
      - old must be non-empty and occur exactly once in the current text
    Edits are applied in order, so a later edit sees the result of earlier ones.

    Returns (new_prompts, applied, rejected); each rejected edit gets a 'rejected_because' field.
    Does NOT validate markers — call missing_markers() on the result.
    """
    result = dict(prompts)
    applied, rejected = [], []
    for edit in edits:
        key = edit.get("file", "")
        old = edit.get("old", "")
        new = edit.get("new", "")
        if key not in result:
            rejected.append({**edit, "rejected_because": f"unknown prompt '{key}'"})
            continue
        if not old:
            rejected.append({**edit, "rejected_because": "empty 'old' text"})
            continue
        count = result[key].count(old)
        if count != 1:
            reason = "old text not found" if count == 0 else f"old text matches {count} places (ambiguous)"
            rejected.append({**edit, "rejected_because": reason})
            continue
        result[key] = result[key].replace(old, new, 1)
        applied.append(edit)
    return result, applied, rejected
