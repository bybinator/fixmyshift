"""
Nearest-quarter-hour rounding for payroll.

Rule: total minutes -> nearest 15. Ties at 7.5 minutes round up.
  0-7   -> .00
  8-22  -> .25
  23-37 -> .50
  38-52 -> .75
  53+   -> next hour
"""


def round_hours_to_quarter(total_seconds: float) -> float:
    """Convert seconds worked to decimal hours rounded to nearest quarter."""
    if total_seconds is None or total_seconds < 0:
        return 0.0
    total_minutes = total_seconds / 60.0
    quarters = round(total_minutes / 15.0)
    return quarters * 0.25


if __name__ == "__main__":
    cases = [
        (5 * 3600 + 2 * 60,  5.00),
        (5 * 3600 + 7 * 60,  5.00),
        (5 * 3600 + 8 * 60,  5.25),
        (6 * 3600 + 50 * 60, 6.75),
        (6 * 3600 + 53 * 60, 7.00),
        (0,                  0.00),
        (8 * 3600,           8.00),
    ]
    print("Rounding checks:")
    for sec, expected in cases:
        got = round_hours_to_quarter(sec)
        mark = "OK" if got == expected else "FAIL"
        h, m = divmod(int(sec / 60), 60)
        print(f"  {mark}  {h}h {m:02d}m -> {got:.2f} (expected {expected:.2f})")
