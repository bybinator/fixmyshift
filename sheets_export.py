"""
Google Sheets sync for the pay period dashboard.

One spreadsheet, two tabs:
  - "Current"        — overwritten on every sync, mirrors the dashboard view
                       with grouped sections, subtotals, and a grand total.
  - "Master History" — long-format append log, one row per employee per pay
                       period. Re-syncing the same period replaces just that
                       period's rows (idempotent).

Both tabs are styled to match the app's Korean BBQ theme: crimson + gold +
cream, with currency/hours formatting, frozen headers, and auto-sized columns.

Auth: service account JSON in GOOGLE_SERVICE_ACCOUNT_JSON env var.
Sheet: ID in GOOGLE_SHEET_ID. Must be shared with the service account email.
"""
import os
import re
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import gspread
from google.oauth2.service_account import Credentials


PACIFIC_TZ = ZoneInfo("America/Los_Angeles")


def _now_pacific_label() -> str:
    """Timestamp like '2026-04-26 14:32 PDT' (auto-switches to PST off-DST)."""
    now = datetime.now(PACIFIC_TZ)
    tz_abbr = now.strftime("%Z")  # "PST" or "PDT" depending on the date
    return now.strftime("%Y-%m-%d %H:%M ") + tz_abbr


def _is_pay_period(start_iso: str, end_iso: str) -> bool:
    """True only for canonical semi-monthly periods (1-15 or 16-end-of-month).
    Anything else (single day, custom range) is rejected from Master History.
    """
    from calendar import monthrange
    from datetime import date as _date
    try:
        s = _date.fromisoformat(start_iso)
        e = _date.fromisoformat(end_iso)
    except (ValueError, TypeError):
        return False
    if s.year != e.year or s.month != e.month:
        return False
    if s.day == 1 and e.day == 15:
        return True
    if s.day == 16 and e.day == monthrange(s.year, s.month)[1]:
        return True
    return False


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
]

CURRENT_TAB = "Current"
MASTER_TAB = "Master History"

# ---- Column layout for the Current tab ----
# Employee | Group | Role | Shifts | Raw Hrs | Rounded Hrs | Wage Rate | Est. Pay | Open?
CURRENT_HEADERS = ["Employee", "Group", "Role", "Shifts", "Raw Hours",
                   "Rounded Hours", "Wage Rate", "Estimated Pay", "Open Shift?"]
CURRENT_NUM_COLS = len(CURRENT_HEADERS)

# ---- Column layout for the Master History tab ----
MASTER_HEADERS = ["Pay Period", "Start", "End", "Employee", "Group", "Role",
                  "Shifts", "Raw Hours", "Rounded Hours", "Wage Rate",
                  "Estimated Pay", "Open Shift?", "Synced At"]

HOUSE_LABELS = {
    "FOH": "Front of House",
    "BOH": "Back of House",
    "Unclassified": "Unclassified",
}

# Compact house labels — used in the Master History tab.
SHORT_HOUSE_LABELS = {
    "FOH": "FOH",
    "BOH": "BOH",
    "Unclassified": "NEW",
}

# Aliases that should normalize to the canonical short form on every sync,
# so legacy rows from older sync versions (or rows somebody typed by hand)
# get rewritten to match the current format.
GROUP_ALIASES = {
    "Front of House": "FOH", "Front": "FOH", "FOH": "FOH", "foh": "FOH",
    "Back of House": "BOH", "Back": "BOH", "BOH": "BOH", "boh": "BOH",
    "Unclassified": "NEW", "New hire": "NEW", "NEW": "NEW", "new": "NEW",
}

# Custom month abbreviations — vowel-dropped where they help, kept where
# they're already short. "Fbr" and "Mrch" match Andrew's stated preference.
MONTH_SHORT = {
    1: "Jan",  2: "Fbr",  3: "Mrch",
    4: "Apr",  5: "May",  6: "Jne",
    7: "Jly",  8: "Aug",  9: "Spt",
    10: "Oct", 11: "Nov", 12: "Dec",
}

# Reverse lookup so we can recognize any spelling — full month name, our
# short form, or Python's standard 3-letter abbreviation — and map it back
# to a month number.
MONTH_NAME_TO_NUM: dict[str, int] = {}
for n in range(1, 13):
    full = datetime(2000, n, 1).strftime("%B")  # "January"
    abbr = datetime(2000, n, 1).strftime("%b")  # "Jan"
    MONTH_NAME_TO_NUM[full.lower()] = n
    MONTH_NAME_TO_NUM[abbr.lower()] = n
    MONTH_NAME_TO_NUM[MONTH_SHORT[n].lower()] = n


def _short_period_label(label: str, start_iso: str) -> str:
    """Turn 'April 2026 (1-15)' into 'Apr (1-15) 26' using the custom MONTH_SHORT map."""
    try:
        dt = datetime.fromisoformat(start_iso)
        month_short = MONTH_SHORT[dt.month]
        yy = dt.strftime("%y")
        if "(" in label and ")" in label:
            day_range = label[label.index("(") + 1 : label.index(")")]
            return f"{month_short} ({day_range}) {yy}"
    except Exception:
        pass
    return label


# Patterns we recognize as a period label, in priority order. Each capture
# group order is (month_name, day_range, year) — year may be 2 or 4 digits.
_LABEL_PATTERNS = [
    # "April 2026 (1-15)"  — original long form
    re.compile(r"^([A-Za-z]+)\s+(\d{4})\s*\(([\d-]+)\)$"),
    # "Apr 1-15, 2026"  — earlier shortening attempt
    re.compile(r"^([A-Za-z]+)\s+([\d-]+),\s*(\d{4})$"),
    # "Apr (1-15) 26"   — current short form
    re.compile(r"^([A-Za-z]+)\s*\(([\d-]+)\)\s*(\d{2,4})$"),
]


def _normalize_period_label(value: str) -> str:
    """Rewrite any recognized period label to the canonical 'Apr (1-15) 26' form.
    Returns the original value unchanged if no pattern matches.
    """
    if not value:
        return value
    for i, pat in enumerate(_LABEL_PATTERNS):
        m = pat.match(value.strip())
        if not m:
            continue
        if i == 0:
            month_name, year, day_range = m.group(1), m.group(2), m.group(3)
        else:
            month_name, day_range, year = m.group(1), m.group(2), m.group(3)
        month_num = MONTH_NAME_TO_NUM.get(month_name.lower())
        if not month_num:
            return value
        yy = year[-2:]  # last 2 digits, works for both 2 and 4 digit years
        return f"{MONTH_SHORT[month_num]} ({day_range}) {yy}"
    return value


def _normalize_master_tab(ws: gspread.Worksheet) -> None:
    """Walk every data row in the master tab and rewrite col A (Pay Period)
    and col E (Group) to canonical short forms. Idempotent — rows that are
    already canonical pass through unchanged. Sends at most ONE write call.
    """
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return

    new_a: list[list[str]] = []
    new_e: list[list[str]] = []
    a_changed = False
    e_changed = False

    for row in all_values[1:]:  # skip header
        a = row[0] if len(row) > 0 else ""
        e = row[4] if len(row) > 4 else ""
        norm_a = _normalize_period_label(a)
        norm_e = GROUP_ALIASES.get(e, e)
        new_a.append([norm_a])
        new_e.append([norm_e])
        if norm_a != a:
            a_changed = True
        if norm_e != e:
            e_changed = True

    if not (a_changed or e_changed):
        return  # everything already canonical, no write needed

    last_row = len(all_values)
    updates: list[dict] = []
    if a_changed:
        updates.append({"range": f"A2:A{last_row}", "values": new_a})
    if e_changed:
        updates.append({"range": f"E2:E{last_row}", "values": new_e})
    ws.batch_update(updates, value_input_option="USER_ENTERED")

# ---- Korean BBQ palette (RGB 0..1) ----
RED_DARK   = {"red": 0.431, "green": 0.063, "blue": 0.063}  # #6E1010
RED        = {"red": 0.604, "green": 0.106, "blue": 0.106}  # #9A1B1B
RED_GLOW   = {"red": 0.737, "green": 0.165, "blue": 0.165}  # #BC2A2A
GOLD       = {"red": 0.831, "green": 0.631, "blue": 0.361}  # #D4A15C
GOLD_DARK  = {"red": 0.659, "green": 0.478, "blue": 0.235}  # #A87A3C
CREAM      = {"red": 0.980, "green": 0.957, "blue": 0.925}  # #FAF4EC
CREAM_ALT  = {"red": 1.000, "green": 0.973, "blue": 0.941}  # #FFF8F0
TOTAL_BG   = {"red": 0.949, "green": 0.910, "blue": 0.816}  # #F2E8D0
OPEN_BG    = {"red": 1.000, "green": 0.839, "blue": 0.839}  # #FFD6D6
WHITE      = {"red": 1.0, "green": 1.0, "blue": 1.0}
TEXT_DARK  = {"red": 0.122, "green": 0.082, "blue": 0.063}  # #1F1510


class SheetsConfigError(RuntimeError):
    """Raised when env vars are missing or malformed."""


# ----------------------------------------------------------------------
# Auth + sheet helpers
# ----------------------------------------------------------------------

def _client() -> gspread.Client:
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise SheetsConfigError(
            "GOOGLE_SERVICE_ACCOUNT_JSON not set. Paste the full service "
            "account JSON into this env var."
        )
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as e:
        raise SheetsConfigError(f"GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON: {e}")
    creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    return gspread.authorize(creds)


def _open_sheet(gc: gspread.Client) -> gspread.Spreadsheet:
    sheet_id = os.environ.get("GOOGLE_SHEET_ID", "").strip()
    if not sheet_id:
        raise SheetsConfigError("GOOGLE_SHEET_ID not set.")
    try:
        return gc.open_by_key(sheet_id)
    except gspread.exceptions.APIError as e:
        raise SheetsConfigError(
            f"Could not open sheet {sheet_id}. Make sure it's shared with the "
            f"service account email as Editor. Underlying error: {e}"
        )


def _ensure_tab(ss: gspread.Spreadsheet, title: str, rows: int = 200, cols: int = 20) -> gspread.Worksheet:
    try:
        return ss.worksheet(title)
    except gspread.WorksheetNotFound:
        return ss.add_worksheet(title=title, rows=rows, cols=cols)


def _col_letter(index: int) -> str:
    """1-indexed column number to A1 letter (1=A, 27=AA)."""
    s = ""
    while index > 0:
        index, r = divmod(index - 1, 26)
        s = chr(65 + r) + s
    return s


# ----------------------------------------------------------------------
# Current tab — build data + collect row classification metadata
# ----------------------------------------------------------------------

def _build_current(period_label: str, period_start: str, period_end: str, report: dict):
    """Return (rows, meta) where meta tags each row by kind for later styling.

    Row kinds: "title", "subtitle", "blank", "header", "group_header",
               "data", "data_open", "subtotal", "grand_total"
    """
    rows: list[list] = []
    meta: list[str] = []

    rows.append(["Pay Period Report"] + [""] * (CURRENT_NUM_COLS - 1))
    meta.append("title")

    rows.append([period_label, f"{period_start}  →  {period_end}"] + [""] * (CURRENT_NUM_COLS - 2))
    meta.append("subtitle")

    rows.append([""] * CURRENT_NUM_COLS)
    meta.append("blank")

    rows.append(list(CURRENT_HEADERS))
    meta.append("header")

    for group in report["groups"]:
        house_label = HOUSE_LABELS.get(group["house"], group["house"])
        sub = group["subtotal"]

        rows.append([f"{house_label}  —  {sub['employee_count']} employees"] + [""] * (CURRENT_NUM_COLS - 1))
        meta.append("group_header")

        for r in group["rows"]:
            rows.append([
                r["name"],
                house_label,
                r["role"],
                r["shift_count"],
                round(r["raw_hours"], 2),
                round(r["rounded_hours"], 2),
                round(r["wage_rate"], 2),
                round(r["estimated_pay"], 2),
                "OPEN" if r["has_open_shift"] else "",
            ])
            meta.append("data_open" if r["has_open_shift"] else "data")

        rows.append([
            f"{house_label} subtotal",
            "", "",
            sub["shift_count"],
            "",
            round(sub["rounded_hours"], 2),
            "",
            round(sub["estimated_pay"], 2),
            "",
        ])
        meta.append("subtotal")

        rows.append([""] * CURRENT_NUM_COLS)
        meta.append("blank")

    totals = report["totals"]
    rows.append([
        "GRAND TOTAL",
        "", "",
        totals["total_shifts"],
        "",
        round(totals["total_rounded_hours"], 2),
        "",
        round(totals["total_estimated_pay"], 2),
        f"{totals['open_shift_count']} open" if totals["open_shift_count"] else "",
    ])
    meta.append("grand_total")

    return rows, meta


def _format_current(ws: gspread.Worksheet, meta: list[str], total_rows: int) -> None:
    """Apply colors, fonts, alignment, number formats, borders, freezing, widths."""
    last_col = _col_letter(CURRENT_NUM_COLS)

    # Build a list of {range, format} dicts to send in one batch.
    formats: list[dict] = []

    # Title (row 1): big bold white on dark red
    formats.append({
        "range": f"A1:{last_col}1",
        "format": {
            "backgroundColor": RED_DARK,
            "textFormat": {"foregroundColor": WHITE, "bold": True, "fontSize": 16},
            "horizontalAlignment": "CENTER",
            "verticalAlignment": "MIDDLE",
            "padding": {"top": 6, "bottom": 6},
        },
    })

    # Subtitle (row 2): italic on gold
    formats.append({
        "range": f"A2:{last_col}2",
        "format": {
            "backgroundColor": GOLD,
            "textFormat": {"foregroundColor": WHITE, "italic": True, "bold": True, "fontSize": 11},
            "horizontalAlignment": "CENTER",
            "verticalAlignment": "MIDDLE",
        },
    })

    # Header row (row 4): bold white on red
    formats.append({
        "range": f"A4:{last_col}4",
        "format": {
            "backgroundColor": RED,
            "textFormat": {"foregroundColor": WHITE, "bold": True, "fontSize": 11},
            "horizontalAlignment": "CENTER",
            "verticalAlignment": "MIDDLE",
        },
    })

    # Walk meta and apply per-row formatting
    for i, kind in enumerate(meta, start=1):
        if kind == "group_header":
            formats.append({
                "range": f"A{i}:{last_col}{i}",
                "format": {
                    "backgroundColor": RED_GLOW,
                    "textFormat": {"foregroundColor": WHITE, "bold": True, "fontSize": 11},
                    "horizontalAlignment": "LEFT",
                    "verticalAlignment": "MIDDLE",
                },
            })
        elif kind == "subtotal":
            formats.append({
                "range": f"A{i}:{last_col}{i}",
                "format": {
                    "backgroundColor": GOLD,
                    "textFormat": {"foregroundColor": WHITE, "bold": True, "fontSize": 11},
                    "verticalAlignment": "MIDDLE",
                },
            })
        elif kind == "grand_total":
            formats.append({
                "range": f"A{i}:{last_col}{i}",
                "format": {
                    "backgroundColor": TOTAL_BG,
                    "textFormat": {"foregroundColor": TEXT_DARK, "bold": True, "fontSize": 13},
                    "verticalAlignment": "MIDDLE",
                },
            })
        elif kind == "data_open":
            formats.append({
                "range": f"A{i}:{last_col}{i}",
                "format": {
                    "backgroundColor": OPEN_BG,
                    "textFormat": {"foregroundColor": TEXT_DARK, "fontSize": 10},
                },
            })
        elif kind == "data":
            # Zebra stripe — alternate cream / white based on row index
            bg = CREAM_ALT if (i % 2 == 0) else WHITE
            formats.append({
                "range": f"A{i}:{last_col}{i}",
                "format": {
                    "backgroundColor": bg,
                    "textFormat": {"foregroundColor": TEXT_DARK, "fontSize": 10},
                },
            })

    # Number formats applied to entire columns (will be overridden by row bg only — bg + number format combine fine)
    # Hours cols (E, F): 0.00
    formats.append({
        "range": f"E5:F{total_rows}",
        "format": {"numberFormat": {"type": "NUMBER", "pattern": "0.00"},
                   "horizontalAlignment": "RIGHT"},
    })
    # Currency cols (G, H): $#,##0.00
    formats.append({
        "range": f"G5:H{total_rows}",
        "format": {"numberFormat": {"type": "CURRENCY", "pattern": '"$"#,##0.00'},
                   "horizontalAlignment": "RIGHT"},
    })
    # Shifts col (D): integer, right-aligned
    formats.append({
        "range": f"D5:D{total_rows}",
        "format": {"numberFormat": {"type": "NUMBER", "pattern": "0"},
                   "horizontalAlignment": "CENTER"},
    })
    # Open Shift? col (I): centered
    formats.append({
        "range": f"I5:I{total_rows}",
        "format": {"horizontalAlignment": "CENTER",
                   "textFormat": {"bold": True, "foregroundColor": {"red": 0.76, "green": 0.25, "blue": 0.05}}},
    })

    ws.batch_format(formats)

    # Merge title + subtitle rows across all cols
    try:
        ws.merge_cells(f"A1:{last_col}1", merge_type="MERGE_ALL")
        ws.merge_cells(f"A2:{last_col}2", merge_type="MERGE_ALL")
    except gspread.exceptions.APIError:
        pass  # already merged from a prior sync

    # Freeze the header (rows 1-4)
    ws.freeze(rows=4)

    # Column widths (pixel sizes, tuned for the data)
    widths = [200, 130, 110, 70, 95, 110, 95, 115, 90]
    _set_column_widths(ws, widths)


def _set_column_widths(ws: gspread.Worksheet, widths: list[int]) -> None:
    """Set fixed pixel widths for the first len(widths) columns."""
    requests = []
    for i, w in enumerate(widths):
        requests.append({
            "updateDimensionProperties": {
                "range": {
                    "sheetId": ws.id,
                    "dimension": "COLUMNS",
                    "startIndex": i,
                    "endIndex": i + 1,
                },
                "properties": {"pixelSize": w},
                "fields": "pixelSize",
            }
        })
    if requests:
        ws.spreadsheet.batch_update({"requests": requests})


# ----------------------------------------------------------------------
# Master History tab
# ----------------------------------------------------------------------

def _build_master_rows(period_label: str, period_start: str, period_end: str, report: dict, synced_at: str) -> list[list]:
    """One row per employee. Every row carries the full period/date/group
    info — no suppression — so each row stands on its own.
    """
    short_label = _short_period_label(period_label, period_start)
    out: list[list] = []
    for group in report["groups"]:
        house_label = SHORT_HOUSE_LABELS.get(group["house"], group["house"])
        for r in group["rows"]:
            out.append([
                short_label,
                period_start,
                period_end,
                r["name"],
                house_label,
                r["role"],
                r["shift_count"],
                round(r["raw_hours"], 2),
                round(r["rounded_hours"], 2),
                round(r["wage_rate"], 2),
                round(r["estimated_pay"], 2),
                "Yes" if r["has_open_shift"] else "",
                synced_at,
            ])
    return out


def _replace_period_in_master(ws: gspread.Worksheet, labels_to_match: set[str], new_rows: list[list]) -> None:
    """Delete every existing row whose Pay Period (col A) matches any label
    in `labels_to_match` AND clean up any orphan rows (data row with empty
    Pay Period — left behind from older sync versions that suppressed
    repeated labels). All deletes go in a single batched API call to stay
    well under the 60 writes/min quota. Then append the new rows.
    """
    col_a = ws.col_values(1)
    col_d = ws.col_values(4)
    n = max(len(col_a), len(col_d))

    # Collect 0-indexed row positions to delete
    delete_indices: list[int] = []
    for i in range(1, n):  # skip header
        a = col_a[i] if i < len(col_a) else ""
        d = col_d[i] if i < len(col_d) else ""
        if a in labels_to_match or (d and not a):
            delete_indices.append(i)

    # Compress adjacent indices into contiguous ranges
    ranges: list[tuple[int, int]] = []  # (start, end) — both 0-indexed, end exclusive
    for idx in delete_indices:
        if ranges and ranges[-1][1] == idx:
            ranges[-1] = (ranges[-1][0], idx + 1)
        else:
            ranges.append((idx, idx + 1))

    # Build a single batch_update with bottom-up deleteDimension requests
    # (Google's API auto-shifts indices, but explicitly going bottom-up is safest.)
    if ranges:
        requests = [{
            "deleteDimension": {
                "range": {
                    "sheetId": ws.id,
                    "dimension": "ROWS",
                    "startIndex": start,
                    "endIndex": end,
                }
            }
        } for start, end in reversed(ranges)]
        ws.spreadsheet.batch_update({"requests": requests})

    if new_rows:
        ws.append_rows(new_rows, value_input_option="USER_ENTERED")


def _format_master(ws: gspread.Worksheet) -> None:
    """Style the master tab: header, currency/number formats, banding, frozen header, widths."""
    last_col = _col_letter(len(MASTER_HEADERS))

    # Wipe any lingering cell-level formatting on data rows (left over from
    # earlier sync versions that applied per-row backgrounds/borders). Banding
    # lives at the spreadsheet level so it survives this clear.
    try:
        ws.spreadsheet.batch_update({"requests": [{
            "updateCells": {
                "range": {"sheetId": ws.id, "startRowIndex": 1},
                "fields": "userEnteredFormat",
            }
        }]})
    except gspread.exceptions.APIError:
        pass

    formats = [
        # Header row — bold white on dark red
        {"range": f"A1:{last_col}1",
         "format": {
             "backgroundColor": RED_DARK,
             "textFormat": {"foregroundColor": WHITE, "bold": True, "fontSize": 11},
             "horizontalAlignment": "CENTER",
             "verticalAlignment": "MIDDLE",
         }},
        # Hours cols (H, I): 0.00
        {"range": "H2:I",
         "format": {"numberFormat": {"type": "NUMBER", "pattern": "0.00"},
                    "horizontalAlignment": "RIGHT"}},
        # Currency cols (J, K): $#,##0.00
        {"range": "J2:K",
         "format": {"numberFormat": {"type": "CURRENCY", "pattern": '"$"#,##0.00'},
                    "horizontalAlignment": "RIGHT"}},
        # Shifts col (G): integer
        {"range": "G2:G",
         "format": {"numberFormat": {"type": "NUMBER", "pattern": "0"},
                    "horizontalAlignment": "CENTER"}},
        # Date cols (B, C): yyyy-mm-dd
        {"range": "B2:C",
         "format": {"numberFormat": {"type": "DATE", "pattern": "yyyy-mm-dd"},
                    "horizontalAlignment": "CENTER"}},
        # Open Shift? col (L): centered bold
        {"range": "L2:L",
         "format": {"horizontalAlignment": "CENTER",
                    "textFormat": {"bold": True}}},
        # Synced At col (M): muted gray italic
        {"range": "M2:M",
         "format": {"textFormat": {"foregroundColor": {"red": 0.45, "green": 0.4, "blue": 0.36}, "italic": True, "fontSize": 9},
                    "horizontalAlignment": "CENTER"}},
    ]
    ws.batch_format(formats)

    # Banding (zebra stripes)
    try:
        ws.spreadsheet.batch_update({"requests": [{
            "addBanding": {
                "bandedRange": {
                    "range": {
                        "sheetId": ws.id,
                        "startRowIndex": 0,
                        "endRowIndex": ws.row_count,
                        "startColumnIndex": 0,
                        "endColumnIndex": len(MASTER_HEADERS),
                    },
                    "rowProperties": {
                        "headerColor": RED_DARK,
                        "firstBandColor": WHITE,
                        "secondBandColor": CREAM_ALT,
                    },
                }
            }
        }]})
    except gspread.exceptions.APIError:
        pass  # banding already exists from a previous sync

    ws.freeze(rows=1)

    widths = [110, 95, 95, 170, 65, 100, 65, 85, 105, 85, 110, 85, 130]
    _set_column_widths(ws, widths)


# ----------------------------------------------------------------------
# Top-level sync entrypoint
# ----------------------------------------------------------------------

def _collect_history_periods(ws: gspread.Worksheet, exclude_start: str, exclude_end: str) -> list[tuple[str, str]]:
    """Read the Master History tab and return every unique (start_iso, end_iso)
    pair, excluding the period currently being synced (so we don't double-work).
    """
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return []
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for row in all_values[1:]:
        if len(row) < 3:
            continue
        s, e = row[1], row[2]
        if not s or not e:
            continue
        if s == exclude_start and e == exclude_end:
            continue
        key = (s, e)
        if key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out


def _sort_master_chronologically(ws: gspread.Worksheet) -> None:
    """Sort all data rows by Start date (col B) ascending, then by Group (col E)
    so within a period FOH appears before BOH. ISO dates sort correctly as
    strings, so this works whether the cells hold date values or date strings.
    """
    last_row = len(ws.col_values(1))
    if last_row < 3:
        return  # nothing to sort
    try:
        ws.spreadsheet.batch_update({"requests": [{
            "sortRange": {
                "range": {
                    "sheetId": ws.id,
                    "startRowIndex": 1,  # skip header
                    "endRowIndex": last_row,
                    "startColumnIndex": 0,
                    "endColumnIndex": len(MASTER_HEADERS),
                },
                "sortSpecs": [
                    {"dimensionIndex": 1, "sortOrder": "ASCENDING"},   # Start date
                    {"dimensionIndex": 4, "sortOrder": "ASCENDING"},   # Group (FOH < BOH alphabetically)
                    {"dimensionIndex": 3, "sortOrder": "ASCENDING"},   # Employee name
                ],
            }
        }]})
    except gspread.exceptions.APIError:
        pass


def _refresh_history(master_ws: gspread.Worksheet, exclude_start: str, exclude_end: str) -> dict:
    """Re-fetch every historical period from Homebase and overwrite its rows
    so any fix (rounding logic, abbreviations, formatting) backfills onto
    older data. The period currently being synced is skipped (caller handles it).
    """
    # Lazy-import to avoid a circular import at module load
    from datetime import date as _date
    from homebase_client import HomebaseClient
    from report import build_report
    from pay_period import period_for, custom_period

    history = _collect_history_periods(master_ws, exclude_start, exclude_end)
    if not history:
        return {"refreshed": 0, "skipped": 0, "errors": []}

    client = HomebaseClient()
    refreshed = 0
    skipped = 0
    errors: list[str] = []

    for start_iso, end_iso in history:
        try:
            start = _date.fromisoformat(start_iso)
            end = _date.fromisoformat(end_iso)
            # Use the canonical semi-monthly period if dates line up, else custom
            if start.day in (1, 16):
                half = 1 if start.day == 1 else 2
                p = period_for(start.year, start.month, half)
                if p.end != end:
                    p = custom_period(start, end)
            else:
                p = custom_period(start, end)

            tcs = client.list_timecards(p.start, p.end)
            rep = build_report(tcs)
            synced_at = _now_pacific_label()
            new_rows = _build_master_rows(p.label, p.start_iso, p.end_iso, rep, synced_at)
            short_label = _short_period_label(p.label, p.start_iso)
            _replace_period_in_master(master_ws, {p.label, short_label}, new_rows)
            refreshed += 1
        except Exception as e:
            skipped += 1
            errors.append(f"{start_iso}..{end_iso}: {e}")
            continue

    return {"refreshed": refreshed, "skipped": skipped, "errors": errors}


def _purge_non_pay_period_rows(ws: gspread.Worksheet) -> int:
    """Delete every Master History row whose Start/End columns don't match a
    canonical semi-monthly pay period. Returns the number of rows removed.
    Single batched API call.
    """
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return 0
    delete_indices: list[int] = []
    for i, row in enumerate(all_values[1:], start=1):  # 0-index, skip header
        if len(row) < 3:
            continue
        s, e = row[1], row[2]
        if not s or not e:
            continue
        if not _is_pay_period(s, e):
            delete_indices.append(i)

    if not delete_indices:
        return 0

    # Compress into contiguous ranges
    ranges: list[tuple[int, int]] = []
    for idx in delete_indices:
        if ranges and ranges[-1][1] == idx:
            ranges[-1] = (ranges[-1][0], idx + 1)
        else:
            ranges.append((idx, idx + 1))

    requests = [{
        "deleteDimension": {
            "range": {
                "sheetId": ws.id,
                "dimension": "ROWS",
                "startIndex": start,
                "endIndex": end,
            }
        }
    } for start, end in reversed(ranges)]
    ws.spreadsheet.batch_update({"requests": requests})
    return len(delete_indices)


def sync_to_sheets(period_label: str, period_start: str, period_end: str, report: dict) -> dict:
    gc = _client()
    ss = _open_sheet(gc)

    # --- Current tab: clear, write, format ---
    current = _ensure_tab(ss, CURRENT_TAB, rows=200, cols=CURRENT_NUM_COLS)
    current.clear()
    # Drop any pre-existing merges so re-syncs don't conflict
    try:
        ss.batch_update({"requests": [{
            "unmergeCells": {
                "range": {"sheetId": current.id}
            }
        }]})
    except gspread.exceptions.APIError:
        pass

    rows, meta = _build_current(period_label, period_start, period_end, report)
    if rows:
        current.update(range_name="A1", values=rows, value_input_option="USER_ENTERED")
        _format_current(current, meta, total_rows=len(rows))

    # --- Master History tab: ensure header, replace this period's rows ---
    master = _ensure_tab(ss, MASTER_TAB, rows=2000, cols=len(MASTER_HEADERS))
    header = master.row_values(1)
    fresh_master = (header != MASTER_HEADERS)
    if fresh_master:
        master.update(range_name="A1", values=[MASTER_HEADERS], value_input_option="RAW")

    synced_at = _now_pacific_label()
    is_pay_period = _is_pay_period(period_start, period_end)

    # Always purge any rows in Master History that aren't canonical pay
    # periods (cleanup from legacy day/range syncs).
    purged = _purge_non_pay_period_rows(master)

    master_rows: list[list] = []
    history_result = {"refreshed": 0, "errors": []}

    if is_pay_period:
        master_rows = _build_master_rows(period_label, period_start, period_end, report, synced_at)
        short_label = _short_period_label(period_label, period_start)
        _replace_period_in_master(master, {period_label, short_label}, master_rows)
        # Backfill every other historical pay period so logic/format fixes
        # propagate uniformly.
        history_result = _refresh_history(master, exclude_start=period_start, exclude_end=period_end)

    # Sort, normalize, format — these run regardless because the cleanup +
    # backfill may have changed things even on a non-pay-period sync.
    _sort_master_chronologically(master)
    _normalize_master_tab(master)
    _format_master(master)

    base_url = f"https://docs.google.com/spreadsheets/d/{ss.id}"
    return {
        "sheet_url": f"{base_url}/edit",
        "current_url": f"{base_url}/edit#gid={current.id}",
        "master_url": f"{base_url}/edit#gid={master.id}",
        "rows_synced": len(master_rows),
        "history_refreshed": history_result["refreshed"],
        "history_errors": history_result["errors"],
        "is_pay_period": is_pay_period,
        "non_period_rows_purged": purged,
        "synced_at": synced_at,
    }


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    from homebase_client import HomebaseClient
    from pay_period import current_period
    from report import build_report

    p = current_period()
    client = HomebaseClient()
    tcs = client.list_timecards(p.start, p.end)
    rep = build_report(tcs)
    result = sync_to_sheets(p.label, p.start_iso, p.end_iso, rep)
    print(f"Synced {result['rows_synced']} employee rows for {p.label}")
    if result.get("history_refreshed"):
        print(f"Backfilled {result['history_refreshed']} prior period(s) with current logic/format")
    if result.get("history_errors"):
        print("Backfill errors:")
        for e in result["history_errors"]:
            print(f"  - {e}")
    print(f"Current view: {result['current_url']}")
    print(f"Master history: {result['master_url']}")
