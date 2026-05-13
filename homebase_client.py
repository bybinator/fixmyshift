"""
Minimal Homebase API client.

Handles:
- Bearer auth + versioning header
- Pagination via RFC-5988 Link header
- Listing employees, timecards, and open shifts
"""
import os
import re
import time
import requests
from datetime import date, timedelta
from typing import Iterator

# Homebase rejects single-call date ranges > ~31 days with HTTP 422
# (error_code: invalid_date_range). We chunk longer requests to stay safe.
MAX_RANGE_DAYS = 30

BASE_URL = "https://api.joinhomebase.com"


class HomebaseError(Exception):
    pass


class HomebaseClient:
    def __init__(self, api_key: str | None = None, location_id: str | None = None):
        self.api_key = api_key or os.environ.get("HOMEBASE_API_KEY")
        self.location_id = location_id or os.environ.get("HOMEBASE_LOCATION_ID")
        if not self.api_key or self.api_key == "paste_your_key_here":
            raise HomebaseError("HOMEBASE_API_KEY is not set")
        if not self.location_id:
            raise HomebaseError("HOMEBASE_LOCATION_ID is not set")
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/vnd.homebase-v1+json",
        }

    def _get_paginated(self, path: str, params: dict | None = None,
                       per_page: int = 100) -> Iterator[dict]:
        """Yield every record across pages by incrementing page number.

        (We manage pages ourselves because Homebase's Link header returns
        URLs with the wrong hostname - joinhomebase.com instead of
        api.joinhomebase.com - and those 404.)
        """
        url = BASE_URL + path
        page = 1
        while True:
            query = dict(params or {})
            query["page"] = page
            query["per_page"] = per_page
            r = requests.get(url, headers=self.headers, params=query, timeout=15)
            if r.status_code == 429:
                time.sleep(1.0)
                continue
            if r.status_code != 200:
                raise HomebaseError(f"GET {url} page {page} -> {r.status_code}: {r.text[:200]}")
            batch = r.json()
            for item in batch:
                yield item
            if len(batch) < per_page:
                return
            page += 1

    def list_employees(self) -> list[dict]:
        return list(self._get_paginated(f"/locations/{self.location_id}/employees"))

    def list_timecards(self, start: date, end: date) -> list[dict]:
        """Fetch all timecards in [start, end]. Auto-chunks ranges > 30 days
        to work around Homebase's per-request date-range cap. Dedupes by
        timecard ID in case any chunk-boundary shifts return overlaps.
        """
        path = f"/locations/{self.location_id}/timecards"
        seen_ids: set = set()
        out: list[dict] = []

        chunk_start = start
        while chunk_start <= end:
            chunk_end = min(chunk_start + timedelta(days=MAX_RANGE_DAYS - 1), end)
            params = {"start_date": chunk_start.isoformat(), "end_date": chunk_end.isoformat()}
            for tc in self._get_paginated(path, params=params):
                tid = tc.get("id")
                if tid is not None and tid in seen_ids:
                    continue
                if tid is not None:
                    seen_ids.add(tid)
                out.append(tc)
            chunk_start = chunk_end + timedelta(days=1)
        return out

    def find_open_shifts(self, start: date, end: date) -> list[dict]:
        """Timecards with clock_in set but clock_out missing."""
        return [tc for tc in self.list_timecards(start, end)
                if tc.get("clock_in") and not tc.get("clock_out")]


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    from pay_period import current_period

    client = HomebaseClient()
    print(f"Location: {client.location_id}")

    print("\n--- Employees ---")
    employees = client.list_employees()
    print(f"Total employees: {len(employees)}")
    for e in employees[:3]:
        print(f"  {e['id']}: {e['first_name']} {e.get('last_name','')}")

    print(f"\n--- Current pay period ---")
    p = current_period()
    print(p.label, p.start_iso, "to", p.end_iso)

    tcs = client.list_timecards(p.start, p.end)
    print(f"Timecards in period: {len(tcs)}")

    open_shifts = client.find_open_shifts(p.start, p.end)
    print(f"Open (didn't clock out): {len(open_shifts)}")
    for tc in open_shifts[:5]:
        print(f"  {tc['first_name']} clocked in {tc['clock_in']} (no clock_out)")
