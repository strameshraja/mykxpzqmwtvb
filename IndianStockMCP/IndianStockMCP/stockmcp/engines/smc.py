"""Smart Money Concepts from OHLC candles: market structure, liquidity and imbalance.

Rules (all deterministic, no look-ahead: a swing is only used after `length` candles have closed to its right):
* Swing high/low      : the highest high / lowest low within `length` candles on each side.
* BOS / CHoCH          : a CLOSE beyond the last confirmed swing. In the trend's direction = BOS (break of structure),
                         against it = CHoCH (change of character). External structure uses length 5, internal length 2.
* Order block (OB)     : the last opposite-colour candle before the impulse that made the BOS/CHoCH. Mitigated when price
                         trades back into it; invalid when a close goes through its far side.
* Fair value gap (FVG) : 3-candle gap - bullish when low[i] > high[i-2], bearish when high[i] < low[i-2]. Gaps smaller than
                         `min_gap_atr` x ATR are ignored. Filled when price trades through the whole gap.
* Liquidity            : equal highs (buy-side) / equal lows (sell-side) - two or more swings within `eq_tol_atr` x ATR -
                         plus previous day / week / month and 52-week highs and lows.
* Sweep                : a wick beyond a liquidity level with the close back inside (stop hunt).
* Premium / discount   : position inside the current external dealing range (last swing low to last swing high);
                         above 50% = premium, below = discount, 62-79% retracement = optimal trade entry (OTE).
"""
import pandas as pd


def _atr(df, n=14):
    h, l, c = df["High"], df["Low"], df["Close"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def swings(df, length=5):
    """Confirmed swing points [{i, date, price, kind: 'H'|'L'}] in time order."""
    h, l = df["High"].values, df["Low"].values
    out = []
    for i in range(length, len(df) - length):
        win_h = h[i - length:i + length + 1]
        win_l = l[i - length:i + length + 1]
        if h[i] == win_h.max() and (win_h == h[i]).sum() == 1:
            out.append({"i": i, "price": float(h[i]), "kind": "H"})
        if l[i] == win_l.min() and (win_l == l[i]).sum() == 1:
            out.append({"i": i, "price": float(l[i]), "kind": "L"})
    out.sort(key=lambda s: (s["i"], s["kind"]))
    for s in out:
        s["date"] = _d(df.index[s["i"]])
    return out


def _d(ts):
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


def structure(df, length=5):
    """Walk the candles, breaking the last confirmed swing on a close. Returns events and the current trend."""
    sw = swings(df, length)
    c = df["Close"].values
    events, trend = [], 0          # 1 bullish, -1 bearish, 0 unknown
    last_h = last_l = None
    k = 0
    for i in range(len(df)):
        while k < len(sw) and sw[k]["i"] + length <= i:   # becomes known only `length` candles later
            s = sw[k]
            if s["kind"] == "H":
                last_h = dict(s, broken=False)
            else:
                last_l = dict(s, broken=False)
            k += 1
        if last_h and not last_h["broken"] and c[i] > last_h["price"]:
            kind = "BOS" if trend == 1 else "CHoCH"
            events.append({"i": i, "date": _d(df.index[i]), "type": kind, "dir": "bull", "level": round(last_h["price"], 2),
                           "swing_i": last_h["i"], "swing_date": last_h["date"]})
            last_h["broken"], trend = True, 1
        if last_l and not last_l["broken"] and c[i] < last_l["price"]:
            kind = "BOS" if trend == -1 else "CHoCH"
            events.append({"i": i, "date": _d(df.index[i]), "type": kind, "dir": "bear", "level": round(last_l["price"], 2),
                           "swing_i": last_l["i"], "swing_date": last_l["date"]})
            last_l["broken"], trend = True, -1
    return {"events": events, "trend": {1: "bullish", -1: "bearish", 0: "undefined"}[trend], "swings": sw,
            "last_high": last_h, "last_low": last_l}


def order_blocks(df, events, max_keep=6):
    o, h, l, c = df["Open"].values, df["High"].values, df["Low"].values, df["Close"].values
    out = []
    for ev in events:
        start = ev["swing_i"]
        end = ev["i"]
        idx = None
        if ev["dir"] == "bull":   # last bearish candle between the swing that was broken... back to the leg's low
            lo_i = int(l[max(0, start - 10):end + 1].argmin()) + max(0, start - 10)
            for j in range(end, max(lo_i - 1, -1), -1):
                if c[j] < o[j]:
                    idx = j
                    break
        else:
            hi_i = int(h[max(0, start - 10):end + 1].argmax()) + max(0, start - 10)
            for j in range(end, max(hi_i - 1, -1), -1):
                if c[j] > o[j]:
                    idx = j
                    break
        if idx is None:
            continue
        top, bot = float(h[idx]), float(l[idx])
        status = "fresh"
        for j in range(end + 1, len(df)):
            if ev["dir"] == "bull":
                if c[j] < bot:
                    status = "invalidated"
                    break
                if l[j] <= top and status == "fresh":
                    status = "mitigated"
            else:
                if c[j] > top:
                    status = "invalidated"
                    break
                if h[j] >= bot and status == "fresh":
                    status = "mitigated"
        out.append({"type": "bullish" if ev["dir"] == "bull" else "bearish", "date": _d(df.index[idx]), "i": idx,
                    "top": round(top, 2), "bottom": round(bot, 2), "status": status, "from": ev["type"]})
    seen, uniq = set(), []
    for ob in sorted(out, key=lambda x: -x["i"]):
        if ob["i"] in seen:
            continue
        seen.add(ob["i"])
        uniq.append(ob)
    return uniq[:max_keep * 2]


def fvgs(df, atr, min_gap_atr=0.15, lookback=150):
    h, l = df["High"].values, df["Low"].values
    n = len(df)
    out = []
    for i in range(max(2, n - lookback), n):
        a = float(atr.iloc[i]) if pd.notna(atr.iloc[i]) else 0
        if l[i] > h[i - 2] and (l[i] - h[i - 2]) >= min_gap_atr * a:
            top, bot, kind = float(l[i]), float(h[i - 2]), "bullish"
        elif h[i] < l[i - 2] and (l[i - 2] - h[i]) >= min_gap_atr * a:
            top, bot, kind = float(l[i - 2]), float(h[i]), "bearish"
        else:
            continue
        status, fill = "open", 0.0
        for j in range(i + 1, n):
            if kind == "bullish":
                if l[j] <= bot:
                    status, fill = "filled", 1.0
                    break
                if l[j] < top:
                    fill = max(fill, (top - l[j]) / (top - bot))
            else:
                if h[j] >= top:
                    status, fill = "filled", 1.0
                    break
                if h[j] > bot:
                    fill = max(fill, (h[j] - bot) / (top - bot))
        if status == "open" and fill > 0:
            status = "partly filled"
        out.append({"type": kind, "date": _d(df.index[i - 1]), "i": i - 1, "top": round(top, 2), "bottom": round(bot, 2),
                    "status": status, "filled_pct": round(fill * 100)})
    return out


def liquidity(df, sw, atr_now, eq_tol_atr=0.25):
    price = float(df["Close"].iloc[-1])
    tol = max(atr_now * eq_tol_atr, price * 0.001)
    pools = []
    for kind, label in (("H", "buy-side"), ("L", "sell-side")):
        pts = [s for s in sw if s["kind"] == kind][-30:]
        used = set()
        for a in range(len(pts)):
            if a in used:
                continue
            grp = [pts[a]]
            for b in range(a + 1, len(pts)):
                if b not in used and abs(pts[b]["price"] - pts[a]["price"]) <= tol:
                    grp.append(pts[b])
                    used.add(b)
            if len(grp) >= 2:
                lvl = max(g["price"] for g in grp) if kind == "H" else min(g["price"] for g in grp)
                after = df.iloc[grp[-1]["i"] + 1:]
                taken = bool((after["High"] > lvl).any()) if kind == "H" else bool((after["Low"] < lvl).any())
                pools.append({"side": label, "kind": "equal highs" if kind == "H" else "equal lows", "level": round(lvl, 2),
                              "touches": len(grp), "last_date": grp[-1]["date"], "taken": taken})
    # reference highs/lows (previous day / week / month, 52 weeks)
    refs = []
    if len(df) >= 2:
        refs += [("PDH", float(df["High"].iloc[-2]), "buy-side"), ("PDL", float(df["Low"].iloc[-2]), "sell-side")]
    wk = df.resample("W-FRI").agg({"High": "max", "Low": "min"}).dropna()
    if len(wk) >= 2:
        refs += [("PWH", float(wk["High"].iloc[-2]), "buy-side"), ("PWL", float(wk["Low"].iloc[-2]), "sell-side")]
    mo = df.resample("ME").agg({"High": "max", "Low": "min"}).dropna()
    if len(mo) >= 2:
        refs += [("PMH", float(mo["High"].iloc[-2]), "buy-side"), ("PML", float(mo["Low"].iloc[-2]), "sell-side")]
    y = df.iloc[-252:]
    refs += [("52W High", float(y["High"].max()), "buy-side"), ("52W Low", float(y["Low"].min()), "sell-side")]
    levels = [{"name": n, "level": round(v, 2), "side": s, "distance_pct": round((v / price - 1) * 100, 2)} for n, v, s in refs]
    # recent sweeps: wick through a level, close back inside (last 20 candles)
    sweeps = []
    cand = [(p["kind"], p["level"], p["side"]) for p in pools] + [(lv["name"], lv["level"], lv["side"]) for lv in levels if lv["name"] not in ("PDH", "PDL")]
    for i in range(max(1, len(df) - 20), len(df)):
        hi, lo, cl = float(df["High"].iloc[i]), float(df["Low"].iloc[i]), float(df["Close"].iloc[i])
        prior = df.iloc[:i]
        for name, lvl, side in cand:
            if side == "buy-side" and hi > lvl and cl < lvl and float(prior["High"].iloc[-60:].max()) <= lvl * 1.0005:
                sweeps.append({"date": _d(df.index[i]), "level": lvl, "name": name, "side": side, "meaning": "buy-side liquidity swept (bearish hint)"})
            if side == "sell-side" and lo < lvl and cl > lvl and float(prior["Low"].iloc[-60:].min()) >= lvl * 0.9995:
                sweeps.append({"date": _d(df.index[i]), "level": lvl, "name": name, "side": side, "meaning": "sell-side liquidity swept (bullish hint)"})
    uniq = {(s["date"], s["level"]): s for s in sweeps}
    return {"pools": pools, "reference_levels": levels, "sweeps": sorted(uniq.values(), key=lambda s: s["date"])[-6:]}


def premium_discount(price, hi, lo):
    if hi is None or lo is None or hi <= lo:
        return None
    pos = (price - lo) / (hi - lo)
    zone = "premium" if pos > 0.5 else "discount" if pos < 0.5 else "equilibrium"
    ote_bull = (lo + (hi - lo) * 0.21, lo + (hi - lo) * 0.38)   # 62-79% retracement of an up-leg
    return {"range_high": round(hi, 2), "range_low": round(lo, 2), "equilibrium": round((hi + lo) / 2, 2),
            "position_pct": round(pos * 100, 1), "zone": zone,
            "ote_long": [round(ote_bull[0], 2), round(ote_bull[1], 2)],
            "ote_short": [round(hi - (hi - lo) * 0.38, 2), round(hi - (hi - lo) * 0.21, 2)]}


def analyze(df: pd.DataFrame, ext_len=5, int_len=2) -> dict:
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if len(df) < 40:
        return {"available": False, "note": "At least 40 candles are needed for SMC analysis."}
    atr = _atr(df)
    price = float(df["Close"].iloc[-1])
    atr_now = float(atr.iloc[-1])
    ext = structure(df, ext_len)
    inn = structure(df, int_len)
    obs = order_blocks(df, ext["events"][-12:] + inn["events"][-8:])
    gaps = fvgs(df, atr)
    liq = liquidity(df, ext["swings"], atr_now)
    sw_h = [s for s in ext["swings"] if s["kind"] == "H"]
    sw_l = [s for s in ext["swings"] if s["kind"] == "L"]
    pd_zone = premium_discount(price, sw_h[-1]["price"] if sw_h else None, sw_l[-1]["price"] if sw_l else None)
    if pd_zone and not (pd_zone["range_low"] <= price <= pd_zone["range_high"]):
        hi = max(sw_h[-1]["price"], float(df["High"].iloc[-60:].max())) if sw_h else None
        lo = min(sw_l[-1]["price"], float(df["Low"].iloc[-60:].min())) if sw_l else None
        pd_zone = premium_discount(price, hi, lo)

    active_obs = [o for o in obs if o["status"] != "invalidated"]
    demand = sorted([o for o in active_obs if o["type"] == "bullish" and o["top"] <= price * 1.02], key=lambda o: -o["top"])[:3]
    supply = sorted([o for o in active_obs if o["type"] == "bearish" and o["bottom"] >= price * 0.98], key=lambda o: o["bottom"])[:3]
    open_gaps = [g for g in gaps if g["status"] != "filled"]
    gaps_below = sorted([g for g in open_gaps if g["top"] <= price], key=lambda g: -g["top"])[:3]
    gaps_above = sorted([g for g in open_gaps if g["bottom"] >= price], key=lambda g: g["bottom"])[:3]
    bsl = sorted([p for p in liq["pools"] if p["side"] == "buy-side" and not p["taken"] and p["level"] > price], key=lambda p: p["level"])[:3]
    ssl = sorted([p for p in liq["pools"] if p["side"] == "sell-side" and not p["taken"] and p["level"] < price], key=lambda p: -p["level"])[:3]

    # bias score -100..100 from structure, zone, sweeps and nearby zones
    score = 0
    last_ev = ext["events"][-1] if ext["events"] else None
    if ext["trend"] == "bullish":
        score += 35
    elif ext["trend"] == "bearish":
        score -= 35
    if inn["trend"] == "bullish":
        score += 15
    elif inn["trend"] == "bearish":
        score -= 15
    if last_ev and last_ev["type"] == "CHoCH" and last_ev["i"] >= len(df) - 15:
        score += 10 if last_ev["dir"] == "bull" else -10
    if pd_zone:
        if pd_zone["zone"] == "discount" and ext["trend"] == "bullish":
            score += 15
        elif pd_zone["zone"] == "premium" and ext["trend"] == "bearish":
            score -= 15
        elif pd_zone["zone"] == "premium" and ext["trend"] == "bullish":
            score -= 5
        elif pd_zone["zone"] == "discount" and ext["trend"] == "bearish":
            score += 5
    for s in liq["sweeps"][-2:]:
        score += 8 if s["side"] == "sell-side" else -8
    if demand and (price - demand[0]["top"]) / price < 0.03:
        score += 7
    if supply and (supply[0]["bottom"] - price) / price < 0.03:
        score -= 7
    score = max(-100, min(100, score))
    bias = "bullish" if score >= 25 else "bearish" if score <= -25 else "neutral"

    summary = [f"External structure {ext['trend']}" + (f" (last {last_ev['type']} {last_ev['dir']} at {last_ev['level']} on {last_ev['date']})" if last_ev else ""),
               f"Internal structure {inn['trend']}"]
    if pd_zone:
        summary.append(f"Price in {pd_zone['zone']} ({pd_zone['position_pct']}% of range {pd_zone['range_low']}-{pd_zone['range_high']})")
    if demand:
        summary.append(f"Nearest demand OB {demand[0]['bottom']}-{demand[0]['top']} ({demand[0]['status']})")
    if supply:
        summary.append(f"Nearest supply OB {supply[0]['bottom']}-{supply[0]['top']} ({supply[0]['status']})")
    if bsl:
        summary.append(f"Buy-side liquidity resting at {bsl[0]['level']}")
    if ssl:
        summary.append(f"Sell-side liquidity resting at {ssl[0]['level']}")
    if liq["sweeps"]:
        s = liq["sweeps"][-1]
        summary.append(f"Last sweep {s['date']}: {s['meaning']} at {s['level']}")

    return {"available": True, "price": round(price, 2), "atr": round(atr_now, 2), "candles": len(df),
            "bias": bias, "bias_score": score, "summary": summary,
            "external": {"trend": ext["trend"], "events": ext["events"][-8:]},
            "internal": {"trend": inn["trend"], "events": inn["events"][-8:]},
            "swings": ext["swings"][-20:],
            "order_blocks": {"demand": demand, "supply": supply, "all": obs[:12]},
            "fvg": {"below": gaps_below, "above": gaps_above, "open_count": len(open_gaps), "all": gaps[-15:]},
            "liquidity": {"buy_side": bsl, "sell_side": ssl, "pools": liq["pools"][-12:], "reference": liq["reference_levels"], "sweeps": liq["sweeps"]},
            "premium_discount": pd_zone,
            "method": "Swings confirmed after 5 candles (external) / 2 (internal); breaks on close; FVG >= 0.15 ATR; equal levels within 0.25 ATR."}
