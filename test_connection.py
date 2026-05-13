"""
Homebase API connection test.
Tries a few common auth patterns and base URLs to discover what works.
Run: python test_connection.py
"""
import os
import sys
import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.environ.get("HOMEBASE_API_KEY")
LOCATION_ID = os.environ.get("HOMEBASE_LOCATION_ID")

if not API_KEY or API_KEY == "paste_your_key_here":
    print("ERROR: HOMEBASE_API_KEY is not set in .env")
    sys.exit(1)

print(f"Key loaded (length {len(API_KEY)}, first 4 chars: {API_KEY[:4]}...)")
print(f"Location ID: {LOCATION_ID or '(none)'}")
print()

candidates = [
    ("https://api.joinhomebase.com/v1/locations", {"Authorization": f"Bearer {API_KEY}"}),
    ("https://api.joinhomebase.com/locations", {"Authorization": f"Bearer {API_KEY}"}),
    ("https://app.joinhomebase.com/api/v1/locations", {"Authorization": f"Bearer {API_KEY}"}),
    ("https://api.joinhomebase.com/v1/locations", {"X-API-Key": API_KEY}),
]

for url, headers in candidates:
    try:
        r = requests.get(url, headers=headers, timeout=10)
        auth_label = "Bearer" if "Authorization" in headers else "X-API-Key"
        print(f"[{r.status_code}] {auth_label}  {url}")
        if r.status_code == 200:
            print("  SUCCESS. Response preview:")
            print(f"  {r.text[:500]}")
            print()
            print(f"WORKING CONFIG: base URL = {url.rsplit('/locations', 1)[0]}, auth = {auth_label}")
            sys.exit(0)
        elif r.status_code in (401, 403):
            print(f"  Auth rejected: {r.text[:200]}")
        else:
            print(f"  Response: {r.text[:200]}")
    except requests.exceptions.RequestException as e:
        print(f"[ERR] {url}: {e}")
    print()

print("None of the common patterns worked. Please check the API docs page for the exact base URL and auth header.")
