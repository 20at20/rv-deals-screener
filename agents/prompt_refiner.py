"""
Agent: Prompt Refiner
Layer: A (Agent) — AI reasoning, returns structured JSON

Receives analyst feedback cases + current prompts, one case at a time.
The model proposes small find-and-replace edits (not full rewrites); tools.prompt_edits applies
and validates them. A case's edits are applied all-or-nothing.
"""

import json

from tools.claude_client import load_prompt, model_for, run_agent_json
from tools.prompt_edits import apply_edits, lost_markers


def refine_prompts(feedback_cases: list[dict], prompts: dict[str, str]) -> dict:
    """
    Propose and apply edits for each feedback case, in order.

    Args:
        feedback_cases: list of {company, ai_decision, ai_comment, analyst_decision, analyst_note, ...}
        prompts: {"screener_system": str, "market_research_system": str, "team_research_system": str}

    Returns:
        {
          "prompts": {key: revised text},
          "cases": [{"case": dict, "status": "applied" | "no_change" | "rejected" | "error",
                     "applied": [edit], "rejected": [edit], "error": str}]
        }
        A case is "rejected" if any of its edits failed to apply or broke a required marker —
        in that case none of its edits are kept.
    """
    print(f"[prompt_refiner] Refining prompts based on {len(feedback_cases)} feedback cases...")
    system = load_prompt("prompt_refiner_system.md")
    current = dict(prompts)
    results = []

    for i, case in enumerate(feedback_cases):
        company = case.get("company", "unknown")
        print(f"[prompt_refiner] Case {i + 1}/{len(feedback_cases)}: {company}")

        prompt_text = "\n\n".join(f"--- {key} ---\n{text}" for key, text in current.items())
        case_for_model = {k: v for k, v in case.items() if not k.startswith("_")}
        user = f"CURRENT PROMPTS:\n\n{prompt_text}\n\n---\n\nFEEDBACK CASE:\n{json.dumps(case_for_model, indent=2, ensure_ascii=False)}"

        try:
            response = run_agent_json(system=system, user=user, model=model_for("refiner"), max_tokens=4096)
        except Exception as e:  # one bad response must not lose the whole run
            print(f"[prompt_refiner]   ERROR: {e}")
            results.append({"case": case, "status": "error", "applied": [], "rejected": [], "error": str(e)})
            continue

        edits = response.get("edits") or []
        # The model sometimes omits 'reason'; fall back to the analyst note so the changelog stays readable
        fallback_reason = f"Analyst note: {' '.join(str(case.get('analyst_note', '')).split())[:100]}"
        edits = [{**e, "reason": str(e.get("reason") or "").strip() or fallback_reason} for e in edits]
        if not edits:
            results.append({"case": case, "status": "no_change", "applied": [], "rejected": [], "error": ""})
            continue

        candidate, applied, rejected = apply_edits(current, edits)
        broken = {key: lost for key in candidate if (lost := lost_markers(key, current[key], candidate[key]))}
        if broken:
            rejected = rejected + [{**e, "rejected_because": f"would remove required markers {broken}"} for e in applied]
            applied = []

        if rejected:
            for e in rejected:
                print(f"[prompt_refiner]   REJECTED edit to {e.get('file')}: {e['rejected_because']}")
            results.append({"case": case, "status": "rejected", "applied": [], "rejected": rejected, "error": ""})
            continue

        current = candidate
        for e in applied:
            print(f"[prompt_refiner]   Applied edit to {e['file']}: {e.get('reason', '')}")
        results.append({"case": case, "status": "applied", "applied": applied, "rejected": [], "error": ""})

    print("[prompt_refiner] Done.")
    return {"prompts": current, "cases": results}
