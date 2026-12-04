"""Stock ranking and risk reports.

Score (0-100) = weighted mix of six transparent sub-scores (weights of missing parts are spread over the parts that exist
and `coverage` says how much of the model had data), minus a risk penalty of 0.25 per risk point above 40 (shown as
`raw` and `risk_penalty`). Risk (0-100) is scored separately from leverage, pledge, earnings
quality, volatility, drawdown, liquidity and size. The written report is either AI-generated (Claude, when
ANTHROPIC_API_KEY is set) or a rule-based summary of the same numbers - the report says which.
This is research software, not investment advice.
"""
import hashlib
import json

from .. import cache
from ..config import AI_ENABLED, AI_MODEL, ANTHROPIC_API_KEY, TTL

WEIGHTS = {"quality": 0.25, "growth": 0.20, "valuation": 0.15, "ownership": 0.15, "momentum": 0.15, "smc": 0.10}


def _ok(x):
    return isinstance(x, (int, float)) and x == x


def lin(x, lo, hi):
    """Map x linearly: lo -> 0, hi -> 100 (works for falling scales when lo > hi)."""
    if not _ok(x):
        return None
    t = (x - lo) / (hi - lo)
    return max(0.0, min(100.0, t * 100))


def _avg(vals):
    v = [x for x in vals if _ok(x)]
    return round(sum(v) / len(v), 1) if v else None


def subscores(r: dict) -> dict:
    f = r.get("fundamentals") or {}
    fin = r.get("financials") or {}
    fs = fin.get("summary") or {}
    gr = fin.get("growth") or {}
    own = r.get("ownership") or {}
    tech = r.get("technical") or {}
    smc = r.get("smc") or {}
    q = r.get("quote") or {}
    fin_sector = fin.get("financial_sector")
    out = {}

    roe = fs.get("avg_roe_pct") if _ok(fs.get("avg_roe_pct")) else f.get("roe_percent")
    pio = (fin.get("piotroski") or {}).get("score")
    out["quality"] = _avg([lin(roe, 8, 25),
                           None if fin_sector else lin(fs.get("avg_roce_pct"), 8, 25),
                           None if fin_sector else lin(fs.get("latest_debt_to_equity") if _ok(fs.get("latest_debt_to_equity")) else f.get("debt_to_equity_ratio"), 2.0, 0.0),
                           (100 if fs.get("cfo_3y_gt_net_income_3y") else 25) if fs.get("cfo_3y_gt_net_income_3y") is not None else None,
                           lin(pio, 2, 8) if _ok(pio) else None,
                           lin(fs.get("avg_npm_pct") if _ok(fs.get("avg_npm_pct")) else f.get("profit_margin_percent"), 2, 20)])
    out["growth"] = _avg([lin(gr.get("revenue_cagr_pct") if _ok(gr.get("revenue_cagr_pct")) else f.get("revenue_growth_percent"), 0, 25),
                          lin(gr.get("net_income_cagr_pct") if _ok(gr.get("net_income_cagr_pct")) else f.get("earnings_growth_percent"), 0, 25),
                          lin(gr.get("eps_cagr_pct"), 0, 25),
                          lin(((fin.get("quarterly") or [{}])[-1] or {}).get("profit_yoy_pct"), -10, 30) if fin.get("quarterly") else None])
    pe = q.get("symbol_pe") if _ok(q.get("symbol_pe")) else f.get("trailing_pe")
    spe = q.get("sector_pe")
    if _ok(pe) and pe <= 0:
        val = 10.0
    else:
        val = _avg([lin(pe / spe, 2.0, 0.6) if _ok(pe) and _ok(spe) and spe > 0 else lin(pe, 60, 12),
                    lin(f.get("peg_ratio"), 3, 0.8) if _ok(f.get("peg_ratio")) and f["peg_ratio"] > 0 else None,
                    lin(f.get("price_to_book"), 12, 1.5) if not fin_sector else lin(f.get("price_to_book"), 5, 0.8)])
    out["valuation"] = val
    pr, pl, ins = own.get("promoter") or {}, own.get("pledge") or {}, own.get("institutions") or {}
    trend_pts = {"rising": 100, "stable": 60, "falling": 20}
    out["ownership"] = _avg([lin(pr.get("latest_pct"), 20, 60),
                             lin(pr.get("change_1y"), -3, 2) if _ok(pr.get("change_1y")) else None,
                             lin(pl.get("pledged_pct_of_promoter"), 30, 0) if _ok(pl.get("pledged_pct_of_promoter")) else None,
                             trend_pts.get(ins.get("fii_trend")), trend_pts.get(ins.get("dii_trend"))])
    rsi = tech.get("rsi14")
    out["momentum"] = _avg([(85 if tech.get("trend_vs_sma200") == "above" else 20) if tech.get("trend_vs_sma200") else None,
                            (75 if tech.get("trend_vs_sma50") == "above" else 30) if tech.get("trend_vs_sma50") else None,
                            lin(tech.get("return_6m_pct"), -20, 30), lin(tech.get("return_1y_pct"), -25, 40),
                            (90 if 50 <= rsi <= 70 else 60 if 40 <= rsi < 50 else 45 if rsi > 70 else 25) if _ok(rsi) else None,
                            lin(tech.get("from_52w_high_pct"), -40, 0)])
    out["smc"] = round((smc["bias_score"] + 100) / 2, 1) if smc.get("available") and _ok(smc.get("bias_score")) else None
    return {k: (round(v, 1) if _ok(v) else None) for k, v in out.items()}


def score(r: dict) -> dict:
    subs = subscores(r)
    have = {k: w for k, w in WEIGHTS.items() if subs.get(k) is not None}
    tot_w = sum(have.values())
    overall = round(sum(subs[k] * w for k, w in have.items()) / tot_w, 1) if tot_w else None
    coverage = round(tot_w * 100)
    return {"overall": overall, "label": _label(overall), "subscores": subs, "weights": WEIGHTS, "coverage_pct": coverage,
            "confidence": "high" if coverage >= 85 else "medium" if coverage >= 60 else "low"}


def _label(v):
    return None if v is None else "Strong" if v >= 75 else "Positive" if v >= 60 else "Neutral" if v >= 45 else "Weak" if v >= 30 else "Poor"


def risk_adjust(sc: dict, rk: dict) -> dict:
    """Score after the risk penalty: every risk point above 40 takes 0.25 off (risk 100 -> -15). Raw score kept as 'raw'."""
    raw = sc.get("overall")
    pen = round(max(0, (rk.get("score") or 0) - 40) * 0.25, 1)
    if raw is None:
        return dict(sc, raw=None, risk_penalty=pen)
    adj = round(max(0.0, raw - pen), 1)
    return dict(sc, raw=raw, risk_penalty=pen, overall=adj, label=_label(adj))


def risk(r: dict) -> dict:
    f = r.get("fundamentals") or {}
    fin = r.get("financials") or {}
    fs = fin.get("summary") or {}
    own = r.get("ownership") or {}
    tech = r.get("technical") or {}
    smc = r.get("smc") or {}
    pts, reasons = 0, []

    def add(p, why):
        nonlocal pts
        pts += p
        reasons.append({"points": p, "reason": why})

    if not fin.get("financial_sector"):
        de = fs.get("latest_debt_to_equity") if _ok(fs.get("latest_debt_to_equity")) else f.get("debt_to_equity_ratio")
        if _ok(de) and de > 2:
            add(25, f"Very high debt/equity {de}")
        elif _ok(de) and de > 1:
            add(15, f"High debt/equity {de}")
        ic = fs.get("latest_interest_coverage")
        if _ok(ic) and ic < 2:
            add(10, f"Interest coverage only {ic}x")
    pg = (own.get("pledge") or {}).get("pledged_pct_of_promoter")
    if _ok(pg) and pg >= 25:
        add(25, f"Promoter pledge {pg}% of promoter shares")
    elif _ok(pg) and pg > 0:
        add(10, f"Promoter pledge {pg}%")
    pc = (own.get("promoter") or {}).get("change_1y")
    if _ok(pc) and pc <= -2:
        add(10, f"Promoter stake down {abs(pc)} pts in a year")
    if fs.get("cfo_3y_gt_net_income_3y") is False:
        add(10, "Cash flow below reported profit (3 years)")
    if any("Net loss" in x for x in fin.get("red_flags") or []):
        add(15, "Net loss in recent years")
    if any("Free cash flow negative" in x for x in fin.get("red_flags") or []):
        add(8, "Negative free cash flow in most years")
    vol = tech.get("volatility_annual_pct")
    if _ok(vol) and vol > 60:
        add(15, f"Very volatile ({vol}% a year)")
    elif _ok(vol) and vol > 40:
        add(8, f"Volatile ({vol}% a year)")
    dd = tech.get("max_drawdown_1y_pct")
    if _ok(dd) and dd < -35:
        add(10, f"Fell {abs(dd)}% from its peak within a year")
    liq = tech.get("avg_traded_value_cr")
    if _ok(liq) and liq < 5:
        add(10, f"Thin liquidity (Rs {liq} cr traded a day)")
    mc = f.get("market_cap_cr")
    if _ok(mc) and mc < 2000:
        add(8, f"Small company (market cap Rs {int(mc)} cr)")
    if tech.get("trend_vs_sma200") == "below":
        add(5, "Price below its 200-day average")
    if smc.get("bias") == "bearish":
        add(5, "SMC structure bearish")
    pts = min(100, pts)
    grade = "Low" if pts < 20 else "Moderate" if pts < 40 else "High" if pts < 60 else "Very high"
    return {"score": pts, "grade": grade, "reasons": sorted(reasons, key=lambda x: -x["points"])}


def rule_narrative(r: dict, sc: dict, rk: dict) -> str:
    name = (r.get("fundamentals") or {}).get("company_name") or r.get("symbol")
    fin, own, smc, tech = r.get("financials") or {}, r.get("ownership") or {}, r.get("smc") or {}, r.get("technical") or {}
    subs = sc["subscores"]
    best = [k for k, v in sorted(subs.items(), key=lambda kv: -(kv[1] or -1)) if v is not None][:2]
    worst = [k for k, v in sorted(subs.items(), key=lambda kv: (kv[1] if kv[1] is not None else 999)) if v is not None][:2]
    p = []
    if sc["overall"] is not None:
        pen = f" after a {sc['risk_penalty']}-point risk penalty (raw {sc['raw']})" if sc.get("risk_penalty") else ""
        p.append(f"{name} scores {sc['overall']}/100 ({sc['label']}){pen} with {sc['confidence']} confidence ({sc['coverage_pct']}% of the model had data). "
                 f"Strongest areas: {', '.join(best)}; weakest: {', '.join(worst)}. Risk is {rk['grade'].lower()} ({rk['score']}/100).")
    g = fin.get("growth") or {}
    s = fin.get("summary") or {}
    if fin.get("available"):
        bits = []
        if _ok(g.get("revenue_cagr_pct")):
            bits.append(f"revenue grew {g['revenue_cagr_pct']}% a year")
        if _ok(g.get("net_income_cagr_pct")):
            bits.append(f"profit {g['net_income_cagr_pct']}% a year")
        if _ok(s.get("avg_roe_pct")):
            bits.append(f"average ROE {s['avg_roe_pct']}%")
        if bits:
            p.append(f"Over {fin.get('years_label')}: " + ", ".join(bits) + ".")
    pr, pl, ins = own.get("promoter") or {}, own.get("pledge") or {}, own.get("institutions") or {}
    if own.get("available"):
        t = []
        if _ok(pr.get("latest_pct")):
            t.append(f"promoters hold {pr['latest_pct']}% ({pr.get('trend')})")
        if _ok(pl.get("pledged_pct_of_promoter")):
            t.append("no pledge" if pl["pledged_pct_of_promoter"] == 0 else f"{pl['pledged_pct_of_promoter']}% of promoter shares pledged")
        if ins.get("signal"):
            t.append(ins["signal"][0].lower() + ins["signal"][1:])
        if t:
            p.append("Ownership: " + "; ".join(t) + ".")
    if smc.get("available"):
        p.append(f"SMC view is {smc['bias']} (score {smc['bias_score']}): " + "; ".join(smc["summary"][:4]) + ".")
    if tech:
        p.append(f"Price {tech.get('latest_close')} is {tech.get('trend_vs_sma200') or 'n/a'} the 200-day average, RSI {tech.get('rsi14')}, "
                 f"1-year return {tech.get('return_1y_pct')}%.")
    flags = (fin.get("red_flags") or [])[:3] + (own.get("red_flags") or [])[:2]
    if flags:
        p.append("Watch: " + "; ".join(flags) + ".")
    return "\n\n".join(p)


def ai_narrative(r: dict, sc: dict, rk: dict) -> str | None:
    """Short analyst-style write-up by Claude from the computed numbers only. None when AI is off or the call fails."""
    if not AI_ENABLED:
        return None
    compact = {"symbol": r.get("symbol"), "name": (r.get("fundamentals") or {}).get("company_name"), "sector": r.get("sector"),
               "score": sc, "risk": rk, "technical": r.get("technical"),
               "financials": {k: (r.get("financials") or {}).get(k) for k in ("years_label", "growth", "summary", "piotroski", "red_flags", "positives")},
               "ownership": {k: (r.get("ownership") or {}).get(k) for k in ("promoter", "pledge", "institutions", "red_flags", "positives")},
               "smc": {k: (r.get("smc") or {}).get(k) for k in ("bias", "bias_score", "summary", "premium_discount")},
               "valuation": {"pe": (r.get("quote") or {}).get("symbol_pe") or (r.get("fundamentals") or {}).get("trailing_pe"),
                             "sector_pe": (r.get("quote") or {}).get("sector_pe")}}
    key = "ai:" + hashlib.sha1(json.dumps(compact, sort_keys=True, default=str).encode()).hexdigest()

    def call():
        import requests
        prompt = ("You are an equity research assistant for Indian stocks. Using ONLY the JSON below, write a concise report "
                  "(160-230 words) with these headings: Summary, Strengths, Risks, Key levels (from the SMC data), What would change the view. "
                  "Quote numbers exactly as given, say when data is missing, never invent figures, and do not give buy/sell advice.\n\n"
                  + json.dumps(compact, default=str)[:12000])
        resp = requests.post("https://api.anthropic.com/v1/messages", timeout=40,
                             headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                             json={"model": AI_MODEL, "max_tokens": 700, "messages": [{"role": "user", "content": prompt}]})
        resp.raise_for_status()
        return "".join(b.get("text", "") for b in resp.json().get("content", []) if b.get("type") == "text").strip()
    try:
        return cache.get_or_compute(key, TTL["narrative"], call, stale_ok=False) or None
    except Exception:  # noqa: BLE001 - fall back to the rule-based summary
        return None


def report(r: dict, use_ai=True) -> dict:
    rk = risk(r)
    sc = risk_adjust(score(r), rk)
    text = ai_narrative(r, sc, rk) if use_ai else None
    return {"score": sc, "risk": rk, "narrative": text or rule_narrative(r, sc, rk),
            "narrative_source": f"AI (Claude {AI_MODEL}) from the computed data" if text else "Rule-based summary of the computed data",
            "disclaimer": "Research aid only - not investment advice. Verify with audited filings and exchange data before acting."}
