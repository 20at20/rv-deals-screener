"""
Agent: Describer
Layer: A (Agent) — AI summarization, returns one sentence

Writes the "Short description" column: what the company does, in one plain sentence.
Input is the market research when it found something, otherwise the start of the team data.
"""

from tools.claude_client import load_prompt, run_agent


def describe_company(company: str, context: str) -> str:
    """Return a one-sentence business description of `company` based on `context`."""
    return run_agent(
        system=load_prompt("short_description_system.md"),
        user=f"Company: {company}\n\n{context}",
        # The research model thinks first and thinking counts toward max_tokens;
        # the sentence itself is ~30 tokens. Low effort: this is a summary, not a judgment.
        max_tokens=1024,
        effort="low",
    )
