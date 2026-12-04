"""Promoter holding, promoter pledge and institutional (FII / DII) holding analysis.

Sources, in order: a paid provider (if configured) -> NSE shareholding filings (promoter/public every quarter; FII/DII/MF
split from each quarter's XBRL file) + NSE pledge disclosures -> Yahoo aggregate holders (insiders / institutions) as a
last resort. Every number keeps its source; nothing missing is filled in.
"""
from concurrent.futures import ThreadPoolExecutor

from ..config import DATA_PROVIDER, NSE_ENABLED
from ..providers import nse, paid_api, yahoo


def _ok(x):
    return isinstance(x, (int, float))


def collect(symbol, nse_listed=True, quarters=8) -> dict:
    """Raw quarterly shareholding + pledge rows (newest first) with their sources."""
    sym = symbol.upper()
    out = {"quarters": [], "pledge": [], "sources": [], "errors": []}
    if DATA_PROVIDER == "paid_api":
        try:
            d = paid_api.get_shareholding(sym)
            out["quarters"] = sorted(d.get("quarters") or [], key=lambda r: str(r.get("date")), reverse=True)[:quarters]
            out["pledge"] = d.get("pledge") or []
            out["sources"].append("paid provider")
            return out
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"paid provider: {exc}"[:200])
    if NSE_ENABLED and nse_listed:
        with ThreadPoolExecutor(max_workers=2) as ex:
            f_m, f_p = ex.submit(nse.shareholding_master, sym), ex.submit(nse.pledge, sym)
            try:
                master = f_m.result()[:quarters]
            except Exception as exc:  # noqa: BLE001
                master = []
                out["errors"].append(f"NSE shareholding: {exc}"[:200])
            try:
                out["pledge"] = f_p.result()[:quarters]
                if out["pledge"]:
                    out["sources"].append("NSE pledge disclosures (SAST)")
            except Exception as exc:  # noqa: BLE001
                out["errors"].append(f"NSE pledge: {exc}"[:200])
        if master:
            out["sources"].append("NSE shareholding pattern filings")
            details = {}
            with ThreadPoolExecutor(max_workers=4) as ex:
                futs = {i: ex.submit(nse.shp_details, r.get("xbrl")) for i, r in enumerate(master[:quarters]) if r.get("xbrl")}
                for i, f in futs.items():
                    try:
                        details[i] = f.result()
                    except Exception:  # noqa: BLE001
                        details[i] = {}
            if any(details.values()):
                out["sources"].append("NSE shareholding XBRL (FII / DII split)")
            for i, r in enumerate(master):
                d = details.get(i) or {}
                out["quarters"].append({"date": r.get("date"), "promoter": r.get("promoter") if _ok(r.get("promoter")) else d.get("promoter"),
                                        "public": r.get("public") if _ok(r.get("public")) else d.get("public"),
                                        "fii": d.get("fii"), "dii": d.get("dii"), "mutual_funds": d.get("mutual_funds"),
                                        "insurance": d.get("insurance"), "retail": d.get("retail")})
    if not out["quarters"]:
        try:
            h = yahoo.get_holders(sym)
            ins, inst = h.get("insidersPercentHeld"), h.get("institutionsPercentHeld")
            if _ok(ins) or _ok(inst):
                out["quarters"].append({"date": "latest", "promoter": round(ins * 100, 2) if _ok(ins) else None, "public": None,
                                        "fii": None, "dii": None, "institutions_total": round(inst * 100, 2) if _ok(inst) else None})
                out["sources"].append("Yahoo Finance holders (insiders = promoter proxy, institutions = FII+DII)")
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"Yahoo holders: {exc}"[:200])
    return out


def _chg(rows, key, back):
    vals = [r.get(key) for r in rows]
    if len(vals) > back and _ok(vals[0]) and _ok(vals[back]):
        return round(vals[0] - vals[back], 2)
    return None


def _trend(c):
    if c is None:
        return "unknown"
    return "rising" if c >= 0.5 else "falling" if c <= -0.5 else "stable"


def analyze(raw: dict) -> dict:
    q = raw.get("quarters") or []
    pl = raw.get("pledge") or []
    latest = q[0] if q else {}
    promoter = {
        "latest_pct": latest.get("promoter"), "qoq_change": _chg(q, "promoter", 1), "change_1y": _chg(q, "promoter", 4),
        "trend": _trend(_chg(q, "promoter", 4) if _chg(q, "promoter", 4) is not None else _chg(q, "promoter", 1)),
    }
    lp = pl[0] if pl else {}
    pledge = {
        "pledged_pct_of_promoter": lp.get("pledged_pct_of_promoter"), "pledged_pct_of_total": lp.get("pledged_pct_of_total"),
        "as_of": lp.get("date"), "change": (round(lp["pledged_pct_of_promoter"] - pl[1]["pledged_pct_of_promoter"], 2)
                                            if len(pl) > 1 and _ok(lp.get("pledged_pct_of_promoter")) and _ok(pl[1].get("pledged_pct_of_promoter")) else None),
        "data_available": bool(pl),
    }
    if not pl and q and "NSE pledge disclosures (SAST)" not in raw.get("sources", []) and any("NSE pledge" in e for e in raw.get("errors", [])):
        pledge["note"] = "Pledge data could not be read from NSE."
    elif not pl and "NSE shareholding pattern filings" in raw.get("sources", []):
        pledge.update({"pledged_pct_of_promoter": 0.0, "note": "No pledge disclosure on NSE (treated as nil pledge)."})
    inst = {
        "fii_pct": latest.get("fii"), "dii_pct": latest.get("dii"), "mf_pct": latest.get("mutual_funds"), "insurance_pct": latest.get("insurance"),
        "institutions_total_pct": latest.get("institutions_total") if latest.get("institutions_total") is not None else
        (round(latest["fii"] + latest["dii"], 2) if _ok(latest.get("fii")) and _ok(latest.get("dii")) else None),
        "fii_qoq": _chg(q, "fii", 1), "fii_1y": _chg(q, "fii", 4), "dii_qoq": _chg(q, "dii", 1), "dii_1y": _chg(q, "dii", 4),
        "mf_1y": _chg(q, "mutual_funds", 4),
    }
    inst["fii_trend"] = _trend(inst["fii_1y"] if inst["fii_1y"] is not None else inst["fii_qoq"])
    inst["dii_trend"] = _trend(inst["dii_1y"] if inst["dii_1y"] is not None else inst["dii_qoq"])
    if inst["fii_trend"] == "rising" and inst["dii_trend"] == "rising":
        inst["signal"] = "Accumulation: both FII and DII raised holdings"
    elif inst["fii_trend"] == "falling" and inst["dii_trend"] == "falling":
        inst["signal"] = "Distribution: both FII and DII cut holdings"
    elif inst["fii_trend"] == "falling" and inst["dii_trend"] == "rising":
        inst["signal"] = "Rotation: DII buying what FII sold"
    elif inst["fii_trend"] == "rising" and inst["dii_trend"] == "falling":
        inst["signal"] = "Rotation: FII buying what DII sold"
    else:
        inst["signal"] = "No clear institutional trend" if inst["fii_pct"] is not None else "FII/DII split not available"

    flags, positives = [], []
    pp = promoter["latest_pct"]
    if _ok(pp):
        if pp < 30:
            flags.append(f"Low promoter holding {pp}%")
        elif pp >= 50:
            positives.append(f"Promoters hold {pp}%")
    if _ok(promoter["change_1y"]) and promoter["change_1y"] <= -2:
        flags.append(f"Promoters cut stake by {abs(promoter['change_1y'])} pts in a year")
    elif _ok(promoter["change_1y"]) and promoter["change_1y"] >= 1:
        positives.append(f"Promoters raised stake by {promoter['change_1y']} pts in a year")
    pg = pledge["pledged_pct_of_promoter"]
    if _ok(pg):
        if pg >= 25:
            flags.append(f"Severe promoter pledge: {pg}% of promoter shares")
        elif pg > 0:
            flags.append(f"Promoter pledge {pg}% of promoter shares")
        elif pledge["data_available"] or pledge.get("note", "").startswith("No pledge"):
            positives.append("No promoter pledge")
    if _ok(pledge["change"]) and pledge["change"] > 0:
        flags.append(f"Pledge increased by {pledge['change']} pts")
    if inst["signal"].startswith("Accumulation"):
        positives.append(inst["signal"])
    elif inst["signal"].startswith("Distribution"):
        flags.append(inst["signal"])
    return {"history": q, "promoter": promoter, "pledge": pledge, "institutions": inst, "red_flags": flags, "positives": positives,
            "sources": raw.get("sources", []), "errors": raw.get("errors", []),
            "available": bool(q)}
