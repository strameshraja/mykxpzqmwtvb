"""Offline tests: the network layer is replaced by tests/fakes.py, every parser and engine runs for real."""
import json
import sys
import time
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import fakes  # noqa: E402


@pytest.fixture(autouse=True)
def offline(tmp_path):
    fakes.install(tmp_path)
    yield


def sample_prices(n=100):
    idx = pd.date_range("2025-01-01", periods=n, freq="B")
    close = pd.Series([100 + i * 0.5 for i in range(n)], index=idx)
    return pd.DataFrame({"Open": close - 0.2, "High": close + 1, "Low": close - 1, "Close": close, "Volume": 10000}, index=idx)


# ---------- original tests (kept) ----------
def test_technical_indicators_return_values():
    from stockmcp.engines.technical import analyze
    r = analyze(sample_prices())
    assert r["latest_close"] > r["sma20"]
    assert 0 <= r["rsi14"] <= 100
    assert r["atr14"] > 0


def test_support_resistance_shape():
    from stockmcp.engines.technical import support_resistance
    r = support_resistance(sample_prices(), 3)
    assert "support_levels" in r and "resistance_levels" in r


def test_missing_screener_fields_do_not_pass():
    from stockmcp.engines.screener import passes_user_quality_rules
    r = passes_user_quality_rules({"roe": 0.25, "debt_to_equity": 10})
    assert r["verified_pass"] is False
    assert r["missing_checks"]


# ---------- universe ----------
def test_universe_merges_nse_bse_and_indices():
    from stockmcp.engines import universe
    s = universe.summary()
    assert s["nse"] > 500 and s["bse_only"] >= 500
    tcs = universe.lookup("TCS")
    assert tcs["bse_code"] == "532540" and "NIFTY50" in tcs["indices"] and tcs["sector"] == "Information Technology"
    assert universe.lookup("532540")["symbol"] == "TCS"            # BSE code lookup
    assert universe.yahoo_ticker("BSEONLY3") == "590003.BO"         # BSE-only stock -> .BO
    assert universe.search("infosys")[0]["symbol"] == "INFY"


def test_universe_falls_back_to_seed_when_exchanges_fail(monkeypatch):
    from stockmcp import net
    from stockmcp.engines import universe

    def boom(*a, **k):
        raise RuntimeError("offline")
    monkeypatch.setattr(net.NSE, "get_text", boom)
    monkeypatch.setattr(net.plain_session(), "get", boom)
    data = universe.get_universe(force=True)
    assert len(data["stocks"]) == 50 and data["status"].get("fallback")


# ---------- financials ----------
def test_five_year_financials():
    from stockmcp import analyzer
    f = analyzer.financial_statements("TCS")
    assert f["years"] == 5 and f["growth"]["span_years"] == 4
    assert f["growth"]["revenue_cagr_pct"] == pytest.approx(12.0, abs=0.01)
    assert f["summary"]["cfo_3y_gt_net_income_3y"] is True
    assert f["piotroski"]["of"] == 9
    assert f["annual"][-1]["fy"] == "FY25"


def test_financial_red_flags_and_bank_handling():
    from stockmcp import analyzer
    a = analyzer.financial_statements("ADANIENT")
    assert any("Net loss" in x for x in a["red_flags"]) and any("debt/equity" in x.lower() for x in a["red_flags"])
    b = analyzer.financial_statements("HDFCBANK")
    assert b["financial_sector"] is True and b["annual"][-1]["debt_to_equity"] is None


def test_cagr_rules():
    from stockmcp.engines.financials import cagr
    assert cagr(100, 200, 4) == pytest.approx(18.92, abs=0.01)
    assert cagr(-5, 10, 4) is None and cagr(100, 200, 0) is None


# ---------- ownership ----------
def test_xbrl_parser_prefers_category_totals():
    from stockmcp.providers.nse import parse_shp_xbrl
    x = fakes.SHP_XBRL.format(prom=0.5, fii=0.2, fpi=0.15, dii=0.1, mf=0.05)
    d = parse_shp_xbrl(x)
    assert d["fii"] == 20.0 and d["dii"] == 10.0 and d["promoter"] == 50.0 and d["mutual_funds"] == 5.0


def test_promoter_pledge_and_institutions():
    from stockmcp import analyzer
    a = analyzer.ownership_report("ADANIENT")
    assert a["pledge"]["pledged_pct_of_promoter"] == 28.5 and a["pledge"]["change"] == 4.5
    assert any("Severe promoter pledge" in x for x in a["red_flags"])
    assert a["promoter"]["trend"] == "falling"
    t = analyzer.ownership_report("TCS")
    assert t["pledge"]["pledged_pct_of_promoter"] == 0.0
    assert t["institutions"]["signal"].startswith("Accumulation")


# ---------- SMC ----------
def _trend_df():
    idx = pd.bdate_range("2025-01-01", periods=120)
    seq = []
    p = 100.0
    for i in range(120):   # up-leg, pull-back, higher high
        p += 1.0 if i < 40 else (-0.8 if i < 60 else 1.2)
        seq.append(p)
    c = pd.Series(seq, index=idx)
    return pd.DataFrame({"Open": c - 0.3, "High": c + 0.8, "Low": c - 0.8, "Close": c, "Volume": 1000}, index=idx)


def test_smc_structure_and_zones():
    from stockmcp.engines import smc
    r = smc.analyze(_trend_df())
    assert r["available"] and r["external"]["trend"] == "bullish"
    assert any(e["type"] in ("BOS", "CHoCH") and e["dir"] == "bull" for e in r["external"]["events"])
    assert r["premium_discount"]["zone"] in ("premium", "discount", "equilibrium")
    assert -100 <= r["bias_score"] <= 100


def test_fvg_detection():
    from stockmcp.engines import smc
    idx = pd.bdate_range("2025-01-01", periods=60)
    c = pd.Series([100.0] * 60, index=idx)
    df = pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Volume": 1}, index=idx)
    df.iloc[30:, :4] += 10        # gap up: low[30]=109 > high[28]=101
    gaps = smc.fvgs(df, smc._atr(df))
    assert any(g["type"] == "bullish" and g["bottom"] == 101 and g["top"] == 109 for g in gaps)


def test_no_lookahead_in_swings():
    from stockmcp.engines import smc
    df = _trend_df()
    full = smc.structure(df)["events"]
    cut = smc.structure(df.iloc[:90])["events"]
    assert [e for e in full if e["i"] < 90] == cut  # events up to bar 90 do not change when later bars arrive


# ---------- ranking / reports ----------
def test_stock_report_scores_and_risk():
    from stockmcp import analyzer
    good = analyzer.analyze_stock("TCS")
    bad = analyzer.analyze_stock("ADANIENT")
    assert good["analysis"]["score"]["overall"] > bad["analysis"]["score"]["overall"]
    assert bad["analysis"]["risk"]["grade"] in ("High", "Very high")
    assert good["analysis"]["narrative"] and "Rule-based" in good["analysis"]["narrative_source"]
    json.dumps(good)  # JSON clean (no numpy types)


def test_report_cache_is_fast():
    from stockmcp import analyzer
    analyzer.analyze_stock("INFY")
    t = time.time()
    analyzer.analyze_stock("INFY")
    assert time.time() - t < 0.05


def test_sector_overview_use_one_batch_download():
    from stockmcp import analyzer
    fy = fakes.FakeYF
    before = fy.calls["download"]
    s = analyzer.analyze_sector("Information Technology")
    assert [r["symbol"] for r in s["stocks"]] and fy.calls["download"] - before == 1
    o = analyzer.market_overview("NIFTY50")
    assert o["breadth"]["stocks"] == 5 and o["fii_dii"] and o["indices"]


def test_rank_job_runs_in_background():
    from stockmcp import analyzer
    j = analyzer.start_rank_job("NIFTY50", deep=True)
    for _ in range(100):
        st = analyzer.job_status(j["id"])
        if st["status"] != "running":
            break
        time.sleep(0.05)
    assert st["status"] == "done" and st["done"] == 5 and st["results"][0]["rank"] == 1


def test_pdfs_render():
    from stockmcp import analyzer
    from stockmcp.reports import pdf
    for data in (pdf.stock_pdf(analyzer.analyze_stock("TCS")), pdf.sector_pdf(analyzer.analyze_sector("Information Technology")),
                 pdf.overview_pdf(analyzer.market_overview("NIFTY50"))):
        assert data[:5] == b"%PDF-" and len(data) > 3000


def test_unknown_symbol_is_a_clear_error():
    from stockmcp import analyzer
    with pytest.raises(ValueError, match="No price data"):
        analyzer.analyze_stock("NOSUCHSTOCK")


def test_risk_penalty_lowers_score_transparently():
    from stockmcp.engines.ranking import risk_adjust
    s = risk_adjust({"overall": 60.0, "label": "Positive"}, {"score": 100})
    assert s["raw"] == 60.0 and s["risk_penalty"] == 15.0 and s["overall"] == 45.0 and s["label"] == "Neutral"
    assert risk_adjust({"overall": 60.0}, {"score": 30})["overall"] == 60.0


def test_ticker_never_blocks_and_fills_in_background():
    from stockmcp import analyzer
    first = analyzer.ticker("NIFTY50")
    assert first["building"] is True and first["items"] == []
    for _ in range(100):
        t = analyzer.ticker("NIFTY50")
        if not t["building"]:
            break
        time.sleep(0.05)
    assert t["items"] and t["items"][0]["symbol"] == "TCS" and "sector_chg_1d_pct" in t["items"][0]


def test_custom_price_feed_and_fallback():
    from stockmcp import analyzer
    df = fakes.prices(3, 0.002)
    r = analyzer.analyze_stock("TCS", price_fn=lambda s: df, feed="broker:kite")
    assert r["feed"] == "broker:kite" and "Kite" in r["price_source"]
    bad = analyzer.analyze_stock("INFY", price_fn=lambda s: (_ for _ in ()).throw(RuntimeError("down")), feed="broker:kite")
    assert bad["feed"] == "yahoo" and "Yahoo Finance used" in bad["errors"]["price_feed"]


def test_nse_quote_refused_falls_back_to_candles(monkeypatch):
    from stockmcp import analyzer
    from stockmcp.providers import nse

    def refused(sym):
        raise RuntimeError("NSE request failed: quote-equity: NSE refused (403)")
    monkeypatch.setattr(nse, "quote", refused)
    df = fakes.prices(5, 0.001)
    r = analyzer.analyze_stock("TCS", price_fn=lambda s: df, feed="broker:kite", force=True)
    assert "quote" not in r["errors"] and r["notes"] and "Kite" in r["notes"][0]
    assert r["quote"]["last_price"] == round(float(df["Close"].iloc[-1]), 2) and r["quote"]["source"].startswith("Zerodha Kite")


# ---------- SMC Flip entry model / flip zones ----------
def test_smc_setup_and_flip_zones():
    from stockmcp.engines import smc
    r = smc.analyze(_trend_df())
    st = r["setup"]
    assert "setup" in r and "breakers" in r
    if st.get("side"):
        assert st["side"] == "BUY" and st["stop"] < st["zone"][0] <= st["entry"] and st["target_rr"] > st["entry"]
        assert abs((st["target_rr"] - st["entry"]) - 2.5 * st["risk"]) < 0.05
    json.dumps(r)


def test_breaker_zone_from_a_broken_block():
    from stockmcp.engines import smc
    idx = pd.bdate_range("2025-01-01", periods=6)
    df = pd.DataFrame({"Open": [10, 10, 10, 10, 10, 10.0], "High": [11] * 6, "Low": [9] * 6, "Close": [10, 10, 8, 8.5, 8.6, 8.7]}, index=idx)
    obs = [{"type": "bullish", "status": "invalidated", "inv_i": 2, "top": 10.0, "bottom": 9.0, "date": "2025-01-01"}]
    b = smc.breaker_zones(df, obs)
    assert b and b[0]["type"] == "bearish" and b[0]["was"] == "bullish"
