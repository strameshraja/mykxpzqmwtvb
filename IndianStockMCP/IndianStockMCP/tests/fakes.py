"""Offline stand-ins for Yahoo / NSE / BSE so the whole pipeline can be tested without internet.
install(tmp_dir) patches the network layer only - every parser and engine runs for real."""
import math
import random

import numpy as np
import pandas as pd

SYMS = {"RELIANCE": ("Reliance Industries", "Oil Gas & Consumable Fuels", "INE002A01018", "500325", 0.0007),
        "TCS": ("Tata Consultancy Services", "Information Technology", "INE467B01029", "532540", 0.0004),
        "HDFCBANK": ("HDFC Bank", "Financial Services", "INE040A01034", "500180", 0.0005),
        "INFY": ("Infosys", "Information Technology", "INE009A01021", "500209", -0.0002),
        "ADANIENT": ("Adani Enterprises", "Metals & Mining", "INE423A01024", "512599", -0.0006),
        "SMALLCO": ("Small Co Ltd", "Capital Goods", "INE999Z01011", "543999", 0.0012)}


def prices(seed, drift, n=520, start=1000.0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end="2026-11-20", periods=n)
    r = rng.normal(drift, 0.016, n)
    # a few regime changes so structure breaks exist
    r[n // 3: n // 3 + 40] -= 0.006
    r[2 * n // 3: 2 * n // 3 + 30] += 0.007
    close = start * np.exp(np.cumsum(r))
    op = close * (1 + rng.normal(0, 0.004, n))
    hi = np.maximum(op, close) * (1 + np.abs(rng.normal(0, 0.006, n)))
    lo = np.minimum(op, close) * (1 - np.abs(rng.normal(0, 0.006, n)))
    vol = rng.integers(200000, 900000, n).astype(float)
    return pd.DataFrame({"Open": op, "High": hi, "Low": lo, "Close": close, "Volume": vol, "Dividends": 0.0}, index=idx)


def _stmt(rows, years):
    cols = [pd.Timestamp(f"{y}-03-31") for y in years]
    return pd.DataFrame({c: {k: v[i] for k, v in rows.items()} for i, c in enumerate(cols)})


def statements(sym):
    g = {"TCS": 0.12, "RELIANCE": 0.10, "INFY": 0.08, "HDFCBANK": 0.18, "ADANIENT": 0.25, "SMALLCO": 0.30}[sym]
    years = [2021, 2022, 2023, 2024, 2025]
    base = 1e11
    rev = [base * (1 + g) ** i for i in range(5)]
    ni = [x * (0.18 if sym in ("TCS", "INFY") else 0.08) for x in rev]
    if sym == "ADANIENT":
        ni[1] = -0.02 * rev[1]
    inc = {"Total Revenue": rev, "Operating Income": [x * 0.24 for x in rev], "EBIT": [x * 0.25 for x in rev], "EBITDA": [x * 0.28 for x in rev],
           "Net Income": ni, "Diluted EPS": [x / 3.6e9 for x in ni], "Interest Expense": [x * 0.01 for x in rev], "Gross Profit": [x * 0.4 for x in rev]}
    if sym == "HDFCBANK":
        inc["Net Interest Income"] = [x * 0.5 for x in rev]
    debt = [0.05 * x for x in rev] if sym in ("TCS", "INFY") else [1.4 * x for x in rev] if sym == "ADANIENT" else [0.4 * x for x in rev]
    bal = {"Total Assets": [2.2 * x for x in rev], "Stockholders Equity": [1.0 * x for x in rev], "Total Debt": debt,
           "Cash And Cash Equivalents": [0.1 * x for x in rev], "Accounts Receivable": [0.18 * x for x in rev],
           "Inventory": [0.08 * x for x in rev], "Ordinary Shares Number": [3.6e9] * 5}
    if sym != "HDFCBANK":
        bal.update({"Current Assets": [0.9 * x for x in rev], "Current Liabilities": [0.6 * x for x in rev]})
    cfo = [x * (1.15 if sym != "ADANIENT" else 0.6) for x in ni]
    cf = {"Operating Cash Flow": cfo, "Capital Expenditure": [-0.05 * x for x in rev], "Free Cash Flow": [c - 0.05 * r for c, r in zip(cfo, rev)]}
    return _stmt(inc, years), _stmt(bal, years), _stmt(cf, years)


class FakeTicker:
    def __init__(self, t):
        self.t = t
        self.sym = t.split(".")[0]

    def _known(self):
        return self.sym in SYMS or self.t.startswith("^")

    def history(self, period="1y", interval="1d", auto_adjust=False):
        if not self._known():
            return pd.DataFrame()
        seed = sum(map(ord, self.t))
        return prices(seed, SYMS.get(self.sym, ("", "", "", "", 0.0003))[4])

    def get_info(self):
        if self.sym not in SYMS:
            return {}
        name, sector, *_ = SYMS[self.sym]
        return {"longName": name, "sector": sector, "industry": sector, "marketCap": 1.5e13 if self.sym != "SMALLCO" else 9e9,
                "trailingPE": 28.0 if self.sym != "ADANIENT" else 70.0, "priceToBook": 6.0, "returnOnEquity": 0.22 if self.sym in ("TCS", "INFY") else 0.11,
                "debtToEquity": 8.0 if self.sym in ("TCS", "INFY") else 140.0, "profitMargins": 0.18, "revenueGrowth": 0.09, "earningsGrowth": 0.11,
                "freeCashflow": 4e10, "operatingCashflow": 6e10, "trailingEps": 120.0, "dividendYield": 1.2, "beta": 0.9, "pegRatio": 1.6}

    @property
    def income_stmt(self):
        return statements(self.sym)[0] if self.sym in SYMS else pd.DataFrame()

    @property
    def balance_sheet(self):
        return statements(self.sym)[1] if self.sym in SYMS else pd.DataFrame()

    @property
    def cashflow(self):
        return statements(self.sym)[2] if self.sym in SYMS else pd.DataFrame()

    quarterly_income_stmt = property(lambda self: pd.DataFrame())
    quarterly_balance_sheet = property(lambda self: pd.DataFrame())
    quarterly_cashflow = property(lambda self: pd.DataFrame())

    @property
    def major_holders(self):
        return pd.DataFrame({"Value": {"insidersPercentHeld": 0.5, "institutionsPercentHeld": 0.3}})


class FakeYF:
    Ticker = FakeTicker
    calls = {"download": 0}

    @staticmethod
    def download(tickers, period="1y", interval="1d", group_by="ticker", auto_adjust=False, threads=True, progress=False):
        FakeYF.calls["download"] += 1
        frames = {}
        for t in tickers:
            h = FakeTicker(t).history()
            if not h.empty:
                frames[t] = h[["Open", "High", "Low", "Close", "Volume"]]
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, axis=1)


EQUITY_CSV = "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n" + "\n".join(
    f"{s},{v[0]},EQ,01-JAN-2000,10,1,{v[2]},10" for s, v in SYMS.items()) + "\n" + "\n".join(
    f"FILL{i},Filler {i},EQ,01-JAN-2010,10,1,INF{i:09d},10" for i in range(600))


def index_csv(syms):
    return "Company Name,Industry,Symbol,Series,ISIN Code\n" + "\n".join(f"{SYMS[s][0]},{SYMS[s][1]},{s},EQ,{SYMS[s][2]}" for s in syms)


SHP_XBRL = """<?xml version="1.0"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:in-bse-shp="http://www.bseindia.com/xbrl/shp">
 <xbrli:context id="C_prom"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:ShareholdingOfPromoterAndPromoterGroupMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity></xbrli:context>
 <xbrli:context id="C_fii"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:InstitutionsForeignMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity></xbrli:context>
 <xbrli:context id="C_fpi"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:ForeignPortfolioInvestorCategoryOneMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity></xbrli:context>
 <xbrli:context id="C_dii"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:InstitutionsDomesticMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity></xbrli:context>
 <xbrli:context id="C_mf"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:MutualFundsOrUTIMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity></xbrli:context>
 <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="C_fpi" unitRef="pure">{fpi}</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
 <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="C_prom" unitRef="pure">{prom}</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
 <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="C_fii" unitRef="pure">{fii}</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
 <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="C_dii" unitRef="pure">{dii}</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
 <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="C_mf" unitRef="pure">{mf}</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
</xbrli:xbrl>"""


def fake_get_text(url):
    if "EQUITY_L" in url:
        return EQUITY_CSV
    if "ind_nifty50list" in url:
        return index_csv(["RELIANCE", "TCS", "HDFCBANK", "INFY", "ADANIENT"])
    if "ind_nifty500list" in url or "totalmarket" in url:
        return index_csv(list(SYMS))
    if "ind_nifty" in url:
        return index_csv(["RELIANCE", "TCS"])
    if url.endswith(".xml"):
        q = int(url.split("_Q")[-1].split(".")[0])
        sym = url.split("/")[-1].split("_")[1]
        f = {"TCS": (0.7200, 0.120, 0.11, 0.105, 0.06), "ADANIENT": (0.7400, 0.12, 0.05, 0.045, 0.02)}.get(sym, (0.50, 0.25, 0.18, 0.17, 0.09))
        # newest quarter (Q0) has more FII/DII than the oldest -> accumulation
        bump = (7 - q) * 0.002
        return SHP_XBRL.format(prom=f[0] - (0.004 * (7 - q) if sym == "ADANIENT" else 0), fii=f[1] + bump, fpi=f[1] + bump - 0.01, dii=f[2] + bump, mf=f[4])
    raise RuntimeError(f"offline fake: no page for {url}")


def fake_get_json(url, params=None):
    sym = (params or {}).get("symbol")
    if url.endswith("/quote-equity"):
        if sym not in SYMS:
            raise RuntimeError("no such symbol")
        return {"info": {"companyName": SYMS[sym][0], "isin": SYMS[sym][2]}, "metadata": {"pdSymbolPe": 27.5, "pdSectorPe": 30.1, "lastUpdateTime": "20-Nov-2026 16:00:00"},
                "priceInfo": {"lastPrice": 1234.5, "change": 10.2, "pChange": 0.83, "weekHighLow": {"min": 900, "max": 1400}},
                "industryInfo": {"macro": SYMS[sym][1], "sector": SYMS[sym][1], "industry": "Ind", "basicIndustry": "Basic " + SYMS[sym][1]},
                "securityInfo": {"issuedSize": 3600000000, "faceValue": 10}}
    if url.endswith("/corporate-share-holdings-master"):
        base = {"TCS": 72.4, "ADANIENT": 74.0}.get(sym, 50.3)
        return [{"symbol": sym, "date": f"{30 - q}-SEP-2026", "pr_and_prgrp": str(round(base - (0.4 * (7 - q) if sym == "ADANIENT" else 0) + (0.4 * q if sym == "ADANIENT" else 0), 2)),
                 "public_val": str(round(100 - base, 2)), "xbrl": f"https://nsearchives.nseindia.com/corporate/xbrl/SHP_{sym}_Q{q}.xml"} for q in range(8)]
    if url.endswith("/corporate-pledgedata"):
        if sym == "ADANIENT":
            return {"data": [{"shp": "30-Sep-2026", "percPromoterHolding": "74.0", "percSharesPledged": "28.5", "percTotShares": "21.1"},
                             {"shp": "30-Jun-2026", "percPromoterHolding": "74.5", "percSharesPledged": "24.0", "percTotShares": "17.9"}]}
        return {"data": []}
    if url.endswith("/fiidiiTradeReact"):
        return [{"category": "FII/FPI *", "date": "20-Nov-2026", "buyValue": "12000.5", "sellValue": "13500.2", "netValue": "-1499.7"},
                {"category": "DII **", "date": "20-Nov-2026", "buyValue": "14000", "sellValue": "11200", "netValue": "2800"}]
    raise RuntimeError(f"offline fake: no api for {url}")


class _Resp:
    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


def install(tmp_path):
    """Patch the network layer and point the cache at tmp_path. Returns the FakeYF class (to count downloads)."""
    import stockmcp.cache as cache_mod
    from stockmcp import config
    config.CACHE_DB = tmp_path / "cache.db"
    cache_mod.CACHE_DB = config.CACHE_DB
    cache_mod._local.__dict__.pop("con", None)
    cache_mod._MEM.clear()
    from stockmcp.providers import yahoo
    from stockmcp import net
    yahoo._yf = lambda: FakeYF
    net.NSE.get_json = fake_get_json
    net.NSE.get_text = fake_get_text
    bse_rows = [{"SCRIP_CD": v[3], "scrip_id": s, "Scrip_Name": v[0], "ISIN_NUMBER": v[2], "GROUP": "A", "INDUSTRY": v[1], "Mktcap": "150000"} for s, v in SYMS.items()]
    bse_rows += [{"SCRIP_CD": str(590000 + i), "scrip_id": f"BSEONLY{i}", "Scrip_Name": f"Bse Only {i}", "ISIN_NUMBER": f"INE7{i:08d}", "GROUP": "B", "INDUSTRY": "Textiles", "Mktcap": "300"} for i in range(520)]
    net.plain_session().get = lambda *a, **k: _Resp(bse_rows)
    random.seed(1)
    return FakeYF
