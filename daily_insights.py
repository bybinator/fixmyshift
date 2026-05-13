"""Per-day breakdown for the Insights page.

Powers `/api/insights-data`. Groups timecards by date so the frontend can
detect day-of-week patterns, trends, and outliers — none of which the
existing aggregate `/api/report` exposes.
"""
from collections import defaultdict
from datetime import date, timedelta

from rounding import round_hours_to_quarter
from classifier import Classifier

_classifier = Classifier()


def build_daily_breakdown(timecards: list[dict], start_date: date, end_date: date) -> list[dict]:
    """Group timecards by clock-in date. Returns one entry per day in the
    inclusive [start_date, end_date] range — missing days appear as zeros
    so the frontend always has a continuous timeline."""
    by_date: dict[str, dict] = defaultdict(lambda: {
        "rounded_hours": 0.0,
        "estimated_pay": 0.0,
        "foh_hours": 0.0,
        "boh_hours": 0.0,
        "open_shift_count": 0,
    })
    employees_per_date: dict[str, set] = defaultdict(set)

    start_iso = start_date.isoformat()
    end_iso = end_date.isoformat()

    for tc in timecards:
        first = tc.get("first_name") or ""
        last = tc.get("last_name") or ""
        cls = _classifier.classify(first, last)
        if not cls.active:
            continue

        clock_in = tc.get("clock_in")
        if not clock_in:
            continue
        # clock_in is an ISO datetime — date portion is what we group by.
        shift_date = clock_in[:10]
        if shift_date < start_iso or shift_date > end_iso:
            continue

        labor = tc.get("labor") or {}
        paid_hours = float(labor.get("paid_hours") or 0.0)
        # Round per-shift here (not per-employee-day) — close enough for
        # trend detection and avoids a re-aggregation step.
        rounded = round_hours_to_quarter(paid_hours * 3600)
        wage_rate = _classifier.wage_for(cls)
        pay = rounded * wage_rate
        is_open = bool(tc.get("clock_in") and not tc.get("clock_out"))

        d = by_date[shift_date]
        d["rounded_hours"] += rounded
        d["estimated_pay"] += pay
        if cls.house == "FOH":
            d["foh_hours"] += rounded
        elif cls.house == "BOH":
            d["boh_hours"] += rounded
        if is_open:
            d["open_shift_count"] += 1
        employees_per_date[shift_date].add(tc.get("user_id"))

    days: list[dict] = []
    cur = start_date
    while cur <= end_date:
        iso = cur.isoformat()
        d = by_date.get(iso) or {
            "rounded_hours": 0.0,
            "estimated_pay": 0.0,
            "foh_hours": 0.0,
            "boh_hours": 0.0,
            "open_shift_count": 0,
        }
        days.append({
            "date": iso,
            "weekday": cur.weekday(),  # 0=Mon … 6=Sun
            "rounded_hours": round(d["rounded_hours"], 2),
            "estimated_pay": round(d["estimated_pay"], 2),
            "foh_hours": round(d["foh_hours"], 2),
            "boh_hours": round(d["boh_hours"], 2),
            "open_shift_count": d["open_shift_count"],
            "employee_count": len(employees_per_date.get(iso, set())),
        })
        cur += timedelta(days=1)
    return days


def attach_per_day_sales(days: list[dict], clover_client) -> None:
    """Best-effort per-day Clover sales fetch. CloverClient has a 300s
    in-process cache, so repeat calls within a session are free.
    Days where the call fails are left with sales=None (frontend skips
    insights that depend on missing values)."""
    if clover_client is None:
        for d in days:
            d["sales"] = None
            d["labor_pct"] = None
        return
    for d in days:
        try:
            sd = date.fromisoformat(d["date"])
            summary = clover_client.net_sales(sd, sd)
            sales = float(summary.get("net_sales") or 0)
            d["sales"] = round(sales, 2) if sales > 0 else None
        except Exception:
            d["sales"] = None
        if d.get("sales") and d.get("estimated_pay") and d["sales"] > 0 and d["estimated_pay"] > 0:
            d["labor_pct"] = round(d["estimated_pay"] / d["sales"] * 100, 2)
        else:
            d["labor_pct"] = None


def aggregate_window(days: list[dict]) -> dict:
    """Sum a list of day dicts into one window-level summary."""
    total_h = sum(d["rounded_hours"] for d in days)
    total_p = sum(d["estimated_pay"] for d in days)
    total_s = sum(d["sales"] or 0 for d in days)
    total_foh = sum(d["foh_hours"] for d in days)
    total_boh = sum(d["boh_hours"] for d in days)
    open_count = sum(d["open_shift_count"] for d in days)
    labor_pct = round(total_p / total_s * 100, 2) if total_s > 0 and total_p > 0 else None
    return {
        "rounded_hours": round(total_h, 2),
        "estimated_pay": round(total_p, 2),
        "sales": round(total_s, 2) if total_s > 0 else None,
        "foh_hours": round(total_foh, 2),
        "boh_hours": round(total_boh, 2),
        "open_shift_count": open_count,
        "labor_pct": labor_pct,
        "day_count": len(days),
    }
