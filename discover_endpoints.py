"""
Probe Homebase endpoints to discover what's available for timesheets/employees.
"""
import os
import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.environ["HOMEBASE_API_KEY"]
LOC = os.environ["HOMEBASE_LOCATION_ID"]
BASE = "https://api.joinhomebase.com"
HEADERS = {"Authorization": f"Bearer {API_KEY}"}

candidates = [
    f"/locations/{LOC}/employees",
    f"/locations/{LOC}/timecards",
    f"/locations/{LOC}/time_cards",
    f"/locations/{LOC}/shifts",
    f"/locations/{LOC}/timesheets",
    f"/locations/{LOC}/jobs",
    f"/locations/{LOC}/roles",
]

for path in candidates:
    url = BASE + path
    try:
        r = requests.get(url, headers=HEADERS, timeout=10,
                         params={"start_date": "2026-04-01", "end_date": "2026-04-15"})
        status = r.status_code
        body_preview = r.text[:300].replace("\n", " ")
        print(f"[{status}] GET {path}")
        print(f"  -> {body_preview}")
        print()
    except requests.exceptions.RequestException as e:
        print(f"[ERR] {path}: {e}\n")
