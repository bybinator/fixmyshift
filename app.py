"""
Flask backend for the Homebase pay period app.

Endpoints:
  GET  /                       - serve the UI
  GET  /login, POST /login     - cookie-based login (60-day session)
  GET  /logout                 - clear session
  GET  /api/report             - JSON pay period report
  GET  /api/report.xlsx        - Excel download
  GET  /api/open-shifts        - employees who didn't clock out
  GET  /api/available-periods  - list of periods for the dropdown
  GET  /api/sales              - Clover net-sales summary (read-only)
  POST /api/sync-sheets        - push current report to Google Sheets
"""
import os
from pathlib import Path
from datetime import date, timedelta
from flask import Flask, jsonify, request, send_file, send_from_directory, abort, Response, session, redirect, render_template_string
from flask_cors import CORS
from dotenv import load_dotenv
from io import BytesIO
from functools import wraps

load_dotenv()

from homebase_client import HomebaseClient, HomebaseError
from pay_period import period_for, current_period, all_periods_between, custom_period
from report import build_report, list_open_shifts_detail
from excel_export import build_workbook
from pdf_export import build_pdf
from sheets_export import sync_to_sheets, SheetsConfigError
from clover_client import CloverClient, CloverError, CloverConfigError
from daily_insights import build_daily_breakdown, attach_per_day_sales, aggregate_window


BASE_DIR = Path(__file__).resolve().parent
app = Flask(__name__,
            static_folder=str(BASE_DIR / "frontend"),
            static_url_path="")
CORS(app)

# ---- Session config (60-day "stay logged in" cookie) -----------------
# SECRET_KEY must be set in env (Vercel + .env). It signs the session cookie.
app.secret_key = os.environ.get("SECRET_KEY", "")
app.permanent_session_lifetime = timedelta(days=60)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("VERCEL")),  # HTTPS-only in prod
)

APP_PASSWORD = os.environ.get("APP_PASSWORD", "")


def requires_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not APP_PASSWORD:
            return f(*args, **kwargs)  # auth disabled for local dev w/o password
        if session.get("logged_in"):
            return f(*args, **kwargs)
        if request.path.startswith("/api/"):
            return jsonify({"error": "auth required"}), 401
        return redirect("/login")
    return decorated


LOGIN_HTML = """<!DOCTYPE html>
<html lang="en"><head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <meta name="theme-color" content="#9A1B1B"/>
  <title>Sign in — Chris' Korean BBQ</title>
  <style>
    *{box-sizing:border-box}
    html,body{margin:0;padding:0;min-height:100vh;
      background:linear-gradient(135deg,#6E1010 0%,#9A1B1B 55%,#BC2A2A 100%);
      font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
      display:flex;align-items:center;justify-content:center;padding:1rem}
    .card{background:#FFF8F0;border-radius:14px;padding:2rem 1.75rem;width:100%;max-width:360px;
      box-shadow:0 10px 40px rgba(0,0,0,0.3);border-top:4px solid #D4A15C}
    h1{margin:0 0 0.3rem 0;font-size:1.3rem;color:#1F1510;display:flex;gap:0.4rem;align-items:center}
    .sub{color:#7B6D63;font-size:0.88rem;margin-bottom:1.5rem}
    label{display:block;font-size:0.85rem;font-weight:600;color:#1F1510;margin-bottom:0.4rem}
    input[type=password]{width:100%;padding:0.75rem;border:1px solid #E8DFD2;border-radius:8px;
      font-size:1rem;background:white}
    input[type=password]:focus{outline:none;border-color:#9A1B1B;box-shadow:0 0 0 3px rgba(154,27,27,0.15)}
    button{width:100%;margin-top:1rem;padding:0.85rem;background:#9A1B1B;color:white;border:none;
      border-radius:8px;font-size:1rem;font-weight:600;cursor:pointer}
    button:hover{background:#BC2A2A}
    .stay{font-size:0.78rem;color:#7B6D63;margin-top:0.85rem;text-align:center}
    .err{background:#FFF1E4;color:#C2410C;padding:0.6rem 0.85rem;border-radius:6px;font-size:0.88rem;
      margin-bottom:1rem;border:1px solid #F5C9A8}
  </style>
</head><body>
  <form class="card" method="POST" action="/login">
    <h1><span>🔥</span> Chris' Korean BBQ</h1>
    <div class="sub">Pay period dashboard — sign in to continue</div>
    {% if error %}<div class="err">{{ error }}</div>{% endif %}
    <label for="pw">Password</label>
    <input id="pw" name="password" type="password" autofocus required autocomplete="current-password"/>
    <button type="submit">Sign in</button>
    <div class="stay">You'll stay signed in for 60 days on this device</div>
  </form>
</body></html>"""


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password") == APP_PASSWORD:
            session.permanent = True
            session["logged_in"] = True
            return redirect("/")
        return render_template_string(LOGIN_HTML, error="Wrong password")
    if session.get("logged_in"):
        return redirect("/")
    return render_template_string(LOGIN_HTML, error=None)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")


def get_period_from_request():
    """Accepts three shapes, in strict priority order:
      1. ?start=YYYY-MM-DD&end=YYYY-MM-DD  -- custom range / single day (WINS)
      2. ?year=YYYY&month=M&half=1|2       -- semi-monthly pay period
      3. (nothing)                          -- current pay period (LAST RESORT)

    If start AND end are both present they ALWAYS win — year/month/half
    are ignored, and we never fall back to current_period() while the
    caller has provided an explicit window. Bad start/end → 400 (not a
    silent fallback to "today" — that's exactly the bug we're avoiding).
    """
    start_s = request.args.get("start")
    end_s = request.args.get("end")

    if start_s and end_s:
        try:
            start = date.fromisoformat(start_s)
            end = date.fromisoformat(end_s)
        except ValueError:
            abort(400, "start/end must be YYYY-MM-DD")
        if end < start:
            abort(400, "end must be on or after start")
        return custom_period(start, end)

    try:
        year = int(request.args.get("year", "") or 0)
        month = int(request.args.get("month", "") or 0)
        half = int(request.args.get("half", "") or 0)
    except ValueError:
        abort(400, "year/month/half must be integers")
    if not (year and month and half):
        return current_period()
    return period_for(year, month, half)


@app.route("/")
@requires_auth
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/insights")
@requires_auth
def insights_page():
    """Serves the same SPA shell as `/`. Client-side router reads the URL
    on load and shows the Insights view instead of the dashboard."""
    return send_from_directory(app.static_folder, "index.html")


@app.route("/creator")
def creator_page():
    """Serves the same SPA shell as `/`. Client-side router shows the
    Creator profile view. Public — no auth required (it's a marketing page)."""
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/report")
@requires_auth
def api_report():
    p = get_period_from_request()
    client = HomebaseClient()
    tcs = client.list_timecards(p.start, p.end)
    rep = build_report(tcs)
    rep["period"] = {
        "label": p.label,
        "start": p.start_iso,
        "end": p.end_iso,
        "year": p.start.year,
        "month": p.start.month,
        "half": 1 if p.start.day == 1 else 2,
    }
    rep["open_shifts"] = list_open_shifts_detail(tcs)
    return jsonify(rep)


@app.route("/api/report.xlsx")
@requires_auth
def api_report_xlsx():
    p = get_period_from_request()
    client = HomebaseClient()
    tcs = client.list_timecards(p.start, p.end)
    rep = build_report(tcs)
    data = build_workbook(p.label, rep)
    filename = f"pay_period_{p.start_iso}_to_{p.end_iso}.xlsx"
    return send_file(BytesIO(data),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True,
                     download_name=filename)


@app.route("/api/report.pdf")
@requires_auth
def api_report_pdf():
    p = get_period_from_request()
    client = HomebaseClient()
    tcs = client.list_timecards(p.start, p.end)
    rep = build_report(tcs)
    data = build_pdf(p.label, rep)
    filename = f"pay_period_{p.start_iso}_to_{p.end_iso}.pdf"
    return send_file(BytesIO(data),
                     mimetype="application/pdf",
                     as_attachment=True,
                     download_name=filename)


@app.route("/api/open-shifts")
@requires_auth
def api_open_shifts():
    p = get_period_from_request()
    client = HomebaseClient()
    tcs = client.list_timecards(p.start, p.end)
    return jsonify({"period": p.label, "open_shifts": list_open_shifts_detail(tcs)})


@app.route("/api/available-periods")
@requires_auth
def api_available_periods():
    """Every semi-monthly period from Jan 2023 through next month."""
    today = date.today()
    # range back 3+ years and forward 1 month so defaults look sensible
    end_y, end_m = (today.year, today.month + 1) if today.month < 12 else (today.year + 1, 1)
    periods = all_periods_between(2023, 1, end_y, end_m)
    return jsonify([{
        "label": p.label,
        "year": p.start.year,
        "month": p.start.month,
        "half": 1 if p.start.day == 1 else 2,
        "start": p.start_iso,
        "end": p.end_iso,
    } for p in periods])


@app.route("/api/sales")
@requires_auth
def api_sales():
    """Read-only Clover sales summary for the same date window the dashboard
    is showing. Reuses get_period_from_request() so the URL accepts the same
    ?year/month/half or ?start/end shapes as /api/report.

    Returns 200 with summary on success, or a JSON error object with the
    appropriate status code on failure (never leaks Clover token / error body).
    Front-end falls back to manual revenue entry on any non-200 response.
    """
    p = get_period_from_request()
    try:
        client = CloverClient()
    except CloverConfigError as e:
        return jsonify({
            "error": "Clover not configured",
            "detail": str(e),
            "source": "clover",
        }), 503
    try:
        summary = client.net_sales(p.start, p.end)
    except CloverError as e:
        return jsonify({
            "error": "Clover request failed",
            "detail": str(e),
            "source": "clover",
        }), 502
    summary["period_label"] = p.label
    return jsonify(summary)


@app.route("/api/insights-data")
@requires_auth
def api_insights_data():
    """Per-day breakdown for the Insights page. Window matches the
    dashboard's current filter (Day / Pay Period / Range) — same query
    shapes as /api/report:
        ?start=YYYY-MM-DD&end=YYYY-MM-DD     custom range / single day
        ?year=Y&month=M&half=1|2              semi-monthly pay period
        (no args)                             current pay period
    Plus the previous window of equivalent size for trend comparison
    (for pay periods, the previous pay period; otherwise N days back).
    Per-day Clover sales are best-effort (cached); days where the lookup
    fails leave sales/labor_pct as null and the frontend skips insights
    that need them.
    """
    p = get_period_from_request()
    start_date = p.start
    end_date = p.end
    duration_days = (end_date - start_date).days + 1

    # Mode inference — used by the frontend to gate which insight types fire.
    has_period = bool(request.args.get("year") and request.args.get("month") and request.args.get("half"))
    if has_period:
        mode = "period"
    elif duration_days == 1:
        mode = "day"
    else:
        mode = "range"

    # Previous window: for pay-period mode, derive the prior pay period
    # exactly so trend comparisons are apples-to-apples. Otherwise step
    # back by `duration_days`.
    if mode == "period":
        try:
            year = int(request.args.get("year", "0"))
            month = int(request.args.get("month", "0"))
            half = int(request.args.get("half", "0"))
            if half == 2:
                prev = period_for(year, month, 1)
            else:
                pm = month - 1 if month > 1 else 12
                py = year if month > 1 else year - 1
                prev = period_for(py, pm, 2)
            prev_start = prev.start
            prev_end = prev.end
        except Exception:
            prev_end = start_date - timedelta(days=1)
            prev_start = prev_end - timedelta(days=duration_days - 1)
    else:
        prev_end = start_date - timedelta(days=1)
        prev_start = prev_end - timedelta(days=duration_days - 1)

    # Day mode needs deeper history so the frontend can find the previous
    # 2 same-weekdays (occurring 7 and 14 days before the selected day).
    # Pull 21 days back to be safe even when one of those days has no
    # timecards. Other modes use the standard previous window only.
    if mode == "day":
        fetch_start = start_date - timedelta(days=21)
    else:
        fetch_start = prev_start

    client = HomebaseClient()
    timecards = client.list_timecards(fetch_start, end_date)

    all_days = build_daily_breakdown(timecards, fetch_start, end_date)

    clover = None
    try:
        clover = CloverClient()
    except CloverConfigError:
        pass
    attach_per_day_sales(all_days, clover)

    start_iso = start_date.isoformat()
    prev_iso = prev_start.isoformat()
    cur_days = [d for d in all_days if d["date"] >= start_iso]
    prev_days = [d for d in all_days if prev_iso <= d["date"] < start_iso]
    # `history` carries everything strictly before the current window,
    # going back as far as `fetch_start` (21 days for Day mode). Used by
    # the frontend's same-weekday comparison.
    history_days = [d for d in all_days if d["date"] < start_iso]

    return jsonify({
        "mode": mode,
        "duration_days": duration_days,
        "current_window": {
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
            "label": p.label,
        },
        "previous_window": {
            "start": prev_start.isoformat(),
            "end": prev_end.isoformat(),
        },
        "daily": cur_days,
        "current_period": aggregate_window(cur_days),
        "previous_period": aggregate_window(prev_days),
        "history": history_days,
    })


@app.route("/api/sync-sheets", methods=["POST"])
@requires_auth
def api_sync_sheets():
    p = get_period_from_request()
    client = HomebaseClient()
    tcs = client.list_timecards(p.start, p.end)
    rep = build_report(tcs)
    try:
        result = sync_to_sheets(p.label, p.start_iso, p.end_iso, rep)
    except SheetsConfigError as e:
        return jsonify({"error": "Google Sheets not configured", "detail": str(e)}), 500
    return jsonify({"ok": True, "period": p.label, **result})


@app.errorhandler(HomebaseError)
def handle_homebase_error(e):
    return jsonify({"error": "Homebase API error", "detail": str(e)}), 502


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
