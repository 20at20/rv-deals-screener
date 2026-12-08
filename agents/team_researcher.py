"""
Agent: Team Researcher (web search)
Layer: A (Agent) — AI reasoning, returns structured text

Runs for EVERY deal:
  - No LinkedIn data  → full team research from the web (founders, career history, public footprint).
  - LinkedIn provided → LinkedIn is the primary source; the web search adds only what LinkedIn
                        lacks: founder interviews, founder-authored articles/Substack, conference
                        talks, projects that credit the founder, and facts that verify or contradict
                        the profiles.
"""

from tools.claude_client import load_prompt, run_agent_with_web_search

MARKER = "## TEAM RESEARCH"


def research_team(company: str, linkedin_profiles: str = "") -> str:
    """
    Research the founding team of `company` (website, LinkedIn URL(s) or company name) with web search.
    Returns a text section starting with '## TEAM RESEARCH' (passed to the VC screener).
    """
    mode = "public footprint (LinkedIn provided)" if linkedin_profiles else "full team research"
    print(f"[team_researcher] {mode} for: {company}")
    system = load_prompt("team_research_system.md")

    if linkedin_profiles:
        user = (
            f"Company: {company}\n\n"
            "LINKEDIN PROFILES (already retrieved — primary source):\n"
            f"{linkedin_profiles}"
        )
    else:
        user = f"Research founding team for this company: {company}"

    result = run_agent_with_web_search(system=system, user=user)

    idx = result.find(MARKER)
    if idx > 0:
        result = result[idx:]

    print(f"[team_researcher] Done ({len(result)} chars)")
    return result
