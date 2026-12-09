"""
Offline unit tests — no API calls, no sheet access, no cost. Run with:  pytest

The scripts in scripts/live/ are manual LIVE tests that call paid APIs;
pytest.ini restricts collection to tests/unit so they never run by accident.
"""

import threading
import time

import httpx
import pytest

import tools.apify as apify
import tools.sheets as sheets
import workflows.screen_deals as screen
from agents.market_researcher import has_market_data
from agents.vc_screener import _cap_conviction
from tools.claude_client import load_prompt, model_for, strip_citation_tags
from tools.prompt_edits import REQUIRED_MARKERS, apply_edits, lost_markers, missing_markers


# ── Tools ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("https://www.Pedlar.de/en/", "pedlar.de"),
    ("http://tower.dev", "tower.dev"),
    ("neuraltrust.ai/", "neuraltrust.ai"),
    ("https://www.regicap.com?ref=x", "regicap.com"),
    ("  https://app.foo.io:443/path ", "app.foo.io"),
    ("", ""),
])
def test_normalize_domain(raw, expected):
    assert sheets.normalize_domain(raw) == expected


def test_strip_citation_tags_keeps_text():
    text = 'Market: X. (cite index="10-1">$36B in 2025</cite>. Keep (citation needed).'
    assert strip_citation_tags(text) == "Market: X. $36B in 2025. Keep (citation needed)."


def test_model_for_env_override(monkeypatch):
    monkeypatch.setenv("SCREENER_MODEL", "claude-test")
    assert model_for("screener") == "claude-test"
    monkeypatch.setenv("SCREENER_MODEL", "  ")
    assert model_for("screener") == "claude-opus-5-5"


def test_apify_http_error_raises(monkeypatch):
    monkeypatch.setenv("APIFY_API_KEY", "x")
    monkeypatch.setattr(apify.httpx, "post",
                        lambda url, **kw: httpx.Response(403, request=httpx.Request("POST", url), text="no"))
    with pytest.raises(apify.ApifyError, match="HTTP 403"):
        apify.find_founders("example.com")


def test_update_row_single_batch_user_entered(monkeypatch):
    calls = []

    class FakeWs:
        def row_values(self, i): return ["Company website", "Priority", "Comments"]
        def batch_update(self, data, **kw): calls.append((data, kw))

    class FakeClient:
        def open_by_key(self, k): return self
        def worksheet(self, n): return FakeWs()

    monkeypatch.setattr(sheets, "_get_client", lambda: FakeClient())
    sheets.update_row("id", "Sheet1", "Company website", "x", {"Priority": 1, "Comments": "c", "Missing": "?"}, row_index=7)
    assert len(calls) == 1, "all cells must go in ONE request"
    data, kw = calls[0]
    assert data == [{"range": "B7", "values": [["1"]]}, {"range": "C7", "values": [["c"]]}]
    assert kw["value_input_option"] == sheets.gspread.utils.ValueInputOption.user_entered


# ── Prompt edits (refiner safety) ────────────────────────────────────────────

def test_current_prompts_have_required_markers():
    """Guards manual prompt edits too: code slices/parses on these markers."""
    for key in REQUIRED_MARKERS:
        assert missing_markers(key, load_prompt(f"{key}.md")) == [], key


def test_apply_edits_rejects_ambiguous_missing_unknown():
    prompts = {"screener_system": "A rule.\nB rule. B rule."}
    _, applied, rejected = apply_edits(prompts, [
        {"file": "screener_system", "old": "A rule.", "new": "A rule!"},
        {"file": "screener_system", "old": "B rule.", "new": "x"},
        {"file": "screener_system", "old": "nope", "new": "x"},
        {"file": "other", "old": "A", "new": "x"},
    ])
    assert len(applied) == 1
    assert [r["rejected_because"] for r in rejected] == [
        "old text matches 2 places (ambiguous)", "old text not found", "unknown prompt 'other'"]


def test_lost_markers_catches_partial_deletion():
    before = "## MARKET\n## PRODUCT & COMPETITION\nexample:\n## MARKET\n## PRODUCT & COMPETITION\nMarket data cannot be reliably determined"
    after = before.replace("## PRODUCT & COMPETITION\nexample", "example", 1)
    assert lost_markers("market_research_system", before, after) == ["## PRODUCT & COMPETITION"]


def test_refiner_case_statuses(monkeypatch):
    import agents.prompt_refiner as pr
    prompts = {k: load_prompt(f"{k}.md") for k in REQUIRED_MARKERS}
    responses = iter([
        {"edits": [{"file": "screener_system", "old": "## SCORING", "new": "## SCORING\n(new rule)"}]},
        {"edits": []},
        {"edits": [{"file": "market_research_system",
                    "old": "## PRODUCT & COMPETITION\nProduct: <one sentence>", "new": "Product: <one sentence>"}]},
        RuntimeError("bad JSON"),
    ])

    def fake(**kw):
        r = next(responses)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(pr, "run_agent_json", fake)
    out = pr.refine_prompts([{"company": c, "analyst_note": "n", "_row_index": i} for i, c in enumerate("abcd")], prompts)
    assert [r["status"] for r in out["cases"]] == ["applied", "no_change", "rejected", "error"]
    assert out["cases"][0]["applied"][0]["reason"].startswith("Analyst note:")  # fallback reason
    assert out["prompts"]["market_research_system"] == prompts["market_research_system"]

    import workflows.refine_prompts as rp
    entry = rp._changelog_entry(out["cases"], [])
    assert "sheet row 2" in entry and "— c" not in entry, "changelog must use row numbers, not company names"
    assert "bad JSON" not in entry, "raw error text must stay out of the public changelog"


# ── Agents (pure logic) ──────────────────────────────────────────────────────

@pytest.mark.parametrize("conviction, data, decision, expected", [
    ("High", "Insufficient", 1, "Low"),
    ("High", "Partial", 2, "Medium"),
    ("Medium", "Partial", 2, "Medium"),
    ("Low", "Sufficient", 3, "Low"),
    ("High", "Insufficient", 0, "High"),  # disqualifier exemption
    ("High", "", 1, "High"),              # unknown sufficiency → untouched
])
def test_cap_conviction(conviction, data, decision, expected):
    assert _cap_conviction(conviction, data, decision) == expected


def test_has_market_data():
    assert not has_market_data("")
    assert not has_market_data("Market data cannot be reliably determined from available information.")
    assert has_market_data("## MARKET\nMarket: X")


# ── Workflow ─────────────────────────────────────────────────────────────────

def test_data_availability_lists_lookup_errors():
    text = screen._data_availability("LinkedIn profiles", 2, [{"experiences": [1]}, {"experiences": []}],
                                     True, "found", False, ["contact DB lookup failed: HTTP 403"])
    assert "Founders with missing or empty profiles: 1" in text
    assert "Lookup errors" in text and "HTTP 403" in text


def test_screen_all_deals_duplicates_and_errors(monkeypatch):
    rows = [{"_row_index": 2, "Company website": "https://www.tower.dev/"},  # dup of existing row 155
            {"_row_index": 3, "Company website": "https://new.ai"},          # succeeds
            {"_row_index": 4, "Company website": "new.ai/about"},            # dup within the same run
            {"_row_index": 5, "Company website": "https://boom.io"}]         # raises
    writes = []
    monkeypatch.setattr(sheets, "get_pending_rows", lambda *a, **k: rows)
    monkeypatch.setattr(sheets, "get_screened_websites", lambda *a, **k: {"tower.dev": (155, "1")})
    monkeypatch.setattr(sheets, "update_row", lambda **kw: writes.append((kw["row_index"], kw["updates"])))

    def fake_process(sid, row):
        if "boom" in row["Company website"]:
            raise RuntimeError("Apify timeout")
        return 2

    monkeypatch.setattr(screen, "process_one_deal", fake_process)
    screen.screen_all_deals("id")
    assert [(r, u["Make analysis"]) for r, u in writes] == [(2, "Duplicate"), (4, "Duplicate"), (5, "Error")]
    assert "row 155" in writes[0][1]["Comments"] and "row 3 (Priority 2)" in writes[1][1]["Comments"]
    assert "Apify timeout" in writes[2][1]["Comments"]


# ── Server ───────────────────────────────────────────────────────────────────

def test_server_auth_and_single_job(monkeypatch):
    import server
    gate = threading.Event()
    monkeypatch.setattr(server, "screen_all_deals", lambda sid: gate.wait(5))
    monkeypatch.setattr(server, "run_refinement", lambda sid: None)
    monkeypatch.setattr(server, "GOOGLE_SHEET_ID", "x")
    client = server.app.test_client()

    monkeypatch.setattr(server, "WEBHOOK_SECRET", "")
    assert client.post("/run").status_code == 500  # fail closed

    monkeypatch.setattr(server, "WEBHOOK_SECRET", "s3cret")
    assert client.post("/run", headers={"X-Webhook-Secret": "wrong"}).status_code == 401
    ok = {"X-Webhook-Secret": "s3cret"}
    assert client.post("/run", headers=ok).status_code == 202
    assert client.post("/run", headers=ok).status_code == 409     # double click
    assert client.post("/refine", headers=ok).status_code == 409  # refine blocked during screening
    gate.set()
    for _ in range(50):  # wait for the job thread to release the lock
        if not server._job_lock.locked():
            break
        time.sleep(0.02)
    assert client.post("/refine", headers=ok).status_code == 202


# ── Non-URL text in the "Company website" column ─────────────────────────────

@pytest.mark.parametrize("value, is_site", [
    ("https://www.pedlar.de/", True), ("tower.dev", True), ("http://app.foo.io:8080/x?y=1", True),
    ("Stealth mode", False), ("Bodiam", False), ("", False), ("Acme Inc. (see deck)", False),
])
def test_looks_like_website(value, is_site):
    assert sheets.looks_like_website(value) is is_site


def test_stealth_note_rows_are_never_deduplicated(monkeypatch):
    rows = [{"_row_index": i, "Company website": "Stealth mode",
             "Founder Linkedins": f"https://www.linkedin.com/in/person{i}/"} for i in range(3, 12)]
    processed, writes = [], []
    monkeypatch.setattr(sheets, "get_pending_rows", lambda *a, **k: rows)
    monkeypatch.setattr(sheets, "get_screened_websites", lambda *a, **k: {})
    monkeypatch.setattr(sheets, "update_row", lambda **kw: writes.append(kw["updates"]))
    monkeypatch.setattr(screen, "process_one_deal", lambda sid, row: processed.append(row["_row_index"]) or 2)
    screen.screen_all_deals("id")
    assert processed == list(range(3, 12)), "every stealth row must be screened"
    assert not any(u.get("Make analysis") == "Duplicate" for u in writes)


def test_stealth_note_skips_market_research_and_is_reported(monkeypatch):
    calls = {}
    monkeypatch.setattr(screen, "research_market", lambda t: calls.setdefault("market", t) or "x")
    monkeypatch.setattr(screen, "research_team", lambda t, **kw: calls.setdefault("team", t) or "## TEAM RESEARCH\nx")
    monkeypatch.setattr(apify, "enrich_linkedin", lambda urls: [{"full_name": "J V", "experiences": [{"title": "CTO", "company": "X"}]}])
    monkeypatch.setattr(screen, "score_deal", lambda **kw: calls.setdefault("facts", kw["data_availability"]) and {"decision": 2, "comment": "c"})
    monkeypatch.setattr(screen, "describe_company", lambda *a: "desc")
    monkeypatch.setattr(sheets, "update_row", lambda **kw: None)
    screen.process_one_deal("id", {"_row_index": 3, "Company website": "Stealth mode",
                                   "Founder Linkedins": "https://www.linkedin.com/in/someone/"})
    assert "market" not in calls, "no market research on the words 'Stealth mode'"
    assert "stealth company" in calls["facts"] and "'Stealth mode'" in calls["facts"]


# ── Team web search runs for every deal ──────────────────────────────────────

_PROFILE = {"full_name": "J V", "experiences": [{"title": "CTO", "company": "X"}]}


def _run_linkedin_deal(monkeypatch, research_team):
    """Run one deal that has a LinkedIn profile; return (screener kwargs, sheet updates, market target)."""
    seen = {}
    monkeypatch.setattr(screen, "research_team", research_team)
    monkeypatch.setattr(screen, "research_market", lambda t: seen.setdefault("market", t) or "## MARKET\nMarket: X. $1B (2025).")
    monkeypatch.setattr(apify, "enrich_linkedin", lambda urls: [_PROFILE])
    monkeypatch.setattr(screen, "score_deal", lambda **kw: seen.setdefault("score", kw) and {"decision": 2, "comment": "c"})
    monkeypatch.setattr(screen, "describe_company", lambda *a: "desc")
    monkeypatch.setattr(sheets, "update_row", lambda **kw: seen.setdefault("updates", kw["updates"]))
    screen.process_one_deal("id", {"_row_index": 3, "Company website": "https://acme.io",
                                   "Founder Linkedins": "https://www.linkedin.com/in/someone/"})
    return seen


def test_web_search_runs_with_linkedin_and_builds_on_profiles(monkeypatch):
    calls = {}
    def fake(target, linkedin_profiles=""):
        calls["target"], calls["profiles"] = target, linkedin_profiles
        return "## TEAM RESEARCH\n**Public Footprint**\n- Talk: X"
    seen = _run_linkedin_deal(monkeypatch, fake)
    assert "FOUNDER: J V" in calls["profiles"], "LinkedIn profiles must be passed to the web search agent"
    team = seen["score"]["team_data"]
    assert team.startswith("FOUNDER: J V") and "Public Footprint" in team
    assert "LinkedIn profiles + web search" in seen["score"]["data_availability"]
    assert "Founders with missing or empty profiles: 0" in seen["score"]["data_availability"]
    assert seen["updates"]["Team data"] == team


def test_web_search_failure_keeps_linkedin_deal(monkeypatch):
    def boom(target, linkedin_profiles=""):
        raise RuntimeError("api down")
    seen = _run_linkedin_deal(monkeypatch, boom)
    assert seen["score"]["team_data"].startswith("FOUNDER: J V")
    assert "founder web search failed: RuntimeError" in seen["score"]["data_availability"]


def test_stealth_word_in_web_footprint_does_not_skip_market(monkeypatch):
    seen = _run_linkedin_deal(monkeypatch, lambda t, linkedin_profiles="": "## TEAM RESEARCH\nHe once advised a stealth startup.")
    assert seen.get("market") == "https://acme.io"


# ── Founder LinkedIn URL parsing ─────────────────────────────────────────────

_A = "https://www.linkedin.com/in/mattias-akke/"
_B = "https://www.linkedin.com/in/linusvonekensteen/"

@pytest.mark.parametrize("cell", [
    f"{_A}\n{_B}",                 # two lines in one cell
    f'"{_A}\n{_B}"',               # copied multi-line cell: Sheets wraps it in quotes
    f"“{_A}\n{_B}”",               # smart quotes
    f"{_A}, {_B}",                 # comma
    f"{_A};{_B}",                  # semicolon
    f"({_A}) [{_B}]",              # brackets
    f"​{_A} ​{_B}",      # zero-width spaces from copy-paste
])
def test_parse_linkedin_urls_formats(cell):
    assert screen._parse_linkedin_urls(cell) == [_A, _B]


# ── Web search: search cap and container reuse on pause_turn ─────────────────

def test_web_search_caps_searches_and_reuses_container(monkeypatch):
    import types
    import tools.claude_client as cc
    calls = []
    text = types.SimpleNamespace(type="text", text="## MARKET\nMarket: X.")
    replies = [
        types.SimpleNamespace(stop_reason="pause_turn", content=[], container=types.SimpleNamespace(id="cnt_1")),
        types.SimpleNamespace(stop_reason="end_turn", content=[text], container=None),
    ]
    monkeypatch.setattr(cc, "_get_client", lambda: None)
    monkeypatch.setattr(cc, "_call_with_retry", lambda client, **kw: calls.append(kw) or replies[len(calls) - 1])
    out = cc.run_agent_with_web_search(system="s", user="u", max_searches=3)
    assert out == "## MARKET\nMarket: X."
    assert calls[0]["tools"][0]["max_uses"] == 3
    assert "container" not in calls[0]
    assert calls[1]["container"] == "cnt_1", "a resumed turn must reuse the dynamic-filtering container"


def test_describer_loads_its_prompt_file_and_asks_for_low_effort(monkeypatch):
    import agents.describer as describer
    calls = {}
    monkeypatch.setattr(describer, "run_agent", lambda **kw: calls.update(kw) or "A sentence.")
    assert describer.describe_company("example.com", "context") == "A sentence."
    assert "one sentence" in calls["system"]  # real file from agent_docs/prompts/
    assert calls["effort"] == "low" and "example.com" in calls["user"]
