"""
Semi-monthly pay period math.
Period 1: day 1-15 of a month.
Period 2: day 16-end (28, 29, 30, or 31 - handled by calendar module).
"""
from calendar import monthrange
from datetime import date
from dataclasses import dataclass


@dataclass
class Period:
    start: date
    end: date
    label: str  # e.g. "April 2026 (1-15)"

    @property
    def start_iso(self) -> str:
        return self.start.isoformat()

    @property
    def end_iso(self) -> str:
        return self.end.isoformat()


def period_for(year: int, month: int, half: int) -> Period:
    """half = 1 for 1-15, 2 for 16-end."""
    if half == 1:
        start, end = date(year, month, 1), date(year, month, 15)
    elif half == 2:
        last_day = monthrange(year, month)[1]
        start, end = date(year, month, 16), date(year, month, last_day)
    else:
        raise ValueError("half must be 1 or 2")
    month_name = start.strftime("%B %Y")
    return Period(start, end, f"{month_name} ({start.day}-{end.day})")


def current_period(today: date | None = None) -> Period:
    today = today or date.today()
    half = 1 if today.day <= 15 else 2
    return period_for(today.year, today.month, half)


def previous_period(today: date | None = None) -> Period:
    today = today or date.today()
    if today.day <= 15:
        # previous period is second half of prior month
        if today.month == 1:
            return period_for(today.year - 1, 12, 2)
        return period_for(today.year, today.month - 1, 2)
    return period_for(today.year, today.month, 1)


def custom_period(start: date, end: date) -> Period:
    """Label is human-friendly and Windows-safe (no %-d)."""
    if end < start:
        raise ValueError("end must be on or after start")
    if start == end:
        label = f"{start.strftime('%B')} {start.day}, {start.year}"
    elif start.year == end.year and start.month == end.month:
        label = f"{start.strftime('%b')} {start.day}–{end.day}, {start.year}"
    elif start.year == end.year:
        label = f"{start.strftime('%b')} {start.day} – {end.strftime('%b')} {end.day}, {start.year}"
    else:
        label = f"{start.strftime('%b')} {start.day}, {start.year} – {end.strftime('%b')} {end.day}, {end.year}"
    return Period(start, end, label)


def all_periods_between(start_year: int, start_month: int,
                        end_year: int, end_month: int) -> list[Period]:
    """All semi-monthly periods from start_year/month to end_year/month inclusive."""
    out = []
    y, m = start_year, start_month
    while (y, m) <= (end_year, end_month):
        out.append(period_for(y, m, 1))
        out.append(period_for(y, m, 2))
        if m == 12:
            y, m = y + 1, 1
        else:
            m += 1
    return out


if __name__ == "__main__":
    checks = [
        (date(2026, 4, 23), "April 2026 (16-30)"),
        (date(2026, 4, 1),  "April 2026 (1-15)"),
        (date(2026, 4, 15), "April 2026 (1-15)"),
        (date(2026, 4, 16), "April 2026 (16-30)"),
        (date(2026, 2, 20), "February 2026 (16-28)"),  # 2026 is not a leap year
        (date(2024, 2, 20), "February 2024 (16-29)"),  # 2024 IS a leap year
        (date(2026, 1, 10), "January 2026 (1-15)"),
    ]
    print("Current period checks:")
    for today, expected_label in checks:
        p = current_period(today)
        mark = "OK" if p.label == expected_label else "FAIL"
        print(f"  {mark}  {today.isoformat()} -> {p.label} ({p.start_iso} to {p.end_iso})")

    print("\nPrevious period from 2026-01-10 (should be Dec 2025 second half):")
    p = previous_period(date(2026, 1, 10))
    print(f"  {p.label} ({p.start_iso} to {p.end_iso})")
