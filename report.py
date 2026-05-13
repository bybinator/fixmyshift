"""
Build the per-employee pay period report, grouped by house (FOH / BOH).

Takes raw timecards, applies nearest-quarter rounding per shift, sums per
employee, then buckets into FOH / BOH with per-group subtotals and an
overall total.
"""
from dataclasses import dataclass, asdict
from datetime import datetime

from rounding import round_hours_to_quarter
from classifier import Classifier, Classification


_classifier = Classifier()

# Per-role hourly rates live in roles.json under "wage_rates":
#   FOH         → server / busser base rate
#   BOH         → kitchen rate
#   Manager     → applied to anyone with role == "Manager" (overrides house rate)
#   Unclassified → fallback for new hires not yet in roles.json
# MINIMUM_WAGE is kept as a back-compat constant (FOH base) for any
# external imports; report.py now reads rates from the classifier.
MINIMUM_WAGE = _classifier.wage_rates.get("FOH", 18.04)


@dataclass
class EmployeeRow:
    user_id: int
    name: str
    house: str         # "FOH" / "BOH" / "Unclassified"
    role: str          # "Server" / "Busser" / "Kitchen" / ...
    shift_count: int
    raw_hours: float
    rounded_hours: float
    wage_rate: float
    estimated_pay: float
    has_open_shift: bool


def _classify_row(first_name: str, last_name: str) -> Classification:
    return _classifier.classify(first_name, last_name)


def build_report(timecards: list[dict]) -> dict:
    """
    1. Group timecards by employee.
    2. For each shift: round labor.paid_hours to nearest quarter.
    3. Classify each employee as FOH/BOH/Unclassified.
    4. Drop inactive employees entirely.
    5. Emit rows + per-house subtotals + grand total.
    """
    by_employee: dict[int, dict] = {}
    unclassified_names: set[str] = set()

    for tc in timecards:
        first = tc.get("first_name") or ""
        last = tc.get("last_name") or ""
        cls = _classify_row(first, last)
        if not cls.active:
            continue  # skip Laura / Ramiro / Edgar / Kenia entirely

        uid = tc["user_id"]
        name = f"{first.strip()} {last.strip()}".strip() or f"Employee {uid}"
        labor = tc.get("labor") or {}
        paid_hours = float(labor.get("paid_hours") or 0.0)
        wage_rate = _classifier.wage_for(cls)
        is_open = bool(tc.get("clock_in") and not tc.get("clock_out"))

        if cls.house == "Unclassified":
            unclassified_names.add(name)

        slot = by_employee.setdefault(uid, {
            "user_id": uid,
            "name": name,
            "house": cls.house,
            "role": cls.role,
            "shift_count": 0,
            "raw_hours": 0.0,
            "wage_rate": wage_rate,
            "has_open_shift": False,
        })
        slot["shift_count"] += 1
        slot["raw_hours"] += paid_hours
        if is_open:
            slot["has_open_shift"] = True

    # Round the per-employee TOTAL to the nearest quarter (not each shift),
    # so per-shift rounding losses don't accumulate against the worker.
    rows = []
    for d in by_employee.values():
        rounded_total = round_hours_to_quarter(d["raw_hours"] * 3600)
        rows.append(EmployeeRow(
            user_id=d["user_id"], name=d["name"],
            house=d["house"], role=d["role"],
            shift_count=d["shift_count"],
            raw_hours=round(d["raw_hours"], 2),
            rounded_hours=round(rounded_total, 2),
            wage_rate=d["wage_rate"],
            estimated_pay=round(rounded_total * d["wage_rate"], 2),
            has_open_shift=d["has_open_shift"],
        ))

    # Sort by house order (FOH, BOH, Unclassified) then name
    house_order = {"FOH": 0, "BOH": 1, "Unclassified": 2}
    rows.sort(key=lambda r: (house_order.get(r.house, 99), r.name.lower()))

    # Bucket into houses with per-house subtotals
    groups = {"FOH": [], "BOH": [], "Unclassified": []}
    for r in rows:
        groups.setdefault(r.house, []).append(asdict(r))

    house_summaries = []
    for house in ["FOH", "BOH", "Unclassified"]:
        items = groups.get(house, [])
        if not items:
            continue
        house_summaries.append({
            "house": house,
            "rows": items,
            "subtotal": {
                "employee_count": len(items),
                "shift_count": sum(r["shift_count"] for r in items),
                "rounded_hours": round(sum(r["rounded_hours"] for r in items), 2),
                "estimated_pay": round(sum(r["estimated_pay"] for r in items), 2),
                "open_shift_count": sum(1 for r in items if r["has_open_shift"]),
            }
        })

    totals = {
        "employee_count": len(rows),
        "total_shifts": sum(r.shift_count for r in rows),
        "total_rounded_hours": round(sum(r.rounded_hours for r in rows), 2),
        "total_estimated_pay": round(sum(r.estimated_pay for r in rows), 2),
        "open_shift_count": sum(1 for r in rows if r.has_open_shift),
    }
    return {
        "rows": [asdict(r) for r in rows],  # flat list, in display order
        "groups": house_summaries,
        "totals": totals,
        "unclassified_names": sorted(unclassified_names),
    }


def list_open_shifts_detail(timecards: list[dict]) -> list[dict]:
    out = []
    for tc in timecards:
        first = tc.get("first_name") or ""
        last = tc.get("last_name") or ""
        cls = _classify_row(first, last)
        if not cls.active:
            continue
        if tc.get("clock_in") and not tc.get("clock_out"):
            out.append({
                "timecard_id": tc["id"],
                "user_id": tc["user_id"],
                "name": f"{first.strip()} {last.strip()}".strip(),
                "house": cls.house,
                "clock_in": tc["clock_in"],
                "clock_in_pretty": _pretty_time(tc["clock_in"]),
            })
    return out


def _pretty_time(iso: str) -> str:
    """Format a Homebase ISO datetime like 'Thu Apr 23, 3:43 PM' (Windows-safe)."""
    try:
        dt = datetime.fromisoformat(iso)
        hour_12 = dt.hour % 12 or 12
        ampm = "AM" if dt.hour < 12 else "PM"
        return f"{dt.strftime('%a %b')} {dt.day}, {hour_12}:{dt.minute:02d} {ampm}"
    except Exception:
        return iso


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    from homebase_client import HomebaseClient
    from pay_period import current_period

    client = HomebaseClient()
    p = current_period()
    print(f"Period: {p.label}\n")

    tcs = client.list_timecards(p.start, p.end)
    report = build_report(tcs)

    for group in report["groups"]:
        print(f"=== {group['house']} ===")
        print(f"{'Name':<22} {'Role':<10} {'Shifts':>6} {'Hours':>8} {'Rate':>8} {'Est.Pay':>10}")
        for r in group["rows"]:
            flag = " OPEN" if r["has_open_shift"] else ""
            print(f"{r['name']:<22} {r['role']:<10} {r['shift_count']:>6} "
                  f"{r['rounded_hours']:>8.2f} ${r['wage_rate']:>6.2f} ${r['estimated_pay']:>9.2f}{flag}")
        s = group["subtotal"]
        print(f"{'-> ' + group['house'] + ' subtotal':<33} {s['shift_count']:>6} "
              f"{s['rounded_hours']:>8.2f} {'':>8} ${s['estimated_pay']:>9.2f}")
        print()

    t = report["totals"]
    print(f"GRAND TOTAL: {t['employee_count']} employees, {t['total_shifts']} shifts, "
          f"{t['total_rounded_hours']} hours, ${t['total_estimated_pay']} pay, "
          f"{t['open_shift_count']} open")
    if report["unclassified_names"]:
        print(f"\n⚠ UNCLASSIFIED NEW HIRES (add to roles.json):")
        for name in report["unclassified_names"]:
            print(f"   - {name}")
