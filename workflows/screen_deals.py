"""
Workflow: Screen Deals
Layer: W (Workflow) — deterministic pipeline, no AI branching logic

Founder lookup per row (first source that works):
  - Founder Linkedins present → enrich those URLs directly
  - Company website only      → 1a. contact DB (find_founders) → URLs → enrich_linkedin
                                1b. LinkedIn company page (get_company_founders) → full profiles
  - Neither found             → team web search alone (research_team)

Per-deal steps: see process_one_deal() docstring.

Run-level rules (screen_all_deals):
  - A row whose website domain was already screened is skipped: Make analysis = "Duplicate"
  - A row that raises is marked: Make analysis = "Error", error message in Comments
    (set Make analysis back to "Yes" to retry)
"""

import re

import tools.apify as apify
import tools.sheets as sheets
from agents.describer import describe_company
from agents.market_researcher import has_market_data, research_market
from agents.team_researcher import research_team
from agents.vc_screener import score_deal
from tools.claude_client import model_for

SHEET_NAME = "Sheet1"


def _parse_linkedin_urls(raw: str) -> list[str]:
    """
    Extract valid LinkedIn URLs from a string; splits on comma, semicolon, newline, or whitespace.
    Strips quotes/brackets around each URL: copying a multi-line cell in Google Sheets wraps it in "...".
    """
    urls = [
        re.sub(r"[\u200B-\u200D\uFEFF\u2060]", "", u).strip().strip("\"'\u201C\u201D\u2018\u2019\u00AB\u00BB<>()[]")
        for u in re.split(r"[,;\n\r\s]+", raw)
    ]
    return [u for u in urls if re.match(r"^https?://.+", u, re.IGNORECASE)]


def _format_team_profiles(profiles: list[dict]) -> str:
    """
    Turn LinkedIn profile dicts into the plain-text block the AI agents read (and the sheet's 'Team data').

    Input: profiles in the enrich_linkedin() schema — tools/apify.py normalizes every scraper to it.
    One block per founder, separated by a dashed line:
        FOUNDER: <name> / Location / Followers / Profile Summary / Top Experience / Education
    Size limits keep the prompt small without losing signal (lessons.md #4):
    summary 150 chars; job descriptions only for the 5 most recent roles, 300 chars each; top 2 schools.
    """
    blocks = []
    for f in profiles:
        summary = (f.get("summary") or "").replace("\n", " ")[:150]

        exp_lines = []
        experiences = f.get("experiences") or []
        for i, e in enumerate(experiences):
            starts = e.get("starts_at") or ""
            ends = e.get("ends_at") or ""
            period = f"{starts}–{ends}" if ends else starts
            line = f"- {e.get('title')} at {e.get('company')} ({period})"
            if i < 5:
                description = " ".join((e.get("description") or "").split())
                if description:
                    line += f"\n  {description[:300]}"
            exp_lines.append(line)

        edu_lines = [
            f"- {e.get('degree_name')}, {e.get('school')}"
            for e in (f.get("education") or [])[:2]
        ]

        block = (
            f"FOUNDER: {f.get('full_name')}\n"
            f"Location: {f.get('country')}\n"
            f"Followers: {f.get('follower_count')}\n\n"
            f"Profile Summary:\n{summary}\n\n"
            f"Top Experience:\n" + "\n".join(exp_lines) + "\n\n"
            f"Education:\n" + "\n".join(edu_lines)
        )
        blocks.append(block)

    return "\n\n----------------------\n\n".join(blocks)


def _lookup(label: str, errors: list[str], empty, fn, *args):
    """Run an Apify lookup. On failure, record '<label> failed: <reason>' in errors and return `empty`,
    so the fallback chain continues but the failure is not mistaken for 'nothing found'."""
    try:
        return fn(*args)
    except apify.ApifyError as e:
        errors.append(f"{label} failed: {e}")
        return empty


def _data_availability(
    team_source: str,
    founder_urls_found: int,
    profiles: list[dict],
    has_website: bool,
    market_status: str,
    has_additional_context: bool,
    lookup_errors: list[str] | None = None,
    website_note: str = "",
) -> str:
    """Factual summary of what data the pipeline collected — the screener judges data sufficiency from it."""
    lines = [f"- Team data source: {team_source}"]
    if team_source.startswith("LinkedIn profiles"):
        with_history = sum(1 for p in profiles if p.get("experiences"))
        if founder_urls_found:
            lines.append(f"- Founder LinkedIn URLs found: {founder_urls_found}; profiles retrieved: {len(profiles)}")
        else:
            lines.append(f"- Founder profiles retrieved: {len(profiles)}")
        lines.append(f"- Profiles with work history: {with_history} of {len(profiles)}")
        missing = max(founder_urls_found - len(profiles), 0) + (len(profiles) - with_history)
        lines.append(f"- Founders with missing or empty profiles: {missing}")
    if has_website:
        lines.append("- Company website: provided")
    elif website_note:
        lines.append(f"- Company website: not provided (the field contains the text {website_note[:80]!r})")
    else:
        lines.append("- Company website: not provided")
    lines.append(f"- Market/product research: {market_status}")
    lines.append(f"- Analyst additional context: {'provided' if has_additional_context else 'none'}")
    if lookup_errors:
        lines.append(f"- Lookup errors (data may exist but could not be fetched): {'; '.join(lookup_errors)}")
    return "\n".join(lines)


def process_one_deal(sheet_id: str, row: dict) -> int:
    """
    Screen one sheet row end to end and write the results back to that row. Returns the Priority (0–3).

    Steps (each marked by a `# ──` comment below; also described in README "How one deal flows"):
      1. collect founder LinkedIn profiles  (sheet URLs, or website → contact DB → company page)
      2. enrich URLs into full profiles
      3. team web search                    (always; adds a public footprint when LinkedIn exists)
      4. market research                    (skipped for stealth companies)
      5. score with the VC screener         (gets a factual data-availability block computed here)
      6. one-sentence description
      7. write everything to the row in one batch

    Raises on rows it cannot process (no LinkedIn, no usable website/name). screen_all_deals()
    catches that and marks the row 'Error'. Apify lookup failures do NOT raise: they are recorded
    in lookup_errors and passed to the screener, so "lookup failed" is never read as "no founders".
    """
    website_cell = (row.get("Company website") or "").strip()
    founder_linkedin_raw = (row.get("Founder Linkedins") or "").strip()
    additional_context = (row.get("Additional context") or "").strip()

    # Analysts sometimes type a note instead of a URL ("Stealth mode", a company name).
    # Only a real website is used as a website (Apify domain lookup, market research target, dedupe);
    # anything else is kept as a note.
    company_website = website_cell if sheets.looks_like_website(website_cell) else ""
    website_note = "" if company_website else website_cell
    note_says_stealth = "stealth" in website_note.lower()

    print(f"\n[workflow] Processing: {website_cell or founder_linkedin_raw or '(empty row)'}")

    # ── 1. Collect founder profiles ───────────────────────────────────────
    linkedin_urls: list[str] = []
    pre_fetched_profiles: list[dict] = []
    lookup_errors: list[str] = []

    if founder_linkedin_raw:
        linkedin_urls = _parse_linkedin_urls(founder_linkedin_raw)
        match_col, match_val = "Founder Linkedins", founder_linkedin_raw
    elif company_website:
        match_col, match_val = "Company website", company_website

        # Step 1a: contact DB — fast, returns URLs for enrichment
        founders_raw = _lookup("contact DB lookup", lookup_errors, [], apify.find_founders, company_website)
        linkedin_urls = [f["linkedin"] for f in founders_raw if f.get("linkedin")]

        # Step 1b: LinkedIn company page — returns full profiles directly, no enrichment needed
        if not linkedin_urls:
            company_linkedin_url = _lookup("company LinkedIn lookup", lookup_errors, "",
                                           apify.get_company_linkedin_url, company_website)
            if company_linkedin_url:
                pre_fetched_profiles = _lookup("LinkedIn company page scrape", lookup_errors, [],
                                               apify.get_company_founders, company_linkedin_url)
    elif website_note and not note_says_stealth:
        # Only a company name, no URL: Apify needs a domain, so go straight to web research below
        match_col, match_val = "Company website", website_note
    else:
        raise ValueError("Row has no Founder Linkedins and no usable Company website/name — skipping")

    # ── 2. Enrich or use pre-fetched profiles ─────────────────────────────
    if pre_fetched_profiles:
        profiles = pre_fetched_profiles
    elif linkedin_urls:
        profiles = _lookup("LinkedIn profile enrichment", lookup_errors, [], apify.enrich_linkedin, linkedin_urls)
    else:
        profiles = []
    profiles = [p for p in profiles if p.get("full_name")]
    linkedin_team_data = _format_team_profiles(profiles) if profiles else ""

    # ── 3. Web search on the team — every deal ────────────────────────────
    # With LinkedIn: the agent builds on the profiles and adds the public footprint
    # (interviews, articles, talks, credited projects). Without: full team research.
    team_target = company_website or founder_linkedin_raw or website_note
    if linkedin_team_data:
        team_source = "LinkedIn profiles + web search (public footprint)"
        try:
            web_team_data = research_team(team_target, linkedin_profiles=linkedin_team_data)
        except Exception as e:  # LinkedIn data alone is enough to score — don't lose the deal
            print(f"[workflow] Founder web search failed: {e}")
            lookup_errors.append(f"founder web search failed: {type(e).__name__}")
            web_team_data = ""
        team_data = linkedin_team_data + (f"\n\n{web_team_data}" if web_team_data else "")
    else:
        team_data = research_team(team_target)
        team_source = "web search only (no LinkedIn profiles retrieved)"

    # ── 4. Research market + product/competition ─────────────────────────
    # Stealth check on the primary team source only: a web article mentioning
    # "stealth mode" in passing must not switch off market research.
    is_stealth = note_says_stealth or any(
        phrase in (linkedin_team_data or team_data).lower()
        for phrase in ("stealth startup", "stealth company", "stealth mode")
    )
    market_target = company_website or website_note  # a company name is still researchable
    market_data = research_market(market_target) if (market_target and not is_stealth) else ""
    if is_stealth:
        market_status = "skipped — stealth company (not expected)"
    elif not market_target:
        market_status = "skipped — no company website"
    elif has_market_data(market_data):
        market_status = "found"
    else:
        market_status = "attempted, nothing reliable found"

    # ── 5. Score ─────────────────────────────────────────────────────────
    data_availability = _data_availability(
        team_source=team_source,
        founder_urls_found=len(linkedin_urls),
        profiles=profiles,
        has_website=bool(company_website),
        market_status=market_status,
        has_additional_context=bool(additional_context),
        lookup_errors=lookup_errors,
        website_note=website_note,
    )
    print(f"[workflow] Data availability:\n{data_availability}")
    result = score_deal(
        team_data=team_data,
        market_data=market_data,
        additional_context=additional_context,
        data_availability=data_availability,
    )

    # ── 6. Short description ──────────────────────────────────────────────
    context_for_description = market_data if has_market_data(market_data) else team_data[:800]
    short_description = describe_company(company_website or website_note, context_for_description)

    # ── 7. Write back ─────────────────────────────────────────────────────
    header_lines = []
    if result.get("data_sufficiency"):
        gaps = result.get("data_gaps", "")
        has_gaps = gaps and gaps.strip().lower() != "none"
        header_lines.append(f"Data: {result['data_sufficiency']}" + (f" — {gaps}" if has_gaps else ""))
    if result.get("conviction"):
        header_lines.append(f"Conviction: {result['conviction']}")
    comment = "\n".join(header_lines) + "\n\n" + result["comment"] if header_lines else result["comment"]

    updates = {
        "Priority": result["decision"],
        "Comments": comment,
        "Team data": team_data,
        "Market data": market_data,
        "Make analysis": "Done",
        "Short description": short_description,
    }

    sheets.update_row(
        sheet_id=sheet_id,
        sheet_name=SHEET_NAME,
        match_col=match_col,
        match_val=match_val,
        updates=updates,
        row_index=row.get("_row_index"),
    )
    print(f"[workflow] ✓ {company_website or founder_linkedin_raw} → Priority {result['decision']}")
    return result["decision"]


def _mark_row(sheet_id: str, row: dict, updates: dict) -> None:
    """Write a status to a row. Never raises — a failed status write must not stop the run."""
    try:
        sheets.update_row(
            sheet_id=sheet_id,
            sheet_name=SHEET_NAME,
            match_col="Company website",
            match_val=(row.get("Company website") or "").strip(),
            updates=updates,
            row_index=row.get("_row_index"),
        )
    except Exception as e:
        print(f"[workflow] WARNING: could not write status to row {row.get('_row_index')}: {e}")


def screen_all_deals(sheet_id: str) -> None:
    """
    Poll Google Sheet for pending rows and process each one.
    Each company is processed independently — one failure never stops the loop.
    """
    print(f"[workflow] Starting screen run for sheet: {sheet_id}")
    print(f"[workflow] Models — research: {model_for('research')}, screener: {model_for('screener')}")
    rows = sheets.get_pending_rows(sheet_id, sheet_name=SHEET_NAME)

    if not rows:
        print("[workflow] Nothing to process.")
        return

    # domain → (row_index, priority) of rows already screened; updated as this run progresses
    screened = sheets.get_screened_websites(sheet_id, sheet_name=SHEET_NAME)

    errors, duplicates, succeeded = [], [], 0
    for row in rows:
        company = row.get("Company website") or row.get("Founder Linkedins") or "unknown"
        domain = sheets.dedupe_key(row.get("Company website") or "")

        # ── Duplicate check (before any paid API call) ───────────────────
        if domain in screened and screened[domain][0] != row.get("_row_index"):
            orig_row, orig_priority = screened[domain]
            print(f"[workflow] SKIP duplicate '{company}' — already screened in row {orig_row}")
            _mark_row(sheet_id, row, {
                "Make analysis": "Duplicate",
                "Comments": f"Already screened in row {orig_row} (Priority {orig_priority}). "
                            f"To re-screen, clear the Priority in row {orig_row} and set this row to 'Yes'.",
            })
            duplicates.append(company)
            continue

        try:
            decision = process_one_deal(sheet_id, row)
            succeeded += 1
            if domain:
                screened.setdefault(domain, (row.get("_row_index"), str(decision)))
        except Exception as e:
            print(f"[workflow] ERROR processing '{company}': {e}")
            errors.append((company, str(e)))
            _mark_row(sheet_id, row, {
                "Make analysis": "Error",
                "Comments": f"Error: {str(e)[:500]}\n\nSet 'Make analysis' back to 'Yes' to retry.",
            })

    print(f"\n[workflow] Run complete. {succeeded} succeeded, {len(duplicates)} duplicates skipped, "
          f"{len(errors)} failed (of {len(rows)} pending).")
    if errors:
        print("[workflow] Failures:")
        for company, err in errors:
            print(f"  - {company}: {err}")
