"""
Agent: VC Screener
Layer: A (Agent) — AI reasoning, returns structured JSON

Takes formatted team data + market/product research + pipeline-computed data availability facts
and produces a VC score.
Output: {"decision", "comment", "conviction", "data_sufficiency", "data_gaps"}
"""

from datetime import date

from tools.claude_client import load_prompt, model_for, run_agent_json

# Highest conviction allowed for each data_sufficiency level (Decision 0 is exempt — see prompt).
_CONVICTION_RANK = {"Low": 0, "Medium": 1, "High": 2}
_MAX_CONVICTION = {"Insufficient": "Low", "Partial": "Medium", "Sufficient": "High"}


def _cap_conviction(conviction: str, data_sufficiency: str, decision: int) -> str:
    """Enforce in code that conviction never exceeds what the data supports (prompt rules alone are not reliable)."""
    cap = _MAX_CONVICTION.get(data_sufficiency)
    if decision == 0 or cap is None or conviction not in _CONVICTION_RANK:
        return conviction
    if _CONVICTION_RANK[conviction] > _CONVICTION_RANK[cap]:
        print(f"[vc_screener] Capping conviction {conviction} → {cap} (data {data_sufficiency})")
        return cap
    return conviction


def score_deal(
    team_data: str,
    market_data: str,
    additional_context: str = "",
    data_availability: str = "",
) -> dict:
    """
    Score a startup deal based on team and market data.

    data_availability: factual block computed by the workflow (founder/profile counts, market data present, ...).
                       The screener uses it to judge data sufficiency before conviction.

    Returns:
        {"decision": int, "comment": str, "conviction": str, "data_sufficiency": str, "data_gaps": str}
        decision:
        - 0 = Disqualified (hard red flag confirmed with 100% certainty)
        - 1 = High Priority
        - 2 = Medium Priority
        - 3 = Low Priority / Pass
    """
    print("[vc_screener] Scoring deal...")
    system = load_prompt("screener_system.md")
    today = date.today().strftime("%Y-%m-%d")
    user = f"Today's date: {today}\n\n"
    if data_availability:
        user += f"DATA AVAILABILITY (computed by pipeline — factual):\n{data_availability}\n\n"
    user += f"TEAM DATA:\n{team_data}\n\nMARKET, PRODUCT & COMPETITION:\n{market_data or '(none)'}"
    if additional_context:
        user += f"\n\nAdditional context from analyst:\n{additional_context}"

    # Opus thinks before answering and thinking counts toward max_tokens: 2048 could cut the JSON off.
    result = run_agent_json(system=system, user=user, model=model_for("screener"), max_tokens=16000, effort="high")

    decision = result.get("decision")
    if decision not in (0, 1, 2, 3):
        raise ValueError(
            f"[vc_screener] Invalid decision value: {decision!r}. Expected 0, 1, 2, or 3."
        )

    data_sufficiency = result.get("data_sufficiency", "")
    data_gaps = result.get("data_gaps", "")
    conviction = _cap_conviction(result.get("conviction", ""), data_sufficiency, decision)

    print(f"[vc_screener] Decision: {decision} | Data: {data_sufficiency} | Conviction: {conviction}")
    return {
        "decision": decision,
        "comment": result.get("comment", ""),
        "conviction": conviction,
        "data_sufficiency": data_sufficiency,
        "data_gaps": data_gaps,
    }
