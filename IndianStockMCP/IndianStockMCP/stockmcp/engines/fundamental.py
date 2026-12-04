def normalize_yahoo(info: dict) -> dict:
    """Normalize commonly available Yahoo fields; absent values remain None."""
    mapping = {
        "company_name": "longName", "sector": "sector", "industry": "industry", "market_cap": "marketCap",
        "current_price": "currentPrice", "trailing_pe": "trailingPE", "forward_pe": "forwardPE", "price_to_book": "priceToBook",
        "roe": "returnOnEquity", "debt_to_equity": "debtToEquity", "profit_margin": "profitMargins", "operating_margin": "operatingMargins",
        "revenue_growth": "revenueGrowth", "earnings_growth": "earningsGrowth", "free_cash_flow": "freeCashflow",
        "operating_cash_flow": "operatingCashflow", "eps": "trailingEps", "dividend_yield": "dividendYield", "beta": "beta",
        "book_value": "bookValue", "peg_ratio": "pegRatio", "ev_to_ebitda": "enterpriseToEbitda",
    }
    info = info or {}
    out = {key: info.get(source) for key, source in mapping.items()}
    if out.get("company_name") is None:
        out["company_name"] = info.get("shortName")
    for k in ("roe", "revenue_growth", "earnings_growth", "profit_margin", "operating_margin"):
        out[k + "_percent"] = round(out[k] * 100, 2) if isinstance(out[k], (int, float)) else None
    if isinstance(out.get("debt_to_equity"), (int, float)):
        out["debt_to_equity_ratio"] = round(out["debt_to_equity"] / 100, 2)  # Yahoo gives D/E in percent
    else:
        out["debt_to_equity_ratio"] = None
    out["market_cap_cr"] = round(out["market_cap"] / 1e7, 0) if isinstance(out.get("market_cap"), (int, float)) else None
    dy = out.get("dividend_yield")
    out["dividend_yield_percent"] = (round(dy, 2) if dy > 1 else round(dy * 100, 2)) if isinstance(dy, (int, float)) else None
    out["source"] = "Yahoo Finance (unofficial; field coverage varies)"
    return out


def risk_flags(f: dict) -> list:
    flags = []
    dte = f.get("debt_to_equity_ratio")
    roe = f.get("roe")
    if dte is None:
        flags.append("Debt/equity unavailable")
    elif dte > 1:
        flags.append(f"High debt/equity {dte}")
    if roe is None:
        flags.append("ROE unavailable")
    elif roe < 0.15:
        flags.append("ROE below 15%")
    if f.get("operating_cash_flow") is None:
        flags.append("Operating cash flow unavailable")
    if f.get("free_cash_flow") is not None and f["free_cash_flow"] < 0:
        flags.append("Negative free cash flow")
    return flags
