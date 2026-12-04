"""Indian Stock Research MCP server (read-only).

Run for desktop MCP clients (stdio):   python server.py
Run as an HTTP MCP endpoint:           python server.py --http --port 8765   (keep it local or behind authentication)
"""
import argparse
import re
import time

from fastmcp import FastMCP

from stockmcp import analyzer
from stockmcp.config import DATA_PROVIDER, REPORT_DIR, SCREENER_UNIVERSE
from stockmcp.engines import fundamental, technical, universe
from stockmcp.engines.screener import passes_user_quality_rules
from stockmcp.providers import paid_api
from stockmcp.reports import pdf

mcp = FastMCP(
    name="Indian Stock Research MCP",
    instructions=(
        "Read-only Indian equity research (NSE + BSE). Tools cover the automatic stock universe, five-year financial statements, "
        "promoter holding and pledge, FII/DII holding, Smart Money Concepts (structure, liquidity, order blocks, fair value gaps), "
        "stock ranking and risk reports, sector and market overviews, and PDF reports. Always state the data source and date. "
        "Never invent missing numbers - missing data is shown as unavailable and never passes a screen. "
        "Results are research aids, not predictions or personalised investment advice."
    ),
)


# ---------- universe ----------
@mcp.tool
def stock_universe(action: str = "summary", query: str = "", scope: str = "NIFTY500", sector: str = "", limit: int = 25, refresh: bool = False) -> dict:
    """Automatic NSE + BSE stock universe (rebuilt daily from the exchanges).
    action: 'summary' (counts and status) | 'search' (query = symbol, BSE code or company name) |
            'sectors' (sector list with counts within scope) | 'members' (stocks of scope, optionally one sector).
    scope: NIFTY50, NIFTY100, NIFTY200, NIFTY500, NIFTYMIDCAP150, NIFTYSMALLCAP250, NIFTYTOTALMARKET or ALL."""
    if refresh:
        universe.get_universe(force=True)
    if action == "search":
        return {"query": query, "results": universe.search(query, limit)}
    if action == "sectors":
        return {"scope": scope, "sectors": universe.sectors(None if scope.upper() == "ALL" else scope)}
    if action == "members":
        rows = universe.members(scope, sector=sector or None, limit=limit)
        return {"scope": scope, "sector": sector or None, "count": len(rows), "stocks": rows}
    return universe.summary()


# ---------- prices & technicals ----------
@mcp.tool
def stock_quote(symbol: str) -> dict:
    """Latest available daily price snapshot for an NSE symbol (e.g. RELIANCE) or BSE code (e.g. 500325)."""
    sym = analyzer.norm_symbol(symbol)
    if DATA_PROVIDER == "paid_api":
        return paid_api.get_quote(sym)
    df = analyzer.history(sym, "1mo")
    row = df.iloc[-1]
    return {"symbol": sym, "price": round(float(row["Close"]), 2), "open": round(float(row["Open"]), 2), "high": round(float(row["High"]), 2),
            "low": round(float(row["Low"]), 2), "volume": int(row["Volume"]), "date": str(df.index[-1].date()),
            "source": "Yahoo Finance daily data (delayed, not a live quote)"}


@mcp.tool
def stock_history(symbol: str, period: str = "1y") -> dict:
    """Daily OHLCV candles (last 250 rows). period: 3mo, 6mo, 1y, 2y, 5y."""
    sym = analyzer.norm_symbol(symbol)
    df = analyzer.history(sym, period)
    return {"symbol": sym, "source": DATA_PROVIDER, "rows": int(len(df)),
            "data": [{"date": str(i.date()), "open": round(float(r.Open), 2), "high": round(float(r.High), 2), "low": round(float(r.Low), 2),
                      "close": round(float(r.Close), 2), "volume": int(r.Volume)} for i, r in df.tail(250).iterrows()]}


@mcp.tool
def technical_analysis(symbol: str, period: str = "2y") -> dict:
    """RSI-14, SMA 20/50/200, EMA20, MACD, ATR, returns (1W-1Y), 52-week range, volatility, drawdown and liquidity."""
    sym = analyzer.norm_symbol(symbol)
    out = technical.analyze(analyzer.history(sym, period))
    out.update({"symbol": sym, "source": DATA_PROVIDER, "period": period})
    return analyzer.clean(out)


@mcp.tool
def support_resistance(symbol: str, period: str = "1y", window: int = 5) -> dict:
    """Historical swing support and resistance levels (estimates, not guarantees)."""
    sym = analyzer.norm_symbol(symbol)
    out = technical.support_resistance(analyzer.history(sym, period), window)
    out.update({"symbol": sym, "period": period})
    return out


# ---------- fundamentals ----------
@mcp.tool
def fundamental_analysis(symbol: str) -> dict:
    """Current company fundamentals (valuation, margins, ROE, debt) with basic risk flags."""
    sym = analyzer.norm_symbol(symbol)
    out = analyzer.fundamentals(sym)
    out["symbol"] = sym
    out["risk_flags"] = fundamental.risk_flags(out)
    return analyzer.clean(out)


@mcp.tool
def financial_statements_5y(symbol: str) -> dict:
    """Five-year financial statement analysis: revenue, EBITDA, profit, EPS, cash flow, debt per fiscal year; margins, ROE, ROCE,
    debt/equity, interest cover, CFO/PAT, working-capital days; CAGRs; 3-year CFO vs profit; Piotroski F-score; red flags.
    Says how many fiscal years the source really had."""
    return analyzer.financial_statements(symbol)


@mcp.tool
def promoter_pledge_analysis(symbol: str) -> dict:
    """Promoter holding (latest, quarter-on-quarter and 1-year change) and promoter pledge (% of promoter shares, % of total, trend)."""
    o = analyzer.ownership_report(symbol)
    return {"symbol": o["symbol"], "promoter": o.get("promoter"), "pledge": o.get("pledge"),
            "history": [{"date": h.get("date"), "promoter": h.get("promoter"), "public": h.get("public")} for h in o.get("history", [])],
            "red_flags": [x for x in o.get("red_flags", []) if "romoter" in x or "ledge" in x],
            "positives": [x for x in o.get("positives", []) if "romoter" in x or "ledge" in x], "sources": o.get("sources"), "errors": o.get("errors")}


@mcp.tool
def institutional_holding_analysis(symbol: str) -> dict:
    """FII / DII / mutual fund / insurance holding by quarter with trends and an accumulation / distribution signal."""
    o = analyzer.ownership_report(symbol)
    return {"symbol": o["symbol"], "institutions": o.get("institutions"),
            "history": [{k: h.get(k) for k in ("date", "fii", "dii", "mutual_funds", "insurance", "institutions_total")} for h in o.get("history", [])],
            "sources": o.get("sources"), "errors": o.get("errors")}


# ---------- SMC ----------
@mcp.tool
def smc_analysis(symbol: str, timeframe: str = "daily") -> dict:
    """Smart Money Concepts on daily or weekly candles: external/internal structure (BOS, CHoCH), order blocks (fresh / mitigated),
    fair value gaps (open / partly filled), buy-side and sell-side liquidity (equal highs/lows, PDH/PDL, PWH/PWL, PMH/PML, 52W),
    recent liquidity sweeps, premium / discount zone with OTE, a bias score (-100..100), flip (breaker) zones, order-block
    quality tags (displacement, SWEEP, FVG, FLIP) and the SMC Flip entry model: side, zone, entry, stop and targets."""
    return analyzer.smc_report(symbol, "weekly" if timeframe.lower().startswith("w") else "daily")


# ---------- reports, ranking ----------
@mcp.tool
def stock_report(symbol: str, depth: str = "full", use_ai: bool = True, refresh: bool = False) -> dict:
    """Complete analysis of one stock: technicals, SMC (daily + weekly), five-year financials, promoter / pledge / FII / DII,
    0-100 score with six sub-scores, 0-100 risk score with reasons, the 8-rule quality screen, and a written report
    (AI-written when ANTHROPIC_API_KEY is set, otherwise rule-based). depth='quick' skips statements and shareholding."""
    rep = analyzer.analyze_stock(symbol, depth=depth, use_ai=use_ai, force=refresh)
    rep = dict(rep)
    rep.pop("chart", None)  # large candle arrays are not useful to a language model
    return rep


@mcp.tool
def stock_risk_analysis(symbol: str) -> dict:
    """Risk report for one stock: risk score, grade and the reasons (leverage, pledge, earnings quality, volatility, liquidity...)."""
    rep = analyzer.analyze_stock(symbol, "full", use_ai=False)
    return {"symbol": rep["symbol"], "name": rep["name"], "risk": rep["analysis"]["risk"],
            "financial_red_flags": (rep.get("financials") or {}).get("red_flags"), "ownership_red_flags": (rep.get("ownership") or {}).get("red_flags"),
            "warning": "Verify against audited filings before investing."}


@mcp.tool
def rank_stocks(symbols: list[str] | None = None, scope: str = "NIFTY50", sector: str = "", deep: bool = False, limit: int = 25) -> dict:
    """Rank stocks by the 0-100 score (with risk). Give symbols, or a scope (index) and optional sector.
    deep=False: fast quick-score (prices + company data + SMC). deep=True: full 5-year + ownership analysis (slower; max 30)."""
    syms = symbols or [m["symbol"] for m in universe.members(scope, sector=sector or None, limit=limit)]
    return analyzer.rank_now(syms, deep=deep, limit=min(limit, 30 if deep else 200))


@mcp.tool
def sector_analysis(sector: str, scope: str = "NIFTY500", limit: int = 40) -> dict:
    """One sector: breadth, medians (P/E, ROE, returns, score, risk) and its stocks ranked by quick score."""
    return analyzer.analyze_sector(sector, scope, limit)


@mcp.tool
def market_overview(scope: str = "NIFTY50") -> dict:
    """Overall market view for an index universe: breadth, indices, sector table, FII/DII cash flows, top ranked and highest-risk stocks."""
    o = dict(analyzer.market_overview(scope))
    o.pop("stocks", None)
    return o


@mcp.tool
def generate_pdf_report(kind: str = "stock", symbol: str = "", sector: str = "", scope: str = "NIFTY50") -> dict:
    """Write a PDF report and return its file path. kind: 'stock' (needs symbol), 'sector' (needs sector) or 'overview' (scope)."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M")
    if kind == "stock":
        rep = analyzer.analyze_stock(symbol)
        data, name = pdf.stock_pdf(rep), f"stock_{rep['symbol']}_{stamp}.pdf"
    elif kind == "sector":
        data, name = pdf.sector_pdf(analyzer.analyze_sector(sector, scope)), f"sector_{re.sub(r'[^A-Za-z0-9]+', '_', sector)}_{stamp}.pdf"
    else:
        ov = analyzer.market_overview(scope)
        data, name = pdf.overview_pdf(ov), pdf.insight_filename(ov)
    path = REPORT_DIR / name
    path.write_bytes(data)
    return {"path": str(path), "bytes": len(data)}


# ---------- screener / compare ----------
@mcp.tool
def stock_screener(symbols: list[str] | None = None, scope: str = "", limit: int = 30) -> dict:
    """The eight quality rules (sales / profit / EPS growth, ROE, debt/equity, zero pledge, 3Y CFO > profit, market cap > Rs 5,000 cr)
    using five-year statements and NSE pledge data. Give symbols, or a scope such as NIFTY100."""
    syms = symbols or ([m["symbol"] for m in universe.members(scope, limit=limit)] if scope else SCREENER_UNIVERSE)
    results, errors = [], []
    for s in syms[:limit]:
        try:
            rep = analyzer.analyze_stock(s, "full", use_ai=False)
            results.append({"symbol": rep["symbol"], "name": rep["name"], **(rep.get("screen") or passes_user_quality_rules(rep.get("fundamentals") or {}))})
        except Exception as exc:  # noqa: BLE001
            errors.append({"symbol": str(s).upper(), "error": str(exc)[:200]})
    results.sort(key=lambda r: (-int(bool(r.get("verified_pass"))), -r.get("known_checks_passed", 0)))
    return {"criteria": {"sales_growth_5y_percent_gt": 15, "profit_growth_5y_percent_gt": 15, "eps_growth_5y_percent_gt": 18, "roe_percent_gt": 20,
                         "debt_to_equity_lt": 0.3, "promoter_pledge_percent_eq": 0, "operating_cash_flow_3y_gt_net_profit": True, "market_cap_inr_crore_gt": 5000},
            "results": results, "errors": errors}


@mcp.tool
def compare_stocks(symbols: list[str]) -> dict:
    """Side-by-side comparison of up to five stocks: score, risk, growth, returns, ownership and SMC bias."""
    if not symbols or len(symbols) > 5:
        raise ValueError("Provide between 1 and 5 symbols.")
    return analyzer.rank_now(symbols, deep=True, limit=5)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Indian Stock Research MCP")
    ap.add_argument("--http", action="store_true", help="serve over HTTP instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    if args.http:
        mcp.run(transport="http", host=args.host, port=args.port)
    else:
        mcp.run()
