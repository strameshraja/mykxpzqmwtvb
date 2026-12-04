"""One entry point for every analysis (used by the MCP tools and by the web app).

Speed:
* each data source is cached (memory + SQLite) and a stale copy is served at once while it refreshes in the background
* the parts of one stock are fetched in parallel; whole sectors / indices use one batch price download
* finished stock reports are cached for TTL_REPORT (20 min by default)
* deep rankings of many stocks run as background jobs with progress
"""
import math
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import cache
from .config import DATA_PROVIDER, MAX_WORKERS, NSE_ENABLED, TTL
from .engines import financials as fin_eng
from .engines import fundamental, ownership, ranking, smc, technical, universe
from .engines.screener import passes_user_quality_rules
from .providers import nse, paid_api, yahoo

IST = timezone(timedelta(hours=5, minutes=30))
_POOL = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="stockmcp")
# whole-stock reports fan out on their own pool (each report itself waits on _POOL: one shared pool could deadlock)
_OUTER = ThreadPoolExecutor(max_workers=max(2, MAX_WORKERS // 2), thread_name_prefix="stockmcp-rank")

INDEX_TICKERS = {"NIFTY 50": "^NSEI", "SENSEX": "^BSESN", "BANK NIFTY": "^NSEBANK", "NIFTY IT": "^CNXIT", "NIFTY AUTO": "^CNXAUTO",
                 "NIFTY PHARMA": "^CNXPHARMA", "NIFTY FMCG": "^CNXFMCG", "NIFTY METAL": "^CNXMETAL", "NIFTY ENERGY": "^CNXENERGY",
                 "NIFTY REALTY": "^CNXREALTY", "NIFTY PSU BANK": "^CNXPSUBANK", "INDIA VIX": "^INDIAVIX"}


def now_ist():
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")


def clean(o):
    """numpy / pandas / NaN -> plain JSON values."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        v = float(o)
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.strftime("%Y-%m-%d")
    return o


def norm_symbol(symbol):
    s = str(symbol or "").strip().upper()
    for suf in (".NS", ".BO"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    if not s:
        raise ValueError("Enter a stock symbol, e.g. RELIANCE, TCS or a BSE code like 500325.")
    return s


# ---------- data access (provider switch) ----------
def history(symbol, period="2y"):
    if DATA_PROVIDER == "paid_api":
        return paid_api.get_history(symbol, period, "1d")
    return yahoo.get_history(universe.yahoo_ticker(symbol), period, "1d")


def fundamentals(symbol):
    if DATA_PROVIDER == "paid_api":
        try:
            return paid_api.get_fundamentals(symbol)
        except Exception:  # noqa: BLE001 - fall through to Yahoo
            pass
    return fundamental.normalize_yahoo(yahoo.get_info(universe.yahoo_ticker(symbol)))


def statements(symbol):
    if DATA_PROVIDER == "paid_api":
        try:
            d = paid_api.get_financials(symbol)
            return sorted(d.get("annual") or [], key=lambda r: r["period_end"]), sorted(d.get("quarterly") or [], key=lambda r: r["period_end"]), "paid provider"
        except Exception:  # noqa: BLE001
            pass
    stm = yahoo.get_statements(universe.yahoo_ticker(symbol))
    return fin_eng.canonical_from_yahoo(stm, "annual"), fin_eng.canonical_from_yahoo(stm, "quarterly"), "Yahoo Finance statements"


def _safe(fn, *a, **k):
    try:
        return fn(*a, **k), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {str(exc)[:200]}"


def _chart(df, n=520):
    d = df.iloc[-n:]
    sma50 = df["Close"].rolling(50).mean().iloc[-n:]
    sma200 = df["Close"].rolling(200).mean().iloc[-n:]
    return {"d": [pd.Timestamp(x).strftime("%Y-%m-%d") for x in d.index], "o": d["Open"].round(2).tolist(), "h": d["High"].round(2).tolist(),
            "l": d["Low"].round(2).tolist(), "c": d["Close"].round(2).tolist(), "v": d["Volume"].astype(float).tolist(),
            "sma50": [None if pd.isna(x) else round(float(x), 2) for x in sma50],
            "sma200": [None if pd.isna(x) else round(float(x), 2) for x in sma200]}


# ---------- one stock ----------
def analyze_stock(symbol, depth="full", use_ai=True, force=False, live_price=None, price_fn=None, feed="yahoo") -> dict:
    """Complete report: price & technicals, SMC (daily + weekly), 5-year financials, promoter / pledge / FII / DII,
    score, risk and written summary. depth='quick' skips statements and shareholding (faster).
    price_fn(symbol) -> daily OHLCV DataFrame replaces the default price source (the web app passes the broker's candles
    when feed='broker'); if it fails, Yahoo is used and the report says so."""
    sym = norm_symbol(symbol)
    feed = feed if price_fn else "yahoo"
    key = f"report:v2:{sym}:{depth}:{int(bool(use_ai))}:{feed}"
    rep = cache.get_or_compute(key, TTL["report"], lambda: _build_stock(sym, depth, use_ai, price_fn, feed), force=force)
    if live_price:
        rep = dict(rep, live_price=live_price)
    rep = dict(rep, cache_age_sec=round(cache.age_of(key) or 0))
    return rep


def _feed_label(feed):
    names = {"kite": "Zerodha Kite", "breeze": "ICICI Breeze", "kotak": "Kotak Neo"}
    return f"{names.get(feed.split(':')[-1], feed.split(':')[-1])} (broker feed)" if feed.startswith("broker") else feed


def _prices(sym, price_fn, feed):
    """(DataFrame, source label, fallback note)."""
    if price_fn:
        df, err = _safe(price_fn, sym)
        if df is not None and len(df) >= 30:
            return df, _feed_label(feed), None
        note = f"{_feed_label(feed)} unavailable ({err or 'too few candles'}) - Yahoo Finance used"
    else:
        note = None
    return history(sym, "2y"), ("paid provider" if DATA_PROVIDER == "paid_api" else "Yahoo Finance"), note


def _quote_from_candles(df, f, src):
    if df is None or len(df) < 2:
        return {}
    c = df["Close"]
    last, prev = float(c.iloc[-1]), float(c.iloc[-2])
    yr = df.iloc[-252:]
    return {"company": f.get("company_name"), "last_price": round(last, 2), "prev_close": round(prev, 2), "change": round(last - prev, 2),
            "pchange": round((last / prev - 1) * 100, 2) if prev else None, "week52_high": round(float(yr["High"].max()), 2),
            "week52_low": round(float(yr["Low"].min()), 2), "symbol_pe": f.get("trailing_pe"), "sector_pe": None,
            "last_update": pd.Timestamp(df.index[-1]).strftime("%Y-%m-%d"), "source": src}


def _build_stock(sym, depth, use_ai, price_fn=None, feed="yahoo"):
    t0 = time.time()
    rec = universe.lookup(sym) or {}
    nse_listed = rec.get("nse", not sym.isdigit())
    jobs = {"hist": _POOL.submit(_safe, _prices, sym, price_fn, feed), "fund": _POOL.submit(_safe, fundamentals, sym)}
    if NSE_ENABLED and nse_listed:
        jobs["quote"] = _POOL.submit(_safe, nse.quote, sym)
    if depth == "full":
        jobs["stm"] = _POOL.submit(_safe, statements, sym)
        jobs["own"] = _POOL.submit(_safe, ownership.collect, sym, nse_listed)
    res = {k: f.result() for k, f in jobs.items()}
    errors = {k: v[1] for k, v in res.items() if v[1]}
    df, price_src, price_note = res["hist"][0] or (None, None, None)
    if price_note:
        errors["price_feed"] = price_note
    if df is None or df.empty:
        raise ValueError(f"No price data found for {sym}. {errors.get('hist', '')}".strip())
    f = res["fund"][0] or {}
    q = res.get("quote", (None, None))[0] or {}
    notes = []
    if not q:   # NSE quote refused / BSE-only: price, change and 52-week range from the candles in use (the broker's when feed=broker)
        q = _quote_from_candles(df, f, price_src)
        if errors.pop("quote", None):
            notes.append(f"NSE quote page not reachable - price and 52-week range taken from {price_src}; NSE sector P/E not shown")
    sector = q.get("macro") or rec.get("sector") or f.get("sector")
    out = {"symbol": sym, "name": q.get("company") or f.get("company_name") or rec.get("name") or sym, "sector": sector,
           "industry": q.get("basic_industry") or q.get("industry") or f.get("industry"), "exchange": "NSE" if nse_listed else "BSE",
           "bse_code": rec.get("bse_code"), "indices": rec.get("indices", []), "depth": depth, "generated_at": now_ist(),
           "quote": q, "fundamentals": f, "errors": errors, "notes": notes, "feed": feed if not price_note else "yahoo", "price_source": price_src}
    out["technical"], e = _safe(technical.analyze, df)
    if e:
        errors["technical"] = e
    out["support_resistance"], _ = _safe(technical.support_resistance, df.iloc[-250:], 5)
    out["smc"], e = _safe(smc.analyze, df.iloc[-300:])
    if e:
        errors["smc"] = e
    wk = df.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
    weekly, _ = _safe(smc.analyze, wk, 3, 2)
    out["smc_weekly"] = {k: weekly.get(k) for k in ("available", "bias", "bias_score", "summary", "premium_discount", "external")} if weekly else None
    out["chart"] = _chart(df)
    sources = [f"Prices: {price_src} daily candles up to {out['technical'].get('last_date') if out.get('technical') else '?'}"]
    if q and q.get("source", "NSE") == "NSE":
        sources.append(f"NSE quote ({q.get('last_update') or 'latest'})")
    if depth == "full":
        stm = res["stm"][0]
        if stm:
            annual, quarterly, src = stm
            out["financials"] = fin_eng.analyze(annual, quarterly, sector)
            sources.append(f"Financials: {src}")
        else:
            out["financials"] = {"available": False, "note": "Statements unavailable: " + errors.get("stm", "")}
        raw = res["own"][0]
        out["ownership"] = ownership.analyze(raw) if raw else {"available": False, "note": "Shareholding unavailable: " + errors.get("own", "")}
        sources += out["ownership"].get("sources", [])
        out["screen"] = passes_user_quality_rules(f, out["financials"], out["ownership"])
    out["sources"] = sources
    out["analysis"] = ranking.report(out, use_ai=use_ai and depth == "full")
    out["timing_ms"] = round((time.time() - t0) * 1000)
    return clean(out)


# ---------- many stocks (sector / overview / ranking) ----------
def _snapshot(sym, df, f, rec):
    tech, _ = _safe(technical.analyze, df) if df is not None and len(df) >= 30 else (None, None)
    s, _ = _safe(smc.analyze, df.iloc[-300:]) if df is not None and len(df) >= 40 else (None, None)
    r = {"symbol": sym, "fundamentals": f or {}, "technical": tech or {}, "smc": s or {}}
    rk = ranking.risk(r)
    sc = ranking.risk_adjust(ranking.score(r), rk)
    f = f or {}
    tech = tech or {}
    return {"symbol": sym, "name": f.get("company_name") or rec.get("name") or sym, "sector": rec.get("sector") or f.get("sector"),
            "price": tech.get("latest_close"), "chg_1d_pct": _ret1(df), "return_1w_pct": tech.get("return_1w_pct"),
            "return_1m_pct": tech.get("return_1m_pct"), "return_3m_pct": tech.get("return_3m_pct"), "return_1y_pct": tech.get("return_1y_pct"),
            "rsi14": tech.get("rsi14"), "above_sma50": tech.get("trend_vs_sma50") == "above" if tech.get("trend_vs_sma50") else None,
            "above_sma200": tech.get("trend_vs_sma200") == "above" if tech.get("trend_vs_sma200") else None,
            "from_52w_high_pct": tech.get("from_52w_high_pct"), "volatility_pct": tech.get("volatility_annual_pct"),
            "market_cap_cr": f.get("market_cap_cr"), "pe": f.get("trailing_pe"), "roe_pct": f.get("roe_percent"),
            "debt_to_equity": f.get("debt_to_equity_ratio"), "smc_bias": s.get("bias") if s else None,
            "score": sc["overall"], "label": sc["label"], "raw_score": sc.get("raw"), "subscores": sc["subscores"], "coverage_pct": sc["coverage_pct"],
            "risk_score": rk["score"], "risk_grade": rk["grade"], "top_risk": rk["reasons"][0]["reason"] if rk["reasons"] else None}


def _ret1(df):
    if df is None or len(df) < 2:
        return None
    return round((float(df["Close"].iloc[-1]) / float(df["Close"].iloc[-2]) - 1) * 100, 2)


def snapshots(symbols, with_fundamentals=True):
    syms = [norm_symbol(s) for s in symbols]
    recs = {s: (universe.lookup(s) or {}) for s in syms}
    tick = {s: universe.yahoo_ticker(s) for s in syms}
    if DATA_PROVIDER == "paid_api":
        hist = {s: _safe(history, s, "2y")[0] for s in syms}
    else:
        raw = yahoo.batch_history(list(tick.values()), "2y")
        hist = {s: raw.get(tick[s].upper()) for s in syms}
    funds = {}
    if with_fundamentals:
        futs = {_POOL.submit(_safe, fundamentals, s): s for s in syms}
        for fu in as_completed(futs):
            funds[futs[fu]] = fu.result()[0]
    rows, missing = [], []
    for s in syms:
        if hist.get(s) is None or hist[s].empty:
            missing.append(s)
            continue
        rows.append(_snapshot(s, hist[s], funds.get(s), recs[s]))
    return rows, missing


def _breadth(rows):
    n = len(rows) or 1
    adv = sum(1 for r in rows if (r.get("chg_1d_pct") or 0) > 0)
    dec = sum(1 for r in rows if (r.get("chg_1d_pct") or 0) < 0)
    return {"stocks": len(rows), "advancing": adv, "declining": dec,
            "above_sma50_pct": round(100 * sum(1 for r in rows if r.get("above_sma50")) / n, 1),
            "above_sma200_pct": round(100 * sum(1 for r in rows if r.get("above_sma200")) / n, 1),
            "smc_bullish": sum(1 for r in rows if r.get("smc_bias") == "bullish"), "smc_bearish": sum(1 for r in rows if r.get("smc_bias") == "bearish")}


def _median(vals):
    v = sorted(x for x in vals if isinstance(x, (int, float)))
    if not v:
        return None
    m = len(v) // 2
    return round(v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2, 2)


def analyze_sector(sector, scope="NIFTY500", limit=40, force=False) -> dict:
    scope = (scope or "NIFTY500").upper()
    key = f"sector:v2:{scope}:{sector.lower()}:{limit}"

    def build():
        mem = universe.members(scope, sector=sector, limit=limit)
        if not mem and scope != "ALL":
            mem = universe.members("ALL", sector=sector, limit=limit)
        if not mem:
            raise ValueError(f"No stocks found for sector '{sector}'.")
        rows, missing = snapshots([m["symbol"] for m in mem])
        rows.sort(key=lambda r: -(r["score"] if r["score"] is not None else -1))
        return clean({"sector": sector, "scope": scope, "generated_at": now_ist(), "breadth": _breadth(rows),
                      "medians": {"pe": _median([r["pe"] for r in rows]), "roe_pct": _median([r["roe_pct"] for r in rows]),
                                  "return_1m_pct": _median([r["return_1m_pct"] for r in rows]), "return_1y_pct": _median([r["return_1y_pct"] for r in rows]),
                                  "score": _median([r["score"] for r in rows]), "risk_score": _median([r["risk_score"] for r in rows])},
                      "stocks": rows, "missing": missing,
                      "note": "Quick scores use prices, Yahoo company data and SMC. Open a stock for the full 5-year and ownership analysis."})
    return cache.get_or_compute(key, TTL["report"], build, force=force)


def market_overview(scope="NIFTY50", force=False) -> dict:
    scope = (scope or "NIFTY50").upper()
    key = f"overview:v2:{scope}"

    def build():
        mem = universe.members(scope)
        rows, missing = snapshots([m["symbol"] for m in mem])
        idx_raw = yahoo.batch_history(list(INDEX_TICKERS.values()), "1y") if DATA_PROVIDER != "paid_api" else {}
        indices = []
        for name, tk in INDEX_TICKERS.items():
            df = idx_raw.get(tk.upper())
            if df is None or len(df) < 2:
                continue
            c = df["Close"]
            indices.append({"name": name, "last": round(float(c.iloc[-1]), 2), "chg_1d_pct": _ret1(df),
                            "return_1w_pct": round((float(c.iloc[-1]) / float(c.iloc[-6]) - 1) * 100, 2) if len(c) > 6 else None,
                            "return_1m_pct": round((float(c.iloc[-1]) / float(c.iloc[-22]) - 1) * 100, 2) if len(c) > 22 else None,
                            "return_1y_pct": round((float(c.iloc[-1]) / float(c.iloc[0]) - 1) * 100, 2)})
        sectors = {}
        for r in rows:
            sectors.setdefault(r["sector"] or "Other", []).append(r)
        sec_rows = sorted([{"sector": s, "stocks": len(v), "chg_1d_pct": _median([x["chg_1d_pct"] for x in v]),
                            "return_1m_pct": _median([x["return_1m_pct"] for x in v]), "return_3m_pct": _median([x["return_3m_pct"] for x in v]),
                            "return_1y_pct": _median([x["return_1y_pct"] for x in v]), "score": _median([x["score"] for x in v]),
                            "risk_score": _median([x["risk_score"] for x in v]),
                            "above_sma200_pct": round(100 * sum(1 for x in v if x.get("above_sma200")) / len(v), 1)} for s, v in sectors.items()],
                          key=lambda x: -(x["return_1m_pct"] if x["return_1m_pct"] is not None else -999))
        flows, e = _safe(nse.fii_dii_flows) if NSE_ENABLED else (None, "NSE off")
        ranked = sorted([r for r in rows if r["score"] is not None], key=lambda r: -r["score"])
        risky = sorted(rows, key=lambda r: -(r["risk_score"] or 0))
        return clean({"scope": scope, "generated_at": now_ist(), "breadth": _breadth(rows), "indices": indices, "sectors": sec_rows,
                      "fii_dii": flows or [], "fii_dii_error": e, "top_ranked": ranked[:10], "highest_risk": risky[:10],
                      "gainers": sorted(rows, key=lambda r: -(r["chg_1d_pct"] or -99))[:5], "losers": sorted(rows, key=lambda r: (r["chg_1d_pct"] or 99))[:5],
                      "stocks": rows, "missing": missing, "universe": universe.summary()})
    return cache.get_or_compute(key, TTL["report"], build, force=force)


def financial_statements(symbol):
    sym = norm_symbol(symbol)
    annual, quarterly, src = statements(sym)
    rec = universe.lookup(sym) or {}
    out = fin_eng.analyze(annual, quarterly, rec.get("sector"))
    out.update({"symbol": sym, "source": src})
    return clean(out)


def ownership_report(symbol):
    sym = norm_symbol(symbol)
    rec = universe.lookup(sym) or {}
    out = ownership.analyze(ownership.collect(sym, rec.get("nse", not sym.isdigit())))
    out["symbol"] = sym
    return clean(out)


def smc_report(symbol, timeframe="daily"):
    sym = norm_symbol(symbol)
    df = history(sym, "2y")
    if timeframe == "weekly":
        df = df.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
        out = smc.analyze(df, 3, 2)
    else:
        out = smc.analyze(df.iloc[-300:])
    out.update({"symbol": sym, "timeframe": timeframe})
    return clean(out)


# ---------- ranking jobs ----------
_JOBS = {}
_JOBS_LOCK = threading.Lock()


def rank_now(symbols, deep=False, limit=30):
    syms = [norm_symbol(s) for s in symbols][:limit]
    if not deep:
        rows, missing = snapshots(syms)
    else:
        rows, missing = [], []
        futs = {_OUTER.submit(_safe, analyze_stock, s, "full", False): s for s in syms}
        for fu in as_completed(futs):
            rep, err = fu.result()
            if rep:
                rows.append(_deep_row(rep))
            else:
                missing.append(futs[fu])
    rows.sort(key=lambda r: -(r["score"] if r["score"] is not None else -1))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return clean({"generated_at": now_ist(), "deep": deep, "results": rows, "missing": missing})


def _deep_row(rep):
    a, t, f = rep["analysis"], rep.get("technical") or {}, rep.get("fundamentals") or {}
    fin = rep.get("financials") or {}
    own = rep.get("ownership") or {}
    return {"symbol": rep["symbol"], "name": rep["name"], "sector": rep.get("sector"), "price": t.get("latest_close"),
            "score": a["score"]["overall"], "label": a["score"]["label"], "raw_score": a["score"].get("raw"), "subscores": a["score"]["subscores"], "coverage_pct": a["score"]["coverage_pct"],
            "risk_score": a["risk"]["score"], "risk_grade": a["risk"]["grade"], "top_risk": a["risk"]["reasons"][0]["reason"] if a["risk"]["reasons"] else None,
            "revenue_cagr_pct": (fin.get("growth") or {}).get("revenue_cagr_pct"), "profit_cagr_pct": (fin.get("growth") or {}).get("net_income_cagr_pct"),
            "avg_roe_pct": (fin.get("summary") or {}).get("avg_roe_pct"), "promoter_pct": (own.get("promoter") or {}).get("latest_pct"),
            "pledge_pct": (own.get("pledge") or {}).get("pledged_pct_of_promoter"), "fii_pct": (own.get("institutions") or {}).get("fii_pct"),
            "dii_pct": (own.get("institutions") or {}).get("dii_pct"), "smc_bias": (rep.get("smc") or {}).get("bias"),
            "pe": (rep.get("quote") or {}).get("symbol_pe") or f.get("trailing_pe"), "market_cap_cr": f.get("market_cap_cr"),
            "return_1y_pct": t.get("return_1y_pct")}


def start_rank_job(scope="NIFTY50", sector=None, symbols=None, deep=True, limit=50):
    syms = [norm_symbol(s) for s in symbols] if symbols else [m["symbol"] for m in universe.members(scope, sector=sector, limit=limit)]
    syms = syms[:limit]
    jid = uuid.uuid4().hex[:10]
    job = {"id": jid, "status": "running", "total": len(syms), "done": 0, "results": [], "missing": [], "started": now_ist(),
           "scope": scope, "sector": sector, "deep": deep, "t0": time.time()}
    with _JOBS_LOCK:
        for k in [k for k, j in _JOBS.items() if time.time() - j["t0"] > 3600]:
            _JOBS.pop(k, None)
        _JOBS[jid] = job

    def run():
        try:
            if not deep:
                rows, missing = snapshots(syms)
                job["results"], job["missing"], job["done"] = rows, missing, len(syms)
            else:
                futs = {_OUTER.submit(_safe, analyze_stock, s, "full", False): s for s in syms}
                for fu in as_completed(futs):
                    rep, err = fu.result()
                    if rep:
                        job["results"].append(_deep_row(rep))
                    else:
                        job["missing"].append({"symbol": futs[fu], "error": err})
                    job["done"] += 1
            job["results"].sort(key=lambda r: -(r["score"] if r["score"] is not None else -1))
            for i, r in enumerate(job["results"], 1):
                r["rank"] = i
            job["status"] = "done"
        except Exception as exc:  # noqa: BLE001
            job["status"], job["error"] = "error", str(exc)[:300]
        job["took_sec"] = round(time.time() - job["t0"], 1)
    threading.Thread(target=run, daemon=True, name=f"rank-{jid}").start()
    return job_status(jid)


def job_status(jid):
    job = _JOBS.get(jid)
    if not job:
        return {"id": jid, "status": "unknown"}
    return clean({k: v for k, v in job.items() if k != "t0"})


def warm(scope="NIFTY50"):
    """Pre-load the universe and the overview of an index in the background (call once at start-up)."""
    def run():
        for fn in (lambda: universe.get_universe(), lambda: market_overview(scope)):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
    threading.Thread(target=run, daemon=True, name="stockmcp-warm").start()


_TICKER_BUSY = set()


def ticker(scope="NIFTY50", n=12):
    """Top-ranked stocks for a scrolling ticker, never blocking: returns the cached overview at once (and refreshes it in the
    background when stale); with nothing cached yet it starts the overview in the background and says 'building'."""
    scope = (scope or "NIFTY50").upper()
    key = f"overview:v2:{scope}"
    val, age = cache.peek(key)
    if val is None or age > TTL["report"]:
        if scope not in _TICKER_BUSY:
            _TICKER_BUSY.add(scope)

            def run():
                try:
                    market_overview(scope, force=val is not None)
                except Exception:  # noqa: BLE001
                    pass
                finally:
                    _TICKER_BUSY.discard(scope)
            threading.Thread(target=run, daemon=True, name=f"ticker-{scope}").start()
    if val is None:
        return {"scope": scope, "building": True, "items": []}
    sec = {s["sector"]: s.get("chg_1d_pct") for s in val.get("sectors") or []}
    items = [{"symbol": r["symbol"], "name": r.get("name"), "price": r.get("price"), "chg_1d_pct": r.get("chg_1d_pct"), "score": r.get("score"),
              "label": r.get("label"), "risk_grade": r.get("risk_grade"), "sector": r.get("sector"), "sector_chg_1d_pct": sec.get(r.get("sector")),
              "smc_bias": r.get("smc_bias")} for r in (val.get("top_ranked") or [])[:n]]
    return clean({"scope": scope, "building": False, "generated_at": val.get("generated_at"), "age_sec": round(age or 0), "items": items,
                  "breadth": val.get("breadth")})
