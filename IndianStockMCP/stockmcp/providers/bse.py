"""BSE public scrip list (active equity scrips with industry and market cap)."""
from .. import cache
from ..config import BSE_ENABLED, HTTP_TIMEOUT, TTL
from ..net import plain_session

URL = "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"


def scrip_list():
    """[{bse_code, symbol, name, isin, group, industry, mcap_cr}] for active BSE equity scrips."""
    if not BSE_ENABLED:
        raise RuntimeError("BSE data is switched off (BSE_ENABLED=0)")

    def fetch():
        r = plain_session().get(URL, params={"Group": "", "Scripcode": "", "industry": "", "segment": "Equity", "status": "Active"},
                                headers={"Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com", "Accept": "application/json"},
                                timeout=HTTP_TIMEOUT * 2)
        r.raise_for_status()
        rows = r.json()
        rows = rows if isinstance(rows, list) else (rows.get("Table") or rows.get("data") or [])
        out = []
        for x in rows:
            code = str(x.get("SCRIP_CD") or x.get("scrip_cd") or "").strip()
            if not code:
                continue
            mcap = x.get("Mktcap") or x.get("MKTCAP")
            try:
                mcap = float(str(mcap).replace(",", "")) if mcap not in (None, "") else None
            except ValueError:
                mcap = None
            out.append({"bse_code": code, "symbol": str(x.get("scrip_id") or x.get("SCRIP_ID") or "").upper(),
                        "name": x.get("Scrip_Name") or x.get("Issuer_Name") or "", "isin": x.get("ISIN_NUMBER") or "",
                        "group": (x.get("GROUP") or "").strip(), "industry": x.get("INDUSTRY") or "", "mcap_cr": mcap})
        if len(out) < 500:
            raise RuntimeError("BSE scrip list looks incomplete")
        return out
    return cache.get_or_compute("bse:scrips", TTL["universe"], fetch)
