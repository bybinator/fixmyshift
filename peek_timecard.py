"""One-shot: print the full schema of a recent timecard so we know the fields."""
import os
import json
import requests
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.environ["HOMEBASE_API_KEY"]
LOC = os.environ["HOMEBASE_LOCATION_ID"]
HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Accept": "application/vnd.homebase-v1+json",
}

r = requests.get(f"https://api.joinhomebase.com/locations/{LOC}/timecards",
                 headers=HEADERS,
                 params={"start_date": "2026-04-01", "end_date": "2026-04-23"},
                 timeout=10)
r.raise_for_status()
timecards = r.json()
print(f"Got {len(timecards)} timecards\n")

# Print the first closed + first open (if any) to see both shapes
first = timecards[0]
print("--- Sample timecard ---")
print(json.dumps(first, indent=2, default=str))
print()
print("Top-level keys:", list(first.keys()))
