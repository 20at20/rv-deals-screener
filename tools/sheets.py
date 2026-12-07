"""
Tool: Google Sheets client
Layer: T (Tool) — stateless, input in / output out
"""

import os
import json
import re
import gspread
from google.oauth2.service_account import Credentials

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

_client: gspread.Client | None = None


def _get_client() -> gspread.Client:
    global _client
    if _client is not None:
        return _client

    credentials_path = os.environ.get("GOOGLE_CREDENTIALS_PATH")
    credentials_json = os.environ.get("GOOGLE_CREDENTIALS_JSON")

    if credentials_path:
        creds = Credentials.from_service_account_file(credentials_path, scopes=SCOPES)
    elif credentials_json:
        info = json.loads(credentials_json)
        creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    else:
        raise EnvironmentError(
            "Set GOOGLE_CREDENTIALS_PATH or GOOGLE_CREDENTIALS_JSON in .env"
        )

    _client = gspread.authorize(creds)
    return _client


def get_pending_rows(sheet_id: str, sheet_name: str = "Sheet1") -> list[dict]:
    """Return all rows where 'Make analysis' == 'Yes', with '_row_index' set to the sheet row number."""
    client = _get_client()
    ws = client.open_by_key(sheet_id).worksheet(sheet_name)

    headers = ws.row_values(1)
    if not headers:
        return []

    try:
        make_col_idx = headers.index("Make analysis") + 1  # gspread is 1-indexed
    except ValueError:
        print("[sheets] WARNING: 'Make analysis' column not found in headers")
        return []

    # col_values fetches the full column top-to-bottom, so blank rows mid-sheet
    # don't truncate the result the way get_all_values() can.
    col_values = ws.col_values(make_col_idx)
    print(f"[sheets] 'Make analysis' column has {len(col_values)} values (incl. header)")

    pending_row_indices = [
        i + 1  # col_values[1] is row 2, col_values[k] is row k+1
        for i, v in enumerate(col_values[1:], start=1)
        if v.strip() == "Yes"
    ]

    print(f"[sheets] Found {len(pending_row_indices)} pending rows in '{sheet_name}'")
    if not pending_row_indices:
        return []

    pending = []
    for row_idx in pending_row_indices:
        row_values = ws.row_values(row_idx)
        padded = row_values + [""] * max(0, len(headers) - len(row_values))
        row = dict(zip(headers, padded))
        row["_row_index"] = row_idx
        pending.append(row)

    return pending


def normalize_domain(website: str) -> str:
    """
    Reduce a website to its bare domain so duplicates match regardless of formatting.
    'https://www.Pedlar.de/en/' → 'pedlar.de'. Returns '' for empty input.
    """
    domain = website.strip().lower()
    domain = re.sub(r"^[a-z]+://", "", domain)  # scheme
    domain = domain.split("/")[0].split("?")[0].split("#")[0]  # path, query, fragment
    domain = domain.split(":")[0]  # port
    return domain.removeprefix("www.")


_WEBSITE_RE = re.compile(r"^(https?://)?(www\.)?([a-z0-9-]+\.)+[a-z]{2,}(:\d+)?(/\S*)?$", re.IGNORECASE)


def looks_like_website(value: str) -> bool:
    """
    True if value is a URL or bare domain ('https://x.ai/', 'tower.dev').
    False for notes analysts type into the website column ('Stealth mode', a company name, multi-line text).
    """
    return bool(_WEBSITE_RE.match(value.strip()))


def dedupe_key(website: str) -> str:
    """Domain used for duplicate detection, or '' if the cell is not a real website (never dedupe on notes)."""
    return normalize_domain(website) if looks_like_website(website) else ""


def get_screened_websites(sheet_id: str, sheet_name: str = "Sheet1") -> dict[str, tuple[int, str]]:
    """
    Return {normalized_domain: (row_index, priority)} for every row that already has a Priority.
    Only the first (earliest) screened row per domain is kept.
    Rows marked 'Done' but without a Priority are NOT included — those runs failed and may be retried.
    """
    ws = _get_client().open_by_key(sheet_id).worksheet(sheet_name)
    headers = ws.row_values(1)
    for col in ("Company website", "Priority"):
        if col not in headers:
            raise ValueError(f"[sheets] Column '{col}' not found in sheet headers")

    # col_values per column (not get_all_values) — robust to blank rows mid-sheet
    websites = ws.col_values(headers.index("Company website") + 1)
    priorities = ws.col_values(headers.index("Priority") + 1)

    screened: dict[str, tuple[int, str]] = {}
    for i in range(1, len(websites)):  # index 0 is the header
        domain = dedupe_key(websites[i])
        priority = priorities[i].strip() if i < len(priorities) else ""
        if domain and priority and domain not in screened:
            screened[domain] = (i + 1, priority)  # i=1 is sheet row 2
    return screened


def get_feedback_rows(
    sheet_id: str,
    sheet_name: str = "Sheet1",
    implemented_values: tuple[str, ...] = ("", "no"),
) -> list[dict]:
    """
    Return rows with analyst feedback to process, each with '_row_index'.

    Feedback = 'Analyst Decision' or 'Analyst Note' is filled.
    implemented_values = which 'Analyst Implemented' values to include (lowercase; "" = blank).
    'Yes' means already implemented and should never be listed here.
    """
    ws = _get_client().open_by_key(sheet_id).worksheet(sheet_name)
    values = ws.get_all_values()
    if not values:
        return []
    headers = values[0]
    feedback = []
    for row_idx, raw in enumerate(values[1:], start=2):
        row = dict(zip(headers, raw + [""] * max(0, len(headers) - len(raw))))
        has_feedback = row.get("Analyst Decision", "").strip() or row.get("Analyst Note", "").strip()
        status = row.get("Analyst Implemented", "").strip().lower()
        if has_feedback and status in implemented_values:
            row["_row_index"] = row_idx
            feedback.append(row)
    print(f"[sheets] Found {len(feedback)} feedback rows with 'Analyst Implemented' in {implemented_values} in '{sheet_name}'")
    return feedback


def update_row(
    sheet_id: str,
    sheet_name: str,
    match_col: str,
    match_val: str,
    updates: dict,
    row_index: int | None = None,
) -> None:
    """
    Update columns in the row identified by row_index (preferred) or by match_col == match_val.
    Fails loudly if the row is not found.
    """
    client = _get_client()
    worksheet = client.open_by_key(sheet_id).worksheet(sheet_name)

    headers = worksheet.row_values(1)

    if row_index is None:
        if match_col not in headers:
            raise ValueError(f"[sheets] Column '{match_col}' not found in sheet headers")
        match_col_idx = headers.index(match_col)
        all_values = worksheet.get_all_values()
        for i, row in enumerate(all_values[1:], start=2):
            if len(row) > match_col_idx and row[match_col_idx].strip() == match_val:
                row_index = i
                break

    if row_index is None:
        raise LookupError(
            f"[sheets] Row with {match_col}='{match_val}' not found — cannot update"
        )

    # One batch request for all cells: faster, and the row is never left half-written
    # if the process stops midway (e.g. Railway redeploy).
    data = []
    for col_name, value in updates.items():
        if col_name not in headers:
            print(f"[sheets] WARNING: column '{col_name}' not in sheet, skipping")
            continue
        col_idx = headers.index(col_name) + 1  # gspread is 1-indexed
        data.append({
            "range": gspread.utils.rowcol_to_a1(row_index, col_idx),
            "values": [[str(value) if value is not None else ""]],
        })
    if data:
        # USER_ENTERED matches the previous update_cell behaviour: "1" is stored as a number, not text
        worksheet.batch_update(data, value_input_option=gspread.utils.ValueInputOption.user_entered)

    print(f"[sheets] Updated row {row_index} ({match_col}='{match_val}')")
