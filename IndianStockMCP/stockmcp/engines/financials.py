"""Five-year financial statement analysis.

Input: canonical annual (and quarterly) statements - from Yahoo (usually 4-5 fiscal years) or a paid provider (more years).
The report always says how many years were really available; growth rates are labelled with that span (e.g. "4Y CAGR")
and are never stretched or guessed.
"""
import math

# canonical field -> Yahoo line items tried in order
_Y_INCOME = {
    "revenue": ["Total Revenue", "Operating Revenue", "Revenue"],
    "operating_income": ["Operating Income", "EBIT"],
    "ebit": ["EBIT", "Operating Income"],
    "ebitda": ["EBITDA", "Normalized EBITDA"],
    "net_income": ["Net Income", "Net Income Common Stockholders", "Net Income From Continuing Operation Net Minority Interest"],
    "eps": ["Diluted EPS", "Basic EPS"],
    "interest_expense": ["Interest Expense", "Interest Expense Non Operating"],
    "pretax_income": ["Pretax Income"],
    "tax": ["Tax Provision"],
    "gross_profit": ["Gross Profit"],
    "net_interest_income": ["Net Interest Income"],
}
_Y_BALANCE = {
    "total_assets": ["Total Assets"],
    "total_equity": ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"],
    "total_debt": ["Total Debt"],
    "cash": ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"],
    "current_assets": ["Current Assets"],
    "current_liabilities": ["Current Liabilities"],
    "receivables": ["Accounts Receivable", "Receivables"],
    "inventory": ["Inventory"],
    "shares": ["Ordinary Shares Number", "Share Issued"],
    "long_term_debt": ["Long Term Debt"],
}
_Y_CASH = {
    "cfo": ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"],
    "capex": ["Capital Expenditure"],
    "fcf": ["Free Cash Flow"],
    "dividends_paid": ["Cash Dividends Paid", "Common Stock Dividend Paid"],
}

CRORE = 1e7


def _pick(row, names):
    for n in names:
        if n in row and row[n] is not None:
            return row[n]
    return None


def canonical_from_yahoo(stm: dict, kind="annual") -> list:
    """Yahoo statements -> [{period_end, revenue, ...}] oldest first (only periods with revenue or net income)."""
    part = (stm or {}).get(kind) or {}
    inc, bal, cf = part.get("income") or {}, part.get("balance") or {}, part.get("cashflow") or {}
    periods = sorted(set(inc) | set(bal) | set(cf))
    out = []
    for p in periods:
        rec = {"period_end": p}
        for f, names in _Y_INCOME.items():
            rec[f] = _pick(inc.get(p, {}), names)
        for f, names in _Y_BALANCE.items():
            rec[f] = _pick(bal.get(p, {}), names)
        for f, names in _Y_CASH.items():
            rec[f] = _pick(cf.get(p, {}), names)
        if rec.get("fcf") is None and rec.get("cfo") is not None and rec.get("capex") is not None:
            rec["fcf"] = rec["cfo"] + rec["capex"]  # Yahoo capex is negative
        if rec.get("interest_expense") is not None:
            rec["interest_expense"] = abs(rec["interest_expense"])
        if rec.get("revenue") is None and rec.get("net_income") is None:
            continue
        out.append(rec)
    return out


def fy_label(period_end: str) -> str:
    y, m = int(period_end[:4]), int(period_end[5:7])
    return f"FY{(y if m <= 3 else y + 1) % 100:02d}" if m != 12 else f"CY{y % 100:02d}"


def _ok(x):
    return isinstance(x, (int, float)) and not (isinstance(x, float) and (math.isnan(x) or math.isinf(x)))


def _div(a, b):
    return a / b if _ok(a) and _ok(b) and b != 0 else None


def cagr(first, last, years):
    if not (_ok(first) and _ok(last)) or years <= 0 or first <= 0 or last <= 0:
        return None
    return round(((last / first) ** (1 / years) - 1) * 100, 2)


def _pct(x, nd=2):
    return round(x * 100, nd) if _ok(x) else None


def _r(x, nd=2):
    return round(x, nd) if _ok(x) else None


def _cr(x):
    return round(x / CRORE, 2) if _ok(x) else None


def analyze(annual: list, quarterly: list | None = None, sector: str | None = None) -> dict:
    annual = [r for r in (annual or []) if r.get("period_end")][-10:]
    if not annual:
        return {"available": False, "years": 0, "note": "No annual statements available from the data source."}
    fin_sector = bool(sector) and any(k in sector.lower() for k in ("financial", "bank", "insurance", "nbfc"))
    if not fin_sector:  # banks: no current assets / inventory, interest income instead of sales
        fin_sector = all(r.get("current_assets") is None for r in annual) and any(r.get("net_interest_income") for r in annual)
    last5 = annual[-5:]
    years = []
    prev = None
    for r in last5:
        eq, peq = r.get("total_equity"), (prev or {}).get("total_equity")
        avg_eq = (eq + peq) / 2 if _ok(eq) and _ok(peq) else eq
        cap_emp = (eq or 0) + (r.get("total_debt") or 0) if _ok(eq) else None
        rev = r.get("revenue")
        y = {
            "fy": fy_label(r["period_end"]), "period_end": r["period_end"],
            "revenue_cr": _cr(rev), "ebitda_cr": _cr(r.get("ebitda")), "operating_income_cr": _cr(r.get("operating_income")),
            "net_income_cr": _cr(r.get("net_income")), "eps": _r(r.get("eps")),
            "cfo_cr": _cr(r.get("cfo")), "fcf_cr": _cr(r.get("fcf")), "capex_cr": _cr(abs(r["capex"]) if _ok(r.get("capex")) else None),
            "total_debt_cr": _cr(r.get("total_debt")), "cash_cr": _cr(r.get("cash")), "equity_cr": _cr(eq),
            "opm_pct": _pct(_div(r.get("operating_income"), rev)), "npm_pct": _pct(_div(r.get("net_income"), rev)),
            "roe_pct": _pct(_div(r.get("net_income"), avg_eq)),
            "roce_pct": None if fin_sector else _pct(_div(r.get("ebit"), cap_emp)),
            "debt_to_equity": None if fin_sector else _r(_div(r.get("total_debt"), eq)),
            "interest_coverage": None if fin_sector else _r(_div(r.get("ebit"), r.get("interest_expense")), 1),
            "current_ratio": _r(_div(r.get("current_assets"), r.get("current_liabilities"))),
            "cfo_to_pat": _r(_div(r.get("cfo"), r.get("net_income"))),
            "receivable_days": _r(_div(r.get("receivables"), rev) * 365 if _div(r.get("receivables"), rev) is not None else None, 0),
            "inventory_days": _r(_div(r.get("inventory"), rev) * 365 if _div(r.get("inventory"), rev) is not None else None, 0),
            "asset_turnover": _r(_div(rev, r.get("total_assets"))),
        }
        years.append(y)
        prev = r
    n = len(last5) - 1
    first, last = last5[0], last5[-1]
    growth = {"span_years": n,
              "label": f"{n}Y" if n > 0 else "-",
              "revenue_cagr_pct": cagr(first.get("revenue"), last.get("revenue"), n),
              "net_income_cagr_pct": cagr(first.get("net_income"), last.get("net_income"), n),
              "eps_cagr_pct": cagr(first.get("eps"), last.get("eps"), n),
              "cfo_cagr_pct": cagr(first.get("cfo"), last.get("cfo"), n),
              "book_value_cagr_pct": cagr(first.get("total_equity"), last.get("total_equity"), n)}
    yoy_rev = [_pct(_div(b.get("revenue"), a.get("revenue")) - 1) if _div(b.get("revenue"), a.get("revenue")) else None for a, b in zip(last5, last5[1:])]
    yoy_np = [_pct(_div(b.get("net_income"), a.get("net_income")) - 1) if _div(b.get("net_income"), a.get("net_income")) and (a.get("net_income") or 0) > 0 else None
              for a, b in zip(last5, last5[1:])]
    growth["revenue_growth_years"] = sum(1 for x in yoy_rev if x is not None and x > 0)
    growth["profit_growth_years"] = sum(1 for x in yoy_np if x is not None and x > 0)
    growth["yoy_revenue_pct"] = yoy_rev
    growth["yoy_profit_pct"] = yoy_np

    last3 = last5[-3:]
    cfo3 = sum(r["cfo"] for r in last3 if _ok(r.get("cfo"))) if all(_ok(r.get("cfo")) for r in last3) else None
    np3 = sum(r["net_income"] for r in last3 if _ok(r.get("net_income"))) if all(_ok(r.get("net_income")) for r in last3) else None
    avg = lambda k: _r(sum(y[k] for y in years if _ok(y[k])) / max(1, sum(1 for y in years if _ok(y[k])))) if any(_ok(y[k]) for y in years) else None  # noqa: E731
    summary = {
        "avg_roe_pct": avg("roe_pct"), "avg_roce_pct": avg("roce_pct"), "avg_opm_pct": avg("opm_pct"), "avg_npm_pct": avg("npm_pct"),
        "latest_debt_to_equity": years[-1]["debt_to_equity"], "latest_interest_coverage": years[-1]["interest_coverage"],
        "cfo_3y_cr": _cr(cfo3), "net_income_3y_cr": _cr(np3),
        "cfo_3y_gt_net_income_3y": (cfo3 > np3) if _ok(cfo3) and _ok(np3) else None,
        "fcf_positive_years": sum(1 for y in years if _ok(y["fcf_cr"]) and y["fcf_cr"] > 0),
        "dilution_pct": _pct(_div(last.get("shares"), first.get("shares")) - 1) if _div(last.get("shares"), first.get("shares")) else None,
    }
    flags, positives = _flags(years, growth, summary, fin_sector)
    return {"available": True, "years": len(last5), "years_label": f"{len(last5)} fiscal years ({years[0]['fy']}-{years[-1]['fy']})",
            "financial_sector": fin_sector, "annual": years, "growth": growth, "summary": summary,
            "piotroski": piotroski(last5) if not fin_sector else None,
            "quarterly": _quarterly(quarterly or []), "red_flags": flags, "positives": positives,
            "note": None if len(last5) >= 5 else f"Only {len(last5)} fiscal years were available from the source; growth is measured over {n} years."}


def _flags(years, growth, s, fin):
    flags, pos = [], []
    opm = [y["opm_pct"] for y in years if _ok(y["opm_pct"])]
    if len(opm) >= 3 and opm[-1] < opm[0] - 3:
        flags.append(f"Operating margin fell from {opm[0]}% to {opm[-1]}%")
    if s["cfo_3y_gt_net_income_3y"] is False:
        flags.append("3-year operating cash flow is below 3-year net profit (earnings quality)")
    elif s["cfo_3y_gt_net_income_3y"]:
        pos.append("3-year operating cash flow exceeds 3-year net profit")
    if not fin:
        de = [y["debt_to_equity"] for y in years if _ok(y["debt_to_equity"])]
        if de and de[-1] > 1:
            flags.append(f"High debt/equity {de[-1]}")
        elif de and de[-1] < 0.3:
            pos.append(f"Low debt/equity {de[-1]}")
        if len(de) >= 3 and de[-1] > de[0] + 0.3:
            flags.append(f"Debt/equity rose from {de[0]} to {de[-1]}")
        ic = s["latest_interest_coverage"]
        if _ok(ic) and ic < 2:
            flags.append(f"Weak interest coverage {ic}x")
        rd = [y["receivable_days"] for y in years if _ok(y["receivable_days"])]
        if len(rd) >= 3 and rd[-1] > rd[0] * 1.3 and rd[-1] - rd[0] > 15:
            flags.append(f"Receivable days rose from {int(rd[0])} to {int(rd[-1])}")
        if s["fcf_positive_years"] <= 1 and sum(1 for y in years if _ok(y["fcf_cr"])) >= 3:
            flags.append("Free cash flow negative in most years")
    if _ok(s["dilution_pct"]) and s["dilution_pct"] > 10:
        flags.append(f"Share count grew {s['dilution_pct']}% (dilution)")
    neg = [y["fy"] for y in years if _ok(y["net_income_cr"]) and y["net_income_cr"] < 0]
    if neg:
        flags.append("Net loss in " + ", ".join(neg))
    if _ok(s["avg_roe_pct"]):
        (pos if s["avg_roe_pct"] >= 18 else flags if s["avg_roe_pct"] < 10 else []).append(f"Average ROE {s['avg_roe_pct']}%")
    rc = growth.get("revenue_cagr_pct")
    if _ok(rc):
        (pos if rc >= 15 else flags if rc < 3 else []).append(f"Revenue {growth['label']} CAGR {rc}%")
    pc = growth.get("net_income_cagr_pct")
    if _ok(pc):
        (pos if pc >= 15 else flags if pc < 0 else []).append(f"Profit {growth['label']} CAGR {pc}%")
    return flags, pos


def piotroski(annual):
    """Piotroski F-score (0-9) from the last two fiscal years. Missing inputs count as not passed and are listed."""
    if len(annual) < 2:
        return None
    a, b = annual[-2], annual[-1]
    tests, missing = {}, []

    def t(name, cond):
        if cond is None:
            missing.append(name)
            tests[name] = None
        else:
            tests[name] = bool(cond)

    roa_b, roa_a = _div(b.get("net_income"), b.get("total_assets")), _div(a.get("net_income"), a.get("total_assets"))
    t("positive_net_income", (b["net_income"] > 0) if _ok(b.get("net_income")) else None)
    t("positive_cfo", (b["cfo"] > 0) if _ok(b.get("cfo")) else None)
    t("roa_improving", (roa_b > roa_a) if roa_b is not None and roa_a is not None else None)
    t("cfo_above_net_income", (b["cfo"] > b["net_income"]) if _ok(b.get("cfo")) and _ok(b.get("net_income")) else None)
    lev_b, lev_a = _div(b.get("long_term_debt") if _ok(b.get("long_term_debt")) else b.get("total_debt"), b.get("total_assets")), \
        _div(a.get("long_term_debt") if _ok(a.get("long_term_debt")) else a.get("total_debt"), a.get("total_assets"))
    t("leverage_falling", (lev_b <= lev_a) if lev_b is not None and lev_a is not None else None)
    cr_b, cr_a = _div(b.get("current_assets"), b.get("current_liabilities")), _div(a.get("current_assets"), a.get("current_liabilities"))
    t("current_ratio_improving", (cr_b > cr_a) if cr_b is not None and cr_a is not None else None)
    t("no_dilution", (b["shares"] <= a["shares"] * 1.005) if _ok(b.get("shares")) and _ok(a.get("shares")) else None)
    gm_b, gm_a = _div(b.get("gross_profit") or b.get("operating_income"), b.get("revenue")), _div(a.get("gross_profit") or a.get("operating_income"), a.get("revenue"))
    t("margin_improving", (gm_b > gm_a) if gm_b is not None and gm_a is not None else None)
    at_b, at_a = _div(b.get("revenue"), b.get("total_assets")), _div(a.get("revenue"), a.get("total_assets"))
    t("asset_turnover_improving", (at_b > at_a) if at_b is not None and at_a is not None else None)
    score = sum(1 for v in tests.values() if v)
    return {"score": score, "of": 9, "tests": tests, "missing": missing,
            "label": "strong" if score >= 7 else "average" if score >= 4 else "weak"}


def _quarterly(q):
    q = [r for r in q if r.get("period_end")][-8:]
    out = []
    for i, r in enumerate(q):
        ly = next((x for x in q if x["period_end"][:4] == str(int(r["period_end"][:4]) - 1) and x["period_end"][5:7] == r["period_end"][5:7]), None)
        out.append({"period_end": r["period_end"], "revenue_cr": _cr(r.get("revenue")), "net_income_cr": _cr(r.get("net_income")),
                    "opm_pct": _pct(_div(r.get("operating_income"), r.get("revenue"))),
                    "revenue_yoy_pct": _pct(_div(r.get("revenue"), (ly or {}).get("revenue")) - 1) if ly and _div(r.get("revenue"), ly.get("revenue")) else None,
                    "profit_yoy_pct": _pct(_div(r.get("net_income"), (ly or {}).get("net_income")) - 1) if ly and (ly.get("net_income") or 0) > 0 and _ok(r.get("net_income")) else None})
    return out
