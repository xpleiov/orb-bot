"""Small Alpaca REST client. The trading address is fixed to the PAPER environment."""
import os
import time
from datetime import datetime, timezone

import requests

from . import config as c
from .strategy import Bar

PAPER = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"Alpaca {status}: {body}")
        self.status = status


class Alpaca:
    def __init__(self):
        key, secret = os.environ.get("ALPACA_API_KEY"), os.environ.get("ALPACA_SECRET_KEY")
        if not key or not secret:
            raise SystemExit("Set ALPACA_API_KEY and ALPACA_SECRET_KEY (paper-account keys).")
        self.http = requests.Session()
        self.http.headers.update({"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})

    def _call(self, method, url, **kw):
        # Retrying an order is safe: its client_order_id can only be used once.
        for attempt in range(5):
            wait = 2 ** attempt
            try:
                r = self.http.request(method, url, timeout=15, **kw)
            except requests.RequestException:
                if attempt == 4:
                    raise
            else:
                if r.status_code < 400:
                    return r.json() if r.content else None
                if (r.status_code != 429 and r.status_code < 500) or attempt == 4:
                    raise ApiError(r.status_code, r.text[:300])
                if r.status_code == 429:  # the free plan allows 200 calls a minute
                    wait = max(wait, 15)
            time.sleep(wait)

    # --- account and orders ---
    def account(self):
        return self._call("GET", f"{PAPER}/v2/account")

    def calendar(self, start, end):
        """[(date, open, close)] in New York time."""
        rows = self._call("GET", f"{PAPER}/v2/calendar", params={"start": str(start), "end": str(end)})
        at = lambda d, t: datetime.strptime(f"{d} {t}", "%Y-%m-%d %H:%M").replace(tzinfo=c.ET)
        return [(at(r["date"], r["open"]).date(), at(r["date"], r["open"]), at(r["date"], r["close"]))
                for r in rows]

    def position_qty(self, symbol):
        """Signed share count, 0 if flat."""
        try:
            return int(float(self._call("GET", f"{PAPER}/v2/positions/{symbol}")["qty"]))
        except ApiError as e:
            if e.status == 404:
                return 0
            raise

    def orders(self, symbol, status="all", after=None):
        params = {"symbols": symbol, "status": status, "nested": "true", "limit": 500, "direction": "desc"}
        if after:
            params["after"] = _utc(after)
        return self._call("GET", f"{PAPER}/v2/orders", params=params)

    def order_by_client_id(self, client_id):
        try:
            return self._call("GET", f"{PAPER}/v2/orders:by_client_order_id",
                              params={"client_order_id": client_id, "nested": "true"})
        except ApiError as e:
            if e.status == 404:
                return None
            raise

    def submit(self, body):
        try:
            return self._call("POST", f"{PAPER}/v2/orders", json=body)
        except ApiError as e:
            existing = self.order_by_client_id(body["client_order_id"]) if e.status == 422 else None
            if existing:
                return existing
            raise

    def cancel(self, order_id):
        try:
            self._call("DELETE", f"{PAPER}/v2/orders/{order_id}")
        except ApiError as e:
            if e.status not in (404, 422):  # already filled or cancelled
                raise

    # --- market data ---
    def last_price(self, symbol):
        r = self._call("GET", f"{DATA}/v2/stocks/{symbol}/trades/latest", params={"feed": c.DATA_FEED})
        return float(r["trade"]["p"])

    def bars(self, symbol, timeframe, start, end, feed, adjustment="split"):
        """Bars that start in [start, end), New York time."""
        params = {"timeframe": timeframe, "start": _utc(start), "end": _utc(end), "feed": feed,
                  "limit": 10000, "adjustment": adjustment}
        out = []
        while True:
            r = self._call("GET", f"{DATA}/v2/stocks/{symbol}/bars", params=params)
            for b in r.get("bars") or []:
                t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(c.ET)
                if t < end:
                    out.append(Bar(t, b["o"], b["h"], b["l"], b["c"], b["v"]))
            if not r.get("next_page_token"):
                return out
            params["page_token"] = r["next_page_token"]


def _utc(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
