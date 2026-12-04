"""Yahoo Finance via yfinance (unofficial, may be delayed or incomplete). Everything here is cached."""
import math

import pandas as pd

from .. import cache
from ..config import TTL


def _yf():
    import yfinance as yf  # imported lazily so the rest of the package loads without it
    return yf


def yahoo_symbol(symbol: str, bse_code: str | None = None) -> str:
    s = str(symbol or "").strip().upper()
    if not s:
        raise ValueError("Empty symbol")
    if "." in s or s.startswith("^"):
        return s
    if bse_code and not s.isalpha() and s.isdigit():
        return f"{s}.BO"
    if s.isdigit():
        return f"{s}.BO"  # a BSE scrip code such as 500325
    return f"{s}.NS"


# ---------- prices ----------
def df_to_json(df: pd.DataFrame) -> dict:
    df = df.dropna(subset=["Close"])
    idx = [pd.Timestamp(x).strftime("%Y-%m-%d") for x in df.index]
    return {"d": idx, "o": [_f(x) for x in df["Open"]], "h": [_f(x) for x in df["High"]], "l": [_f(x) for x in df["Low"]],
            "c": [_f(x) for x in df["Close"]], "v": [int(x) if _f(x) is not None else 0 for x in df["Volume"]]}


def json_to_df(j: dict) -> pd.DataFrame:
    if not j or not j.get("d"):
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
    df = pd.DataFrame({"Open": j["o"], "High": j["h"], "Low": j["l"], "Close": j["c"], "Volume": j["v"]},
                      index=pd.to_datetime(j["d"]))
    return df.astype(float)


def _f(x):
    try:
        v = float(x)
        return None if math.isnan(v) or math.isinf(v) else round(v, 4)
    except (TypeError, ValueError):
        return None


def _clean_hist(df):
    if df is None or df.empty:
        return None
    df = df.rename(columns=str.title)
    need = ["Open", "High", "Low", "Close", "Volume"]
    if any(c not in df.columns for c in need):
        return None
    df = df[need].dropna(subset=["Close"])
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_localize(None)
    return df


def _fetch_history(ysym, period, interval):
    df = _clean_hist(_yf().Ticker(ysym).history(period=period, interval=interval, auto_adjust=False))
    if df is None or df.empty:
        raise ValueError(f"No Yahoo Finance price history for {ysym}. Check the symbol.")
    return df_to_json(df)


def get_history(symbol: str, period: str = "1y", interval: str = "1d", force=False) -> pd.DataFrame:
    ysym = yahoo_symbol(symbol)
    key = f"yh:{ysym}:{period}:{interval}"
    return json_to_df(cache.get_or_compute(key, TTL["prices"], lambda: _fetch_history(ysym, period, interval), force=force))


def batch_history(symbols, period="1y", interval="1d") -> dict:
    """Many symbols in a few yf.download calls (one request per 80 tickers instead of one per stock).
    Already-cached fresh symbols are not downloaded again. Returns {symbol: DataFrame}; failed symbols are left out."""
    out, todo = {}, []
    for s in dict.fromkeys(str(x).upper() for x in symbols if x):
        try:
            ysym = yahoo_symbol(s)
        except ValueError:
            continue
        val, age = cache.peek(f"yh:{ysym}:{period}:{interval}")
        if val is not None and age is not None and age <= TTL["prices"]:
            out[s] = json_to_df(val)
        else:
            todo.append((s, ysym, val))
    for i in range(0, len(todo), 80):
        chunk = todo[i:i + 80]
        try:
            raw = _yf().download([y for _, y, _ in chunk], period=period, interval=interval, group_by="ticker",
                                 auto_adjust=False, threads=True, progress=False)
        except Exception:  # noqa: BLE001 - fall back to the stale copies below
            raw = None
        for s, ysym, stale in chunk:
            df = None
            try:
                if raw is not None and not raw.empty:
                    sub = raw[ysym] if isinstance(raw.columns, pd.MultiIndex) and ysym in raw.columns.get_level_values(0) else (raw if len(chunk) == 1 else None)
                    df = _clean_hist(sub.copy()) if sub is not None else None
            except Exception:  # noqa: BLE001
                df = None
            if df is not None and not df.empty:
                j = df_to_json(df)
                cache.put(f"yh:{ysym}:{period}:{interval}", j)
                out[s] = json_to_df(j)
            elif stale is not None:
                out[s] = json_to_df(stale)
    return out


# ---------- company info ----------
_INFO_KEYS = ["longName", "shortName", "sector", "industry", "marketCap", "currentPrice", "previousClose", "trailingPE", "forwardPE",
              "priceToBook", "returnOnEquity", "returnOnAssets", "debtToEquity", "profitMargins", "operatingMargins", "revenueGrowth",
              "earningsGrowth", "freeCashflow", "operatingCashflow", "trailingEps", "forwardEps", "dividendYield", "beta", "bookValue",
              "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "averageVolume", "sharesOutstanding", "heldPercentInsiders", "heldPercentInstitutions",
              "totalDebt", "totalCash", "enterpriseToEbitda", "pegRatio", "currency", "longBusinessSummary", "website", "fullTimeEmployees"]


def _fetch_info(ysym):
    info = _yf().Ticker(ysym).get_info() or {}
    out = {k: info.get(k) for k in _INFO_KEYS if info.get(k) is not None}
    if not out:
        raise ValueError(f"No Yahoo Finance company data for {ysym}")
    if out.get("longBusinessSummary"):
        out["longBusinessSummary"] = str(out["longBusinessSummary"])[:1500]
    return out


def get_info(symbol: str, force=False) -> dict:
    ysym = yahoo_symbol(symbol)
    return cache.get_or_compute(f"yi:{ysym}", TTL["info"], lambda: _fetch_info(ysym), force=force)


# ---------- financial statements ----------
def _frame(df) -> dict:
    """yfinance statement (rows = line items, columns = period ends) -> {"2025-03-31": {"Total Revenue": 1.0, ...}}."""
    out = {}
    if df is None or getattr(df, "empty", True):
        return out
    for col in df.columns:
        try:
            key = pd.Timestamp(col).strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            continue
        row = {}
        for item, val in df[col].items():
            v = _f(val)
            if v is not None:
                row[str(item)] = v
        if row:
            out[key] = row
    return out


def _fetch_statements(ysym):
    t = _yf().Ticker(ysym)
    res = {"annual": {}, "quarterly": {}}
    for name, attr in (("income", "income_stmt"), ("balance", "balance_sheet"), ("cashflow", "cashflow")):
        try:
            res["annual"][name] = _frame(getattr(t, attr))
        except Exception:  # noqa: BLE001
            res["annual"][name] = {}
    for name, attr in (("income", "quarterly_income_stmt"), ("balance", "quarterly_balance_sheet"), ("cashflow", "quarterly_cashflow")):
        try:
            res["quarterly"][name] = _frame(getattr(t, attr))
        except Exception:  # noqa: BLE001
            res["quarterly"][name] = {}
    if not any(res["annual"].values()):
        raise ValueError(f"No Yahoo Finance statements for {ysym}")
    return res


def get_statements(symbol: str, force=False) -> dict:
    ysym = yahoo_symbol(symbol)
    return cache.get_or_compute(f"ys:{ysym}", TTL["financials"], lambda: _fetch_statements(ysym), force=force)


def _fetch_holders(ysym):
    t = _yf().Ticker(ysym)
    out = {}
    try:
        mh = t.major_holders
        if mh is not None and not mh.empty:
            if "Value" in mh.columns:
                for k, v in mh["Value"].items():
                    out[str(k)] = _f(v)
            else:  # old yfinance layout: two columns [value, label]
                for _, r in mh.iterrows():
                    out[str(r.iloc[1])] = r.iloc[0]
    except Exception:  # noqa: BLE001
        pass
    return out


def get_holders(symbol: str) -> dict:
    ysym = yahoo_symbol(symbol)
    return cache.get_or_compute(f"yhd:{ysym}", TTL["ownership"], lambda: _fetch_holders(ysym))
