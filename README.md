# RV Deals Screener

An AI-powered pipeline for pre-screening early-stage startup deals. Reads companies from a Google Sheet, runs multi-agent research, and writes a structured investment memo back to the sheet — ready for analyst review.

## What it does

For each company row in Google Sheets the pipeline:

1. **Finds the team** — founder LinkedIn profiles via Apify (contact DB → LinkedIn company page), then Claude web search on every deal: with LinkedIn it adds the founders' public footprint (trade-press interviews, own articles/Substack, conference talks, credited projects); without LinkedIn it researches the whole team
2. **Researches market & product** — Claude web search: one-line market size (sector, figure + year, >$10B verdict) plus product & competition
3. **Screens with a VC lens** — first judges whether the collected data is sufficient, then assigns a Priority (0–3) with a conviction level capped by that data sufficiency
4. **Learns from analysts** — a prompt refiner turns analyst feedback in the sheet into small, validated edits to the prompts

Results are written back to the same row so analysts see everything in one place.

## Architecture

```
main.py / server.py
   │
   ├── workflows/screen_deals.py       ← screening pipeline (W layer)
   │      ├── agents/team_researcher.py      ← Claude + web search
   │      ├── agents/market_researcher.py    ← Claude + web search
   │      ├── agents/vc_screener.py          ← Claude, the Priority decision
   │      └── agents/describer.py            ← Claude, one-sentence description
   │
   └── workflows/refine_prompts.py     ← analyst feedback → prompt edits (W layer)
          └── agents/prompt_refiner.py       ← Claude

tools/  (stateless, no AI)
  ├── sheets.py         Google Sheets read/write, domain normalization
  ├── apify.py          LinkedIn founder lookup (raises ApifyError on failure)
  ├── claude_client.py  Anthropic API, web search loop, per-role model config
  ├── prompt_edits.py   applies + validates the refiner's find-and-replace edits
  └── github_client.py  pushes refined prompts + PROMPT_CHANGELOG.md to GitHub
```

The project follows the **WAT framework**: Tools → Agents → Workflows. Prompts live in versioned files under `agent_docs/prompts/`, never inline.

## Setup

### Prerequisites

- Python 3.10+
- A Google Cloud service account with Sheets API enabled
- An Apify account
- An Anthropic API key

### Installation

```bash
git clone <this-repo>
cd <repo-folder>
pip install -r requirements.txt
```

### Credentials

```bash
cp .env.template .env
```

Fill in `.env`:

```
ANTHROPIC_API_KEY=sk-ant-...
APIFY_API_KEY=apify_api_...
GOOGLE_SHEET_ID=<your sheet id>
GOOGLE_CREDENTIALS_PATH=/path/to/service-account.json
WEBHOOK_SECRET=<random string, used by server.py — required, the server rejects all requests without it>
GITHUB_TOKEN=ghp_...      # optional, needed for prompt refinement
GITHUB_REPO=owner/repo    # optional

# Optional model overrides (defaults in tools/claude_client.py MODEL_DEFAULTS)
RESEARCH_MODEL=claude-haiku-5-5   # market/team web research, short description
SCREENER_MODEL=claude-opus-5-5    # the Priority decision
REFINER_MODEL=claude-sonnet-4-6   # prompt refiner
```

Download your service account JSON from Google Cloud Console and point `GOOGLE_CREDENTIALS_PATH` at it. The service account needs **Editor** access to your Google Sheet.

### Google Sheet format

The sheet (tab `Sheet1`) must have a header row with these columns:

| Column | Written by | Description |
|--------|-----------|-------------|
| `Company website` | analyst | Company URL (this or `Founder Linkedins` is required) |
| `Founder Linkedins` | analyst | Optional founder profile URLs (comma/space/newline separated) — skips founder lookup |
| `Additional context` | analyst | Optional facts (round size, revenue…) treated as first-party data |
| `Make analysis` | both | Set to `Yes` to queue a row. Pipeline sets `Done`, `Duplicate`, or `Error` |
| `Short description` | pipeline | One-sentence description of the business |
| `Priority` | pipeline | 0 = disqualified, 1 = high, 2 = medium, 3 = low/pass |
| `Comments` | pipeline | `Data:` sufficiency + gaps, `Conviction:`, then the reasoning (or the error / duplicate note) |
| `Team data`, `Market data` | pipeline | Raw research the decision was based on |
| `Analyst`, `Analyst Decision`, `Analyst Note` | analyst | Feedback for the prompt refiner |
| `Analyst Implemented` | both | `No` = refiner should process it (blank rows are ignored); refiner sets `Yes` once applied |

**Statuses:** `Duplicate` — the website's domain was already screened (Comments names the row); `Error` — the run failed (Comments has the reason; set back to `Yes` to retry).

## Running

### Local — one-shot

```bash
python main.py
```

Processes all rows where `Make analysis` is `Yes`.

### Local — webhook server

```bash
python server.py
```

Starts a Flask server on port 8080 (configurable via `PORT`). Two endpoints:

- `POST /run` — triggers `screen_deals` in a background thread
- `POST /refine` — triggers the prompt refinement workflow

Both require the `X-Webhook-Secret` header to match `WEBHOOK_SECRET` (requests are rejected if it is not configured). Only one job runs at a time: a second call while a job is running returns `409`.

## Deployment (Railway)

The repo includes a `Procfile` for Railway:

```
web: python server.py
```

Set all env vars from `.env` in Railway's dashboard, plus:

- `GOOGLE_CREDENTIALS_JSON` — paste the full contents of your service account JSON (Railway doesn't support file paths)

Railway auto-deploys on push to `main`.

### Triggering from Google Sheets

An Apps Script button in the sheet calls `POST /run` with the `X-Webhook-Secret` header. Set `WEBHOOK_SECRET` in both Railway env vars and the Apps Script Script Properties.

## Project structure

```
agents/              AI agents (one job each, structured I/O)
agent_docs/          WAT framework doc + versioned prompt files (prompts/)
tools/               Stateless API wrappers
workflows/           Orchestration pipelines
tests/unit/          Offline unit tests (pytest, no API calls)
scripts/live/        Manual LIVE checks of one agent — call paid APIs
apps_script/         Copy of the Google Sheets button script
main.py              CLI entry point
server.py            Webhook server
PROMPT_CHANGELOG.md  Why each prompt rule was added
lessons.md           Rules learned from past mistakes
```

## Development

```bash
pip install -r requirements-dev.txt

# Offline unit tests — free, under a second
pytest

# Live checks — real API calls, cost money; edit SCENARIO / COMPANY_URL inside first
python -m scripts.live.vc_screener
python -m scripts.live.market_researcher
python -m scripts.live.team_researcher
```

`pytest.ini` limits pytest to `tests/unit/`; the live checks are kept outside `tests/` so they never run by accident.

Prompts live in `agent_docs/prompts/`. Edit them there; the agents load them at runtime. `tests/unit` checks that every prompt still contains the markers the code depends on (`tools/prompt_edits.py` → `REQUIRED_MARKERS`).
