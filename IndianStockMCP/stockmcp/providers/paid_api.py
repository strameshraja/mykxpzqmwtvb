"""Generic paid-provider adapter (set DATA_PROVIDER=paid_api).

Point PAID_API_BASE_URL at a small gateway that maps your vendor's documented API to these canonical JSON shapes.
This is NOT a ready client for any particular vendor - vendors differ in URLs, authentication and field names.

  GET quote/{symbol}        -> {symbol, price, open, high, low, volume, timestamp, source}
  GET history/{symbol}      -> {data: [{date, open, high, low, close, volume}]}      params: period, interval
  GET fundamentals/{symbol} -> canonical fields (market_cap, trailing_pe, roe, debt_to_equity, ...)
  GET financials/{symbol}   -> {annual: [{period_end, revenue, operating_income, ebitda, net_income, eps, interest_expense,
                                total_assets, total_equity, total_debt, cash, current_assets, current_liabilities,
                                receivables, inventory, cfo, capex, fcf, shares, dividends_paid}], quarterly: [...same...]}
  GET shareholding/{symbol} -> {quarters: [{date, promoter, public, fii, dii, mutual_funds, insurance, retail}],
                                pledge: [{date, pledged_pct_of_promoter, pledged_pct_of_total}]}
"""
import pandas as pd
import requests

from .. import cache
from ..config import PAID_API_BASE_URL, PAID_API_TIMEOUT, PAID_API_TOKEN, TTL


def _get(path, params=None):
    if not PAID_API_BASE_URL or not PAID_API_TOKEN:
        raise RuntimeError("Set PAID_API_BASE_URL and PAID_API_TOKEN in .env")
    r = requests.get(f"{PAID_API_BASE_URL}/{path.lstrip('/')}", params=params, timeout=PAID_API_TIMEOUT,
                     headers={"Authorization": f"Bearer {PAID_API_TOKEN}", "Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def get_quote(symbol):
    return _get(f"quote/{symbol.upper()}")


def get_history(symbol, period="1y", interval="1d"):
    def fetch():
        rows = _get(f"history/{symbol.upper()}", {"period": period, "interval": interval}).get("data", [])
        if not rows:
            raise ValueError(f"Paid API returned no history for {symbol}")
        return rows
    rows = cache.get_or_compute(f"ph:{symbol.upper()}:{period}:{interval}", TTL["prices"], fetch)
    df = pd.DataFrame(rows).rename(columns={"date": "Date", "open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"})
    df["Date"] = pd.to_datetime(df["Date"])
    return df.set_index("Date")[["Open", "High", "Low", "Close", "Volume"]].astype(float)


def get_fundamentals(symbol):
    return cache.get_or_compute(f"pf:{symbol.upper()}", TTL["info"], lambda: _get(f"fundamentals/{symbol.upper()}"))


def get_financials(symbol):
    return cache.get_or_compute(f"pfin:{symbol.upper()}", TTL["financials"], lambda: _get(f"financials/{symbol.upper()}"))


def get_shareholding(symbol):
    return cache.get_or_compute(f"pshp:{symbol.upper()}", TTL["ownership"], lambda: _get(f"shareholding/{symbol.upper()}"))
