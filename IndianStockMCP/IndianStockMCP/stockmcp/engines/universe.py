"""Automatic NSE + BSE stock universe.

Built from the NSE equity master (all NSE stocks), the BSE active scrip list (adds BSE-only stocks and BSE codes) and the
NSE index files (sector + index membership). Merged on ISIN, cached for a day and rebuilt automatically. If the exchanges
cannot be reached, the bundled NIFTY 50 list keeps search and the overview working.
"""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import cache
from ..config import TTL
from ..providers import bse, nse

SEED = Path(__file__).resolve().parent.parent / "data" / "seed_universe.json"
# Index files read for sector + membership (largest first gives the most sectors)
_INDEX_ORDER = ["NIFTYTOTALMARKET", "NIFTY500", "NIFTY200", "NIFTY100", "NIFTY50", "NIFTYNEXT50", "NIFTYMIDCAP150", "NIFTYSMALLCAP250", "NIFTYMICROCAP250"]
_lock = threading.Lock()


def _seed():
    try:
        data = json.loads(SEED.read_text(encoding="utf-8"))
        return [{**r, "isin": "", "nse": True, "bse_code": None, "series": "EQ", "indices": ["NIFTY50"], "sector": r.get("industry") or "Other"}
                for r in data.get("NIFTY50", [])]
    except Exception:  # noqa: BLE001
        return []


def _build():
    status = {"nse_equity": False, "bse": False, "indices": []}
    with ThreadPoolExecutor(max_workers=6) as ex:
        f_eq = ex.submit(nse.equity_list)
        f_bse = ex.submit(bse.scrip_list)
        f_idx = {name: ex.submit(nse.index_constituents, name) for name in _INDEX_ORDER}
        try:
            eq = f_eq.result()
            status["nse_equity"] = True
        except Exception as exc:  # noqa: BLE001
            eq, status["nse_equity_error"] = [], str(exc)[:200]
        try:
            bl = f_bse.result()
            status["bse"] = True
        except Exception as exc:  # noqa: BLE001
            bl, status["bse_error"] = [], str(exc)[:200]
        idx = {}
        for name, f in f_idx.items():
            try:
                idx[name] = f.result()
                status["indices"].append(name)
            except Exception:  # noqa: BLE001
                pass

    by_sym, by_isin = {}, {}

    def add(rec):
        by_sym[rec["symbol"]] = rec
        if rec.get("isin"):
            by_isin[rec["isin"]] = rec

    for r in eq:
        if r.get("series") not in ("EQ", "BE", "BZ", "SM", "ST", "SZ"):
            continue
        add({"symbol": r["symbol"], "name": r["name"], "isin": r["isin"], "series": r["series"], "nse": True, "bse_code": None,
             "sector": None, "industry": None, "indices": [], "mcap_cr": None})
    for name in _INDEX_ORDER:
        for r in idx.get(name, []):
            rec = by_sym.get(r["symbol"]) or by_isin.get(r.get("isin"))
            if rec is None:
                rec = {"symbol": r["symbol"], "name": r["name"], "isin": r.get("isin", ""), "series": "EQ", "nse": True, "bse_code": None,
                       "sector": None, "industry": None, "indices": [], "mcap_cr": None}
                add(rec)
            if not rec.get("sector") and r.get("industry"):
                rec["sector"] = r["industry"]
            if name not in rec["indices"]:
                rec["indices"].append(name)
    for b in bl:
        rec = by_isin.get(b.get("isin")) if b.get("isin") else None
        if rec is None and b.get("symbol") in by_sym and not by_sym[b["symbol"]].get("bse_code"):
            rec = by_sym[b["symbol"]]
        if rec is not None:
            rec["bse_code"] = b["bse_code"]
            rec["mcap_cr"] = rec.get("mcap_cr") or b.get("mcap_cr")
            rec["industry"] = rec.get("industry") or b.get("industry") or None
            if not rec.get("sector") and b.get("industry"):
                rec["sector"] = b["industry"]
        else:  # BSE-only company: analysed through its BSE code (Yahoo ticker CODE.BO)
            sym = b["symbol"] or b["bse_code"]
            key = sym if sym not in by_sym else b["bse_code"]
            add({"symbol": key, "name": b["name"], "isin": b.get("isin", ""), "series": b.get("group", ""), "nse": False,
                 "bse_code": b["bse_code"], "sector": b.get("industry") or None, "industry": b.get("industry") or None,
                 "indices": [], "mcap_cr": b.get("mcap_cr")})
    rows = list(by_sym.values())
    if not rows:
        rows = _seed()
        status["fallback"] = "bundled NIFTY 50 list (exchanges unreachable)"
    for r in rows:
        r["sector"] = r.get("sector") or "Other"
    return {"stocks": rows, "status": status}


def get_universe(force=False):
    data = cache.get_or_compute("universe:v2", TTL["universe"], _build, force=force)
    if not data.get("stocks"):
        data = {"stocks": _seed(), "status": {"fallback": "bundled NIFTY 50 list"}}
    return data


_IDX_CACHE = {}


def _index_map():
    data = get_universe()
    key = id(data["stocks"])
    if _IDX_CACHE.get("key") != key:
        _IDX_CACHE.clear()
        _IDX_CACHE["key"] = key
        _IDX_CACHE["sym"] = {r["symbol"]: r for r in data["stocks"]}
        _IDX_CACHE["bse"] = {r["bse_code"]: r for r in data["stocks"] if r.get("bse_code")}
    return _IDX_CACHE


def lookup(symbol):
    """Universe record for an NSE symbol or a BSE code (None if unknown)."""
    s = str(symbol or "").strip().upper().replace(".NS", "").replace(".BO", "")
    m = _index_map()
    return m["sym"].get(s) or m["bse"].get(s)


def yahoo_ticker(symbol):
    rec = lookup(symbol)
    if rec and not rec.get("nse") and rec.get("bse_code"):
        return f"{rec['bse_code']}.BO"
    s = str(symbol).strip().upper()
    return s if ("." in s or s.startswith("^")) else (f"{s}.BO" if s.isdigit() else f"{s}.NS")


def search(query, limit=20):
    q = str(query or "").strip().upper()
    if not q:
        return []
    rows = get_universe()["stocks"]
    scored = []
    for r in rows:
        sym, name = r["symbol"], (r.get("name") or "").upper()
        if sym == q or r.get("bse_code") == q:
            s = 0
        elif sym.startswith(q):
            s = 1
        elif name.startswith(q):
            s = 2
        elif q in sym:
            s = 3
        elif q in name:
            s = 4
        else:
            continue
        big = 0 if "NIFTY50" in r["indices"] else 1 if "NIFTY500" in r["indices"] else 2 if r.get("indices") else 3
        scored.append((s, big, sym, r))
    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    return [_brief(r) for *_, r in scored[:limit]]


def _brief(r):
    return {"symbol": r["symbol"], "name": r.get("name"), "sector": r.get("sector"), "nse": r.get("nse"), "bse_code": r.get("bse_code"),
            "indices": r.get("indices", [])}


def sectors(scope=None):
    """{sector: count} (optionally only stocks in an index, e.g. scope='NIFTY500')."""
    out = {}
    for r in get_universe()["stocks"]:
        if scope and scope.upper() not in r.get("indices", []):
            continue
        out[r["sector"]] = out.get(r["sector"], 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def members(scope="NIFTY50", sector=None, limit=None):
    """Stocks of an index (or 'ALL'), optionally of one sector. Index stocks come first, then by market cap."""
    scope = (scope or "ALL").upper()
    rows = get_universe()["stocks"]
    sel = [r for r in rows if (scope == "ALL" or scope in r.get("indices", [])) and (not sector or (r.get("sector") or "").lower() == sector.lower())]
    sel.sort(key=lambda r: (0 if "NIFTY50" in r["indices"] else 1 if "NIFTY100" in r["indices"] else 2 if "NIFTY500" in r["indices"] else 3,
                            -(r.get("mcap_cr") or 0), r["symbol"]))
    return [_brief(r) for r in (sel[:limit] if limit else sel)]


def summary():
    data = get_universe()
    rows = data["stocks"]
    return {"total": len(rows), "nse": sum(1 for r in rows if r.get("nse")), "bse_only": sum(1 for r in rows if not r.get("nse")),
            "with_bse_code": sum(1 for r in rows if r.get("bse_code")), "sectors": len({r["sector"] for r in rows}),
            "nifty50": sum(1 for r in rows if "NIFTY50" in r.get("indices", [])), "nifty500": sum(1 for r in rows if "NIFTY500" in r.get("indices", [])),
            "status": data.get("status"), "age_sec": cache.age_of("universe:v2")}
