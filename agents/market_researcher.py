"""
Agent: Market Researcher
Layer: A (Agent) — AI reasoning, returns structured text

Uses Claude with web search to research the market size and product/competition for a company.
Called once per deal; the output is short enough to pass to vc_screener as-is (no summary step).

Output format:
  ## MARKET
  Market: <Category>. <figures with year>. <large/not verdict>.
  ## PRODUCT & COMPETITION
  Product: ...
  Competition: ...
"""

from tools.claude_client import load_prompt, run_agent_with_web_search

SKIP_MESSAGE = "Market data cannot be reliably determined"


def research_market(company_website: str) -> str:
    """
    Research market and product/competition for a company.
    Returns a short text block (passed as context to the VC screener and written to the sheet).
    """
    print(f"[market_researcher] Researching market for: {company_website}")
    system = load_prompt("market_research_system.md")
    user = f"Research market and product for this company: {company_website}"
    result = run_agent_with_web_search(system=system, user=user, max_tokens=1500)

    # Strip narration preamble — slicing is more reliable than prompt instructions (lessons.md #7).
    # Try the normal section header first; fall back to the skip message.
    for marker in ("## MARKET", SKIP_MESSAGE):
        idx = result.find(marker)
        if idx > 0:
            result = result[idx:]
            break

    print(f"[market_researcher] Done ({len(result)} chars)")
    return result


def has_market_data(market_data: str) -> bool:
    """True if research produced real market content (not empty, not the skip message)."""
    text = market_data.strip()
    return bool(text) and not text.startswith(SKIP_MESSAGE)
