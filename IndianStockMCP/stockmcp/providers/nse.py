"""Public NSE pages: symbol master, index constituents (with industry), quote, shareholding pattern, promoter pledge,
FII/DII cash market flows. NSE changes these pages from time to time, so every parser is tolerant: unknown layouts give
empty results (shown as "not available"), never invented numbers."""
import csv
import io
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus

from .. import cache
from ..config import NSE_ENABLED, TTL
from ..net import NSE

API = "https://www.nseindia.com/api"
ARCHIVES = ["https://nsearchives.nseindia.com", "https://archives.nseindia.com"]

INDEX_FILES = {
    "NIFTY50": "ind_nifty50list.csv",
    "NIFTYNEXT50": "ind_niftynext50list.csv",
    "NIFTY100": "ind_nifty100list.csv",
    "NIFTY200": "ind_nifty200list.csv",
    "NIFTY500": "ind_nifty500list.csv",
    "NIFTYMIDCAP150": "ind_niftymidcap150list.csv",
    "NIFTYSMALLCAP250": "ind_niftysmallcap250list.csv",
    "NIFTYMICROCAP250": "ind_niftymicrocap250_list.csv",
    "NIFTYTOTALMARKET": "ind_niftytotalmarket_list.csv",
}


def _need():
    if not NSE_ENABLED:
        raise RuntimeError("NSE data is switched off (NSE_ENABLED=0)")


def _csv_rows(text):
    text = text.lstrip("﻿")
    rows = list(csv.DictReader(io.StringIO(text)))
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in rows]


def _archive_csv(path):
    last = None
    for base in ARCHIVES + ["https://www.niftyindices.com"]:
        url = base + path if not base.endswith("niftyindices.com") else base + "/IndexConstituent/" + path.rsplit("/", 1)[-1]
        try:
            rows = _csv_rows(NSE.get_text(url))
            if rows:
                return rows
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise RuntimeError(f"Could not download {path}: {last}")


def equity_list():
    """Every NSE-listed equity: [{symbol, name, series, isin, listed, face_value}]."""
    _need()

    def fetch():
        rows = _archive_csv("/content/equities/EQUITY_L.csv")
        out = []
        for r in rows:
            sym = r.get("SYMBOL")
            if not sym:
                continue
            out.append({"symbol": sym.upper(), "name": r.get("NAME OF COMPANY", ""), "series": r.get("SERIES", ""),
                        "isin": r.get("ISIN NUMBER", ""), "listed": r.get("DATE OF LISTING", ""), "face_value": r.get("FACE VALUE", "")})
        if len(out) < 500:
            raise RuntimeError("NSE equity list looks incomplete")
        return out
    return cache.get_or_compute("nse:equity_list", TTL["universe"], fetch)


def index_constituents(index="NIFTY500"):
    """[{symbol, name, industry, isin}] for an NSE index (industry = NSE's broad sector)."""
    _need()
    fname = INDEX_FILES.get(index.upper().replace(" ", ""))
    if not fname:
        raise ValueError(f"Unknown index {index}. Known: {', '.join(INDEX_FILES)}")

    def fetch():
        rows = _archive_csv("/content/indices/" + fname)
        out = [{"symbol": r.get("Symbol", "").upper(), "name": r.get("Company Name", ""), "industry": r.get("Industry", ""),
                "isin": r.get("ISIN Code", "")} for r in rows if r.get("Symbol")]
        if not out:
            raise RuntimeError(f"{index} list is empty")
        return out
    return cache.get_or_compute(f"nse:idx:{index.upper()}", TTL["universe"], fetch)


_QUOTE_BLOCK = {"until": 0.0}   # NSE refused the quote page: do not try again for 10 minutes (each try costs ~2 s)


def quote(symbol):
    """NSE quote page: price, 52-week range, sector/industry, symbol and sector P/E."""
    _need()
    sym = symbol.upper()
    import time as _t
    if _t.time() < _QUOTE_BLOCK["until"] and cache.peek(f"nse:quote:{sym}")[0] is None:
        raise RuntimeError("NSE quote page refused recently (retrying in a few minutes)")

    def fetch():
        page = "https://www.nseindia.com/get-quotes/equity?symbol=" + quote_plus(sym)
        d = NSE.get_json(f"{API}/quote-equity", {"symbol": sym}, referer=page, warm_page=page)
        info, meta, price, ind, sec = (d.get("info") or {}), (d.get("metadata") or {}), (d.get("priceInfo") or {}), (d.get("industryInfo") or {}), (d.get("securityInfo") or {})
        whl = price.get("weekHighLow") or {}
        return {"symbol": sym, "company": info.get("companyName"), "isin": info.get("isin"), "listing_date": info.get("listingDate"),
                "last_price": _num(price.get("lastPrice")), "change": _num(price.get("change")), "pchange": _num(price.get("pChange")),
                "prev_close": _num(price.get("previousClose")), "open": _num(price.get("open")),
                "week52_high": _num(whl.get("max")), "week52_low": _num(whl.get("min")),
                "macro": ind.get("macro"), "sector": ind.get("sector"), "industry": ind.get("industry"), "basic_industry": ind.get("basicIndustry"),
                "symbol_pe": _num(meta.get("pdSymbolPe")), "sector_pe": _num(meta.get("pdSectorPe")), "sector_index": meta.get("pdSectorInd"),
                "issued_shares": _num(sec.get("issuedSize")), "face_value": _num(sec.get("faceValue")), "last_update": meta.get("lastUpdateTime")}
    try:
        return cache.get_or_compute(f"nse:quote:{sym}", TTL["nse"], fetch)
    except RuntimeError as exc:
        if "refused" in str(exc) or "(403)" in str(exc) or "(401)" in str(exc):
            _QUOTE_BLOCK["until"] = _t.time() + 600
        raise


def _num(x):
    if x is None:
        return None
    try:
        return float(str(x).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _pick(d, *names, contains=None):
    for n in names:
        if n in d and d[n] not in (None, "", "-"):
            return d[n]
    if contains:
        for k, v in d.items():
            kl = k.lower()
            if all(c in kl for c in contains) and v not in (None, "", "-"):
                return v
    return None


def shareholding_master(symbol):
    """Quarterly shareholding filings: [{date, promoter, public, employee_trusts, xbrl}] newest first."""
    _need()
    sym = symbol.upper()

    def fetch():
        d = NSE.get_json(f"{API}/corporate-share-holdings-master", {"index": "equities", "symbol": sym})
        rows = d if isinstance(d, list) else (d.get("data") or [])
        out = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            out.append({"date": _pick(r, "date", "asOnDate", "shp_date"), "submitted": _pick(r, "submissionDate", "broadcastDate"),
                        "promoter": _num(_pick(r, "pr_and_prgrp", "promoterAndPromoterGroup", contains=("prom",))),
                        "public": _num(_pick(r, "public_val", "public", contains=("public",))),
                        "employee_trusts": _num(_pick(r, "employeeTrusts")),
                        "xbrl": _pick(r, "xbrl", "xbrlFile")})
        return out
    return cache.get_or_compute(f"nse:shp:{sym}", TTL["ownership"], fetch)


def pledge(symbol):
    """Promoter pledge disclosures (SAST): [{date, promoter_holding_pct, pledged_pct_of_promoter, pledged_pct_of_total}] newest first."""
    _need()
    sym = symbol.upper()

    def fetch():
        d = NSE.get_json(f"{API}/corporate-pledgedata", {"index": "equities", "symbol": sym})
        rows = d.get("data") if isinstance(d, dict) else d
        out = []
        for r in rows or []:
            if not isinstance(r, dict):
                continue
            out.append({"date": _pick(r, "shp", "date", "broadcastDt", contains=("date",)),
                        "promoter_holding_pct": _num(_pick(r, "percPromoterHolding", "perPromoterHolding", contains=("perc", "promoter", "hold"))),
                        "pledged_pct_of_promoter": _num(_pick(r, "percSharesPledged", "perSharesPledged", "percPromoterShares", contains=("perc", "pledg"))),
                        "pledged_pct_of_total": _num(_pick(r, "percTotShares", "percTotSharesPledged", contains=("tot", "pledg", "perc"))),
                        "shares_pledged": _num(_pick(r, "numSharesPledged", "totPledgedShares", contains=("shares", "pledg")))})
        return out
    return cache.get_or_compute(f"nse:pledge:{sym}", TTL["ownership"], fetch)


# SEBI shareholding-pattern XBRL: categories of interest -> member name fragments in the filing contexts
_SHP_GROUPS = {
    "fii": ("InstitutionsForeign", "ForeignPortfolioInvestor", "ForeignInstitutionalInvestor"),
    "dii": ("InstitutionsDomestic",),
    "mutual_funds": ("MutualFund",),
    "insurance": ("InsuranceCompan",),
    "promoter": ("ShareholdingOfPromoterAndPromoterGroup", "PromoterAndPromoterGroup"),
    "public": ("PublicShareholding",),
    "retail": ("IndividualShareholdersHoldingNominalShareCapitalUpToRs2Lakh", "ResidentIndividualShareholdersHoldingNominalShareCapitalUpToRs2Lakh"),
}


def parse_shp_xbrl(xml_text):
    """Category -> % of total shares from a SEBI shareholding-pattern XBRL file. Only the categories found are returned."""
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        return {}
    ctx_member = {}
    for el in root.iter():
        if el.tag.endswith("}context") or el.tag == "context":
            cid = el.get("id")
            members = [m.text.split(":")[-1] for m in el.iter() if (m.tag.endswith("explicitMember")) and m.text]
            if cid:
                ctx_member[cid] = members
    vals = []  # (members, value)
    for el in root.iter():
        if el.tag.split("}")[-1] != "ShareholdingAsAPercentageOfTotalNumberOfShares" or el.text is None:
            continue
        try:
            vals.append((ctx_member.get(el.get("contextRef"), []), float(el.text)))
        except ValueError:
            continue
    found = {}
    for grp, frags in _SHP_GROUPS.items():
        for frag in frags:  # the first fragment is the category total, later ones are fall-backs
            hit = [v for m, v in vals if len(m) == 1 and m[0].replace("Member", "").endswith(frag)] or \
                  [v for m, v in vals if len(m) == 1 and frag in m[0]]
            if hit:
                found[grp] = hit[0]
                break
    if not found:
        return {}
    scale = 100.0 if max(found.values()) <= 1.0 else 1.0  # filings give either fractions (0.42) or percents (42)
    return {k: round(v * scale, 2) for k, v in found.items()}


def shp_details(xbrl_url):
    """FII / DII / MF / insurance / retail split of one quarter (from its XBRL file). {} when unavailable."""
    if not xbrl_url:
        return {}
    _need()
    url = xbrl_url if xbrl_url.startswith("http") else ARCHIVES[0] + "/" + xbrl_url.lstrip("/")

    def fetch():
        return parse_shp_xbrl(NSE.get_text(url))
    return cache.get_or_compute("nse:shpx:" + re.sub(r"[^A-Za-z0-9_.-]", "_", url)[-120:], TTL["financials"] * 8, fetch)


def fii_dii_flows():
    """Latest FII/FPI and DII cash-market buy / sell / net (Rs crore) published by NSE."""
    _need()

    def fetch():
        d = NSE.get_json(f"{API}/fiidiiTradeReact")
        rows = d if isinstance(d, list) else (d.get("data") or [])
        out = []
        for r in rows:
            out.append({"category": r.get("category"), "date": r.get("date"), "buy": _num(r.get("buyValue")),
                        "sell": _num(r.get("sellValue")), "net": _num(r.get("netValue"))})
        return out
    return cache.get_or_compute("nse:fiidii", TTL["nse"], fetch)
