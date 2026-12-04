def _ok(x):
    return isinstance(x, (int, float))


def passes_user_quality_rules(f: dict, fin: dict | None = None, own: dict | None = None) -> dict:
    """The eight quality filters. Uses the multi-year financial analysis and ownership data when supplied.
    Unknown criteria are NOT passes."""
    fin, own = fin or {}, own or {}
    g, s = fin.get("growth") or {}, fin.get("summary") or {}
    roe = s.get("avg_roe_pct") if _ok(s.get("avg_roe_pct")) else (f.get("roe") * 100 if _ok(f.get("roe")) else None)
    de = s.get("latest_debt_to_equity") if _ok(s.get("latest_debt_to_equity")) else f.get("debt_to_equity_ratio")
    if de is None and _ok(f.get("debt_to_equity")):
        de = f["debt_to_equity"] / 100
    pledge = (own.get("pledge") or {}).get("pledged_pct_of_promoter")
    mcap = f.get("market_cap")
    checks = {
        "sales_growth_5y_gt_15_percent": (g["revenue_cagr_pct"] > 15) if _ok(g.get("revenue_cagr_pct")) else None,
        "profit_growth_5y_gt_15_percent": (g["net_income_cagr_pct"] > 15) if _ok(g.get("net_income_cagr_pct")) else None,
        "eps_growth_5y_gt_18_percent": (g["eps_cagr_pct"] > 18) if _ok(g.get("eps_cagr_pct")) else None,
        "roe_gt_20_percent": (roe > 20) if _ok(roe) else None,
        "debt_to_equity_lt_0_3": (de < 0.3) if _ok(de) else None,
        "promoter_pledge_zero": (pledge == 0) if _ok(pledge) else None,
        "operating_cash_flow_3y_gt_net_profit": s.get("cfo_3y_gt_net_income_3y"),
        "market_cap_gt_5000_crore": (mcap > 50_000_000_000) if _ok(mcap) else None,
    }
    known = [v for v in checks.values() if v is not None]
    return {
        "checks": checks,
        "growth_span_years": g.get("span_years"),
        "verified_pass": bool(known) and len(known) == len(checks) and all(known),
        "known_checks_passed": sum(v is True for v in known),
        "known_checks": len(known),
        "missing_checks": [k for k, v in checks.items() if v is None],
        "note": "A stock is a full match only when every criterion is verified. Missing data is not a pass."
                + (f" Growth measured over {g.get('span_years')} years (source coverage)." if g.get("span_years") and g.get("span_years") < 5 else ""),
    }
