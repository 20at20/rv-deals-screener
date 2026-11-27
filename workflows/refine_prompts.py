"""
Workflow: Refine Prompts
Layer: W (Workflow) — deterministic pipeline, no AI branching logic

Collects analyst feedback from Google Sheet, passes it to the prompt refiner agent (which proposes
validated find-and-replace edits), pushes updated prompts to GitHub, logs the run in CHANGELOG.md,
and marks feedback rows by row number:
  - case applied or needed no change → 'Analyst Implemented' = Yes
  - case rejected (edit didn't apply / would break a required section) or errored → left blank,
    so it is visible and retried next run

Git history on GitHub serves as the full change log — every refinement is a
commit, so any version can be restored via `git checkout <sha>`.
"""

from datetime import datetime, timezone

import tools.github_client as github_client
import tools.sheets as sheets
from agents.prompt_refiner import refine_prompts
from tools.claude_client import load_prompt, model_for

SHEET_NAME = "Sheet1"
MIN_FEEDBACK_ROWS = 1
AI_COMMENT_CHARS = 800  # enough context for the refiner to see which rule the AI applied

PROMPT_FILES = {
    "screener_system": "agent_docs/prompts/screener_system.md",
    "market_research_system": "agent_docs/prompts/market_research_system.md",
    "team_research_system": "agent_docs/prompts/team_research_system.md",
}


def _yaml_quote(text: str) -> str:
    return '"' + " ".join(str(text).split()).replace('"', "'") + '"'


def _changelog_entry(results: list[dict], changed: list[str]) -> str:
    """YAML block matching the CHANGELOG.md header format."""
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"- date: {timestamp}", f"  cases: {len(results)}", "  changes:"]
    by_file: dict[str, list[str]] = {}
    for r in results:
        for e in r["applied"]:
            by_file.setdefault(f"{e['file']}.md", []).append(e.get("reason", "(no reason given)"))
    if not by_file:
        lines.append("    none: []")
    for filename, reasons in by_file.items():
        lines.append(f"    {filename}:")
        lines.extend(f"      - {_yaml_quote(reason)}" for reason in reasons)
    skipped = [r for r in results if r["status"] in ("rejected", "error")]
    if skipped:
        lines.append("  not_applied:")
        for r in skipped:
            why = r["error"] or "; ".join(e["rejected_because"] for e in r["rejected"])
            # Row number, never the company name: CHANGELOG.md is pushed to a PUBLIC repo
            row = r["case"]["_row_index"]
            lines.append(f"    - {_yaml_quote(f'sheet row {row} — {why}')}")
    return "\n".join(lines) + "\n\n---\n"


def run_refinement(sheet_id: str) -> None:
    print(f"[refine_prompts] Starting refinement run for sheet: {sheet_id} (model: {model_for('refiner')})")

    # ── 1. Collect unprocessed feedback ──────────────────────────────────────
    feedback_rows = sheets.get_feedback_rows(sheet_id, sheet_name=SHEET_NAME)
    if len(feedback_rows) < MIN_FEEDBACK_ROWS:
        print(f"[refine_prompts] Not enough feedback yet ({len(feedback_rows)}/{MIN_FEEDBACK_ROWS} required). Stopping.")
        return

    # ── 2. Load current prompts ───────────────────────────────────────────────
    original = {key: load_prompt(f"{key}.md") for key in PROMPT_FILES}

    # ── 3. Build feedback cases ───────────────────────────────────────────────
    feedback_cases = [
        {
            "company": row.get("Company website") or row.get("Founder Linkedins") or "unknown",
            "ai_decision": row.get("Priority", ""),
            "ai_comment": row.get("Comments", "")[:AI_COMMENT_CHARS],
            "analyst_decision": row.get("Analyst Decision", ""),
            "analyst_note": row.get("Analyst Note", ""),
            "_row_index": row["_row_index"],
        }
        for row in feedback_rows
    ]

    # ── 4. Refine prompts (edits proposed by agent, validated by tool) ───────
    result = refine_prompts(feedback_cases=feedback_cases, prompts=original)
    revised, case_results = result["prompts"], result["cases"]

    # ── 5. Push changed prompts to GitHub ─────────────────────────────────────
    changed = []
    for key, path in PROMPT_FILES.items():
        if revised[key].strip() != original[key].strip():
            github_client.update_file(
                path=path,
                content=revised[key],
                commit_message=f"Refine {key}.md based on analyst feedback ({len(feedback_cases)} cases)",
            )
            changed.append(f"{key}.md")
        else:
            print(f"[refine_prompts] No changes to {key}.md")

    # ── 6. Append to CHANGELOG.md ─────────────────────────────────────────────
    current_log = github_client.read_file("CHANGELOG.md")
    github_client.update_file(
        path="CHANGELOG.md",
        content=current_log.rstrip("\n") + "\n\n" + _changelog_entry(case_results, changed),
        commit_message=f"Changelog: refinement run ({len(feedback_cases)} cases)",
    )

    # ── 7. Mark processed feedback rows (by row number — robust to duplicate websites) ─
    marked = 0
    for r in case_results:
        if r["status"] not in ("applied", "no_change"):
            continue
        sheets.update_row(
            sheet_id=sheet_id,
            sheet_name=SHEET_NAME,
            match_col="Company website",
            match_val=r["case"]["company"],
            updates={"Analyst Implemented": "Yes"},
            row_index=r["case"]["_row_index"],
        )
        marked += 1

    counts = {s: sum(1 for r in case_results if r["status"] == s) for s in ("applied", "no_change", "rejected", "error")}
    print(f"[refine_prompts] Done. Changed: {', '.join(changed) or 'none'}. Cases: {counts}. {marked} rows marked as implemented.")
