# lessons.md

Rules learned from real mistakes. Read this at the start of every session.
Updated by Claude whenever a correction is made during work.

---

## Format
Each entry: what went wrong → rule that prevents it from happening again.

## Rules

### 1. Web search loop must capture text only on the final turn
**What went wrong:** `run_agent_with_web_search` used `final_text = block.text` in every loop iteration. When Claude emits a partial sentence before calling a tool (e.g. "Tower's focus on Python runtimes may allow it to..."), that fragment overwrote `final_text` and ended up in the output.
**Rule:** Only collect text when `stop_reason != "tool_use"` (the final turn). Intermediate turns may contain partial thoughts that are not the result.

### 2. Web search loop needs a hard iteration cap
**What went wrong:** The `while True` loop had no limit. With a detailed prompt, Claude issued 5+ consecutive searches, making the run take many minutes and hit rate limits repeatedly.
**Rule:** Always cap the web search loop: `max_iterations` (resumes, now 3) and `max_searches` (the tool's `max_uses`, now 3 — each search costs $0.01 plus result tokens). Tell the prompt the budget too ("## SEARCH BUDGET") so the model plans its queries.

### 3. Calibrate max_tokens to fit the full expected output, not just suppress verbosity
**What went wrong (v1):** Adding "be concise" and "1-2 bullets per section" still produced 4,000–6,000 char outputs. Fixed by adding `max_tokens=500`.
**What went wrong (v2):** `max_tokens=500` cut the market research output mid-sentence — Claude's preamble narration ate into the budget before the structured content started.
**Rule:** Set `max_tokens` high enough to complete the full expected output — and on thinking models (Haiku 5.5, Opus 5.5) thinking counts toward it, so leave several thousand tokens of room (research: 8000, screener: 16000). Control length with the prompt, not a tight `max_tokens`; strip preamble in code (#7).

### 4. LinkedIn experience descriptions bloat tokens significantly
**What went wrong:** `_format_team_profiles` included full job description text for each experience entry. With 3 founders, this exceeded the free-tier 50K tokens/min rate limit on every call.
**Rule:** Cap what goes into the prompt: descriptions only for the 5 most recent roles, 300 chars each (they carry role scope the screener needs); education top 2; summary 150 chars. (Originally all descriptions were stripped — that lost signal once the rate limit was no longer the constraint.)

### 5. Free-tier Anthropic rate limits (50K tokens/min) are tight for this pipeline
**What went wrong:** Running two deals back-to-back with LinkedIn enrichment + market research exhausted the rate bucket within a minute, causing all calls to fail.
**Rule:** Keep the retry with 60s backoff on `RateLimitError` (`tools/claude_client._call_with_retry`). The account is now on a paid tier, so the fixed sleep between companies was removed (2026-12-09); if rate limits return, the retry handles them.

### 6. On Railway, use GOOGLE_CREDENTIALS_JSON not GOOGLE_CREDENTIALS_PATH
**What went wrong:** Railway env var was named `GOOGLE_CREDENTIALS_PATH` but set to the JSON content (not a file path). The code tried to open the JSON string as a filename and crashed with `FileNotFoundError`.
**Rule:** When deploying to Railway (or any cloud), always use `GOOGLE_CREDENTIALS_JSON` (the JSON content as a string). `GOOGLE_CREDENTIALS_PATH` is only for local runs where the file actually exists on disk. `tools/sheets.py` already handles both — just use the right variable name.

### 7. Strip unwanted model preamble in code, not via prompt instructions
**What went wrong:** The market researcher prompt said "Start directly with ## MARKET SIZE — no preamble". The model still narrated its entire research process ("I'll research...", "Now I have a clear picture...", "Perfect. Now I have...") before the structured output on every run.
**Rule:** When you need output to start at a specific marker, find that marker in code and slice. `result = result[result.find("## MARKET SIZE"):]` is reliable; prompt instructions for format suppression are not.

### 8. Always inject current date into prompts that do date-based reasoning
**What went wrong:** VC screener disqualified a 2026-founded company as "founded in the future" because the model's knowledge cutoff made it treat 2026 as a future year.
**Rule:** Any prompt that reasons about time (founding year, "4 years ago", recency) must receive `date.today()` in the user message. Never rely on the model's internal sense of "now".

### 9. Be exhaustively explicit about geographic rules in prompts
**What went wrong:** The screener prompt said "Europe, US, or Israel" and the model hallucinated "Western Europe only" — disqualifying Austrian founders as out-of-scope.
**Rule:** When a rule has a geographic scope, list explicit country examples (Austria, Poland, Romania, etc.). The model will fill in unstated assumptions from training data, which may not match your intent.

### 10. Apify harvestapi actor returns full profiles — no separate enrichment needed
**What went wrong (potential):** harvestapi~linkedin-company-employees returns full profile data (experience, education, skills) directly. Using it AND enrich_linkedin() would be redundant.
**Rule:** When using harvestapi for company employee scraping, normalize its output to the enrich_linkedin() schema in the tool layer so the workflow and formatter stay unchanged. Do not call enrich_linkedin() on top of it.

### 11. Server-side web search never stops with `tool_use` — handle `pause_turn`
**What went wrong:** `run_agent_with_web_search` looped on `stop_reason == "tool_use"`, which never happens for server tools (web search runs inside the API call). A long search stops with `pause_turn`, which the code treated as final — returning a half-finished answer.
**Rule:** For server tools, loop on `pause_turn`: append the assistant `response.content` and call again with NO extra user message. Cap the resumes and log a warning when the cap or `max_tokens` is hit.

### 12. gspread `batch_update` defaults to RAW, `update_cell` uses USER_ENTERED
**What went wrong (caught before shipping):** Replacing per-cell writes with `batch_update` would have stored Priority "1" as text instead of a number, silently breaking sheet filters/formulas.
**Rule:** When switching gspread write methods, pass `value_input_option=ValueInputOption.user_entered` explicitly. Check the library source for defaults before changing a write path.

### 13. The prompt refiner needs edits + validation + a judgment-capable model
**What went wrong:** Full-prompt rewrites by Haiku accumulated contradicting rules and would exceed the output limit as prompts grew. In testing, Haiku also turned vague notes ("not our market") into invented geography rules.
**Rule:** The refiner proposes find-and-replace edits; `tools/prompt_edits.py` rejects edits that don't match exactly once or that reduce the count of a required marker. Run it on `REFINER_MODEL` (Sonnet-class). Vague notes → no edit. Test any refiner change with a dry run on real feedback rows before letting it push.

### 14. Sheet columns hold free text — validate before using a cell as a key or an input
**What went wrong:** The duplicate check keyed on the raw "Company website" cell. Analysts type notes there ("Stealth mode", a company name), so after one "Stealth mode" row was screened, every other one would have been marked Duplicate, and market research ran on the literal words.
**Rule:** Before using a sheet cell as an identifier or API input, check its format (`sheets.looks_like_website`). Treat anything else as a note for the AI, never as a key. Grep the live sheet for unexpected values in a column before writing logic that depends on it.

### 15. Test a new tool version under the real limits before switching
**What went wrong:** Moving research to Haiku 5.5 with the newer web search tool (`web_search_20260318`, dynamic filtering) and `max_uses=3`: the tool ran all 3 searches in parallel inside a code container, re-ran the code, hit the cap and the agent wrote "my searches failed" into the market data. The basic `web_search_20250305` with the same cap returned good results at the same cost.
**Rule:** When changing model or tool version, run a live A/B on the same input with the production limits (max_uses, max_tokens) and read the output text, not just the cost. A newer tool version is not automatically better under tight caps.

---
*Last updated: 2026-12-09*
