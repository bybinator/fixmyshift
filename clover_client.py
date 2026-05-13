"""
Read-only Clover REST client for sales totals.

Scope: ONLY orders + payments aggregated into a sales summary. No inventory,
no customers, no employees, no writes. The client exposes exactly two methods
(list_orders, net_sales) so a reader can confirm read-only at a glance.

Auth comes from env vars (never the frontend):
  CLOVER_BASE_URL       e.g. https://api.clover.com  (or apisandbox.dev.clover.com)
  CLOVER_MERCHANT_ID    13-char merchant id
  CLOVER_API_TOKEN      bearer token, _R scopes only (MERCHANT_R, ORDERS_R)

Date filtering uses America/Los_Angeles day boundaries — the restaurant's
local timezone — converted to epoch milliseconds for Clover's createdTime.
"""
import os
import time
import requests
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo


LOCATION_TZ = ZoneInfo("America/Los_Angeles")
DEFAULT_TIMEOUT = 10  # seconds — never hang the dashboard
PAGE_LIMIT = 1000     # Clover hard cap
CACHE_TTL_SECONDS = 300  # protects against refresh spam; payroll periods are slow-changing


class CloverError(Exception):
    pass


class CloverConfigError(CloverError):
    """Raised when env vars are missing — distinct so the route can return a
    'not configured' status instead of a generic 502."""


class CloverClient:
    def __init__(self, base_url: str | None = None,
                 merchant_id: str | None = None,
                 api_token: str | None = None):
        self.base_url = (base_url or os.environ.get("CLOVER_BASE_URL", "")).rstrip("/")
        self.merchant_id = merchant_id or os.environ.get("CLOVER_MERCHANT_ID", "")
        self.api_token = api_token or os.environ.get("CLOVER_API_TOKEN", "")
        if not self.base_url:
            raise CloverConfigError("CLOVER_BASE_URL is not set")
        if not self.merchant_id:
            raise CloverConfigError("CLOVER_MERCHANT_ID is not set")
        if not self.api_token or self.api_token == "paste_your_token_here":
            raise CloverConfigError("CLOVER_API_TOKEN is not set")
        self.headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Accept": "application/json",
        }

    def _orders_url(self) -> str:
        return f"{self.base_url}/v3/merchants/{self.merchant_id}/orders"

    @staticmethod
    def _day_bounds_ms(start_date: date, end_date: date) -> tuple[int, int]:
        """Convert local-day [start, end] to epoch-ms covering the full days
        in America/Los_Angeles (00:00:00.000 → 23:59:59.999)."""
        start_dt = datetime.combine(start_date, dtime(0, 0, 0, 0), tzinfo=LOCATION_TZ)
        end_dt = datetime.combine(end_date, dtime(23, 59, 59, 999_000), tzinfo=LOCATION_TZ)
        return int(start_dt.timestamp() * 1000), int(end_dt.timestamp() * 1000)

    def list_orders(self, start_date: date, end_date: date) -> list[dict]:
        """Read-only: fetch all locked orders in [start_date, end_date] PT.

        Returns a minimal projection — only fields needed for sales totals.
        Customer, employee, and inventory fields are explicitly stripped.
        """
        start_ms, end_ms = self._day_bounds_ms(start_date, end_date)
        url = self._orders_url()
        out: list[dict] = []
        offset = 0
        while True:
            params = [
                ("filter", f"createdTime>={start_ms}"),
                ("filter", f"createdTime<={end_ms}"),
                ("filter", "state=locked"),
                ("limit", PAGE_LIMIT),
                ("offset", offset),
            ]
            try:
                r = requests.get(url, headers=self.headers, params=params, timeout=DEFAULT_TIMEOUT)
            except requests.RequestException as e:
                raise CloverError(f"Clover request failed: {e.__class__.__name__}") from None
            if r.status_code == 429:
                # one polite retry on rate-limit, then give up
                time.sleep(1.0)
                r = requests.get(url, headers=self.headers, params=params, timeout=DEFAULT_TIMEOUT)
            if r.status_code == 401 or r.status_code == 403:
                raise CloverError(f"Clover auth rejected ({r.status_code})")
            if r.status_code >= 400:
                # don't echo Clover's error body — could leak token hints
                raise CloverError(f"Clover returned HTTP {r.status_code}")
            try:
                payload = r.json()
            except ValueError:
                raise CloverError("Clover returned non-JSON response")
            elements = payload.get("elements") or []
            for o in elements:
                out.append({
                    "total": int(o.get("total") or 0),         # cents, includes tax
                    "taxAmount": int(o.get("taxAmount") or 0), # cents
                    "state": o.get("state") or "",
                })
            if len(elements) < PAGE_LIMIT:
                break
            offset += PAGE_LIMIT
            if offset > 50_000:  # hard safety cap; a single period shouldn't approach this
                break
        return out

    def net_sales(self, start_date: date, end_date: date) -> dict:
        """Aggregate sales summary for [start_date, end_date]. Cached briefly.

        Returns dollars (float), not cents. Net sales = gross - tax.
        """
        cached = _CACHE_GET((self.merchant_id, start_date.isoformat(), end_date.isoformat()))
        if cached is not None:
            return cached

        orders = self.list_orders(start_date, end_date)
        gross_cents = sum(o["total"] for o in orders)
        tax_cents = sum(o["taxAmount"] for o in orders)
        net_cents = gross_cents - tax_cents
        result = {
            "source": "clover",
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
            "net_sales": round(net_cents / 100.0, 2),
            "gross_sales": round(gross_cents / 100.0, 2),
            "tax": round(tax_cents / 100.0, 2),
            "order_count": len(orders),
            "currency": "USD",
        }
        _CACHE_SET((self.merchant_id, start_date.isoformat(), end_date.isoformat()), result)
        return result


# ---- tiny TTL cache (per-process, not shared across workers) ----
_CACHE: dict = {}


def _CACHE_GET(key):
    entry = _CACHE.get(key)
    if not entry:
        return None
    expires_at, value = entry
    if expires_at < time.time():
        _CACHE.pop(key, None)
        return None
    return value


def _CACHE_SET(key, value):
    _CACHE[key] = (time.time() + CACHE_TTL_SECONDS, value)


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    from pay_period import current_period

    try:
        client = CloverClient()
    except CloverConfigError as e:
        print(f"Clover not configured: {e}")
        raise SystemExit(0)

    p = current_period()
    print(f"Querying Clover for {p.label} ({p.start_iso} -> {p.end_iso})")
    summary = client.net_sales(p.start, p.end)
    print(f"  Net sales:    ${summary['net_sales']:,.2f}")
    print(f"  Gross sales:  ${summary['gross_sales']:,.2f}")
    print(f"  Tax:          ${summary['tax']:,.2f}")
    print(f"  Order count:  {summary['order_count']}")
