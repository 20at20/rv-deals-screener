# Prompt Refinement Changelog

Each entry is a YAML block: date, case count, and per-file description of what changed and why.

---

- date: 2026-12-08
  cases: manual (analyst idea)
  changes:
    team_research_system.md:
      - "Team web search now runs for every deal. New Mode B: when LinkedIn profiles are passed in, they are the primary source and the search adds only a Public Footprint (trade-press interviews, founder-authored articles/Substack, conference talks, projects crediting the founder) and Additional Findings not on LinkedIn"
      - "Public Footprint section also added to Mode A (no LinkedIn); same-person check, max 3 items per founder, no directories/press releases"
      - "Domain Expertise Summary: removed policy/government-relations wording left by an earlier refinement (it applied to every company)"
    screener_system.md:
      - "New TEAM factor iii. Public Footprint: supporting evidence only — can confirm Market Expertise, role scope or tier-1 judgement; cannot alone raise a Doer tier or give Decision = 1; no footprint is not a negative and not a data gap"

---

- date: 2026-11-26
  cases: manual (user feedback round)
  changes:
    screener_system.md:
      - "Reliability split in two steps: new data_sufficiency + data_gaps fields judged from pipeline-computed DATA AVAILABILITY facts; conviction is capped by data_sufficiency (also enforced in code)"
      - "Doer tiers: ANY meaningful role at a well-known VC-backed startup/scaleup = GOOD (prior founding not required); removed contradicting MID/WEAK lines"
      - "Market factors: Timing removed, replaced by Product & Competition"
      - "Disqualifier #2: seed round in Additional context = round being raised now, not a disqualifier (fixes 6 wrong Decision=0 cases)"
      - "data_sufficiency judges presence of data, not quality; solo founder is not a gap; anchored to pipeline fact 'Founders with missing or empty profiles'"
      - "2026-11-27: startup-experience route to GOOD now requires a TIER-1 startup (category leader, $1B+ or top-tier-VC-backed at scale); model makes a quick tier-1 judgement, unsure = not tier-1 = MID. Re-scoring the 6 P1 deals of 2026-11-26: 4 stay P1, 2 drop to P2"
      - "Defined Market Expertise STRONG (~3+ years in target industry); MID + STRONG expertise = Decision 2 even if competition is crowded (regression found in testing: medium scenario dropped 2→3 after Timing removal)"
    market_research_system.md:
      - "Rewritten output: '## MARKET' one-sentence format (category first, >=1 figure with year, >$10B verdict, proxy stated) + '## PRODUCT & COMPETITION'; Timing and Scalability sections removed; ~120 words max"
    market_summary_system.md:
      - "Deleted — market output is now short enough to pass to the screener directly (one fewer API call per deal)"

---

- date: 2026-04-07 14:34 UTC
  cases: 7
  changes:
    screener_system.md:
      - "Added tone rule: do not speculate on market data for stealth companies"
      - "Tightened conviction definitions: High now requires 'all founders' LinkedIn data; Medium explicitly allows stealth/limited-market cases"
      - "Updated comment format: must explain conviction level with specific reasons, not just state it"
      - "Added end-of-prompt clarification: for stealth companies, note market opportunity cannot be assessed"
    market_research_system.md:
      - "Added stealth-mode guard at top: if company is in stealth, skip research and return standard fallback message"
    team_research_system.md:
      - "Added requirement to include company name, title, duration, and outcome/product shipped for each role"
      - "Tightened 'be concise' instruction to explicitly require per-role descriptions"

---

- date: 2026-04-11 15:08 UTC
  cases: 6
  changes:
    screener_system.md:
      - "Added rule: always provide conviction + multi-sentence comment even when data is limited"
    market_research_system.md:
      - "Extended stealth guard: also skip research if founder is transitioning between companies or startup details are ambiguous"
      - "Added final rule: only conduct market research when company status and market focus are clear and not in stealth mode"
    team_research_system.md:
      - "Added dedicated 'Founding/Early-Stage Experience' section requirement — critical for doer-status assessment"
      - "Added clarification: if founder transitioned to a new company, research only the prior company as execution evidence"

---

- date: 2026-04-11 16:02 UTC
  cases: 6
  changes:
    market_research_system.md:
      - "Consolidated stealth conditions into one unified check: stealth, unclear current startup, or ambiguous profile all trigger the same fallback"
    team_research_system.md:
      - "Added CRITICAL opening note: if founder recently transitioned, research only the previous company — do not treat current role as prior achievement"

---

- date: 2026-04-11 16:23 UTC
  cases: 7
  changes:
    screener_system.md:
      - "Revised comment format: removed 'key risk' from structure; conviction explanation is now always required with specific reasons"
      - "Tightened conviction definitions: High now requires 'clear execution history'; Medium requires strong team signal even without market data"
      - "MID tier expanded: added high-growth scaleups with demonstrated execution impact"
      - "WEAK tier expanded: added marketing-focused roles without product shipping or revenue generation"
      - "Disqualifier #1 clarified: US = USA only — HQ must be in the United States"
      - "IMPORTANT note expanded: stealth comment required; generic early-stage risks banned; blank fields banned; prior company exit uncertainty should reduce conviction, not count as a negative signal"
    market_research_system.md:
      - "Unified fallback message: merged two separate stealth/ambiguity messages into one standard response"
      - "Changed final rule to: when in doubt about stealth status, err on the side of caution and skip research"
    team_research_system.md:
      - "Added CRITICAL block at top about transitioning founders — mirrors screener rule"
      - "Added 'high-growth scaleups' to the C-level/VP experience focus list"
      - "Added requirement for specific descriptions of what was built, shipped, or accomplished in each role"
      - "Tightened 'be concise' instruction: marketing roles without product shipping must be explicitly marked as such"
      - "Added explicit STRUCTURE section with four ordered sections: Founding/Early-Stage, C-Level and VP, Product/Engineering Leadership, Domain Expertise"
2026-04-29 17:17 UTC | 13 cases | screener_system.md, market_research_system.md, team_research_system.md
2026-05-07 14:35 UTC | 17 cases | screener_system.md, market_research_system.md, team_research_system.md
2026-05-07 14:57 UTC | 8 cases | screener_system.md, market_research_system.md, team_research_system.md

- date: 2026-11-27 18:27 UTC
  cases: 6
  changes:
    screener_system.md:
      - "Analyst notes that any founding experience is a plus; this ensures prior founder history without a confirmed outcome still provides an upward nudge within MID rather than being treated as neutral or negative."
      - "Analyst rates Stripe experience as mid-high and treats it together with any founding experience as sufficient for Decision = 2; this ensures the combination of a tier-1 role plus prior founding history is explicitly recognized as a Decision = 2 signal even when neither alone reaches GOOD."
      - "AI applied Disqualifier #8 too aggressively when partial founder signals existed on the website; reinforcing that partial website data should lead to an attempt at assessment rather than immediate disqualification."
      - "Reinforces the rule against generic early-stage risks after the AI listed non-company-specific risks such as 'no shipped product' and 'lack of early validation'."
      - "Aligns screener comment guidance with analyst feedback: use full LinkedIn role detail in team assessment and limit stealth market commentary to a low-conviction brief note."
    team_research_system.md:
      - "The AI returned Disqualifier #8 without checking the company website, where the founders were listed; this fix ensures the website is always tried as a primary fallback source for founder identification."
      - "Analyst flagged that the website should be used as a fallback (plan C) for founder info — expanding the website-crawling instruction to include subpages and supplementary sources before giving up."
      - "Addresses analyst request to include each experience description from LinkedIn as valuable data for the screener."
    market_research_system.md:
      - "Fixes hallucinated market data: AI fabricated PE/VC screening TAM instead of researching the actual market category stated in the LinkedIn profile (Embodied AI / Robotics / B2C)."

---
