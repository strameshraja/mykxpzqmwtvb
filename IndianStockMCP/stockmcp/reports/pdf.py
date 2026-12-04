"""PDF reports (reportlab, no other dependency): one stock, one sector, or the overall market view.
All three return the PDF as bytes."""
import io
import re

from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#14213d")
INK = colors.HexColor("#1f2937")
MUTED = colors.HexColor("#6b7280")
LINE = colors.HexColor("#d9dee7")
BAND = colors.HexColor("#f3f5f9")
GREEN = colors.HexColor("#15803d")
RED = colors.HexColor("#b91c1c")
AMBER = colors.HexColor("#b45309")
BLUE = colors.HexColor("#1d4ed8")
PURPLE = colors.HexColor("#6d28d9")
INDIGO = colors.HexColor("#1e1b4b")
PINK = colors.HexColor("#db2777")
TEAL = colors.HexColor("#0f766e")
ORANGE = colors.HexColor("#ea580c")
HEAD = colors.HexColor("#3b1f7a")          # table header
ZEBRA = colors.HexColor("#f6f4ff")
# each KPI card / section banner takes the next colour (tint, strong)
ACCENTS = [("#eef2ff", "#4338ca"), ("#ecfdf5", "#047857"), ("#fff7ed", "#c2410c"), ("#fdf2f8", "#be185d"), ("#f0f9ff", "#0369a1"), ("#f5f3ff", "#6d28d9")]
SITE = "strameshraja.com"

_ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=_ss["Title"], fontName="Helvetica-Bold", fontSize=19, leading=23, textColor=colors.HexColor("#3b0764"), alignment=TA_LEFT, spaceAfter=2)
H2 = ParagraphStyle("h2", parent=_ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=NAVY, spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("body", parent=_ss["BodyText"], fontName="Helvetica", fontSize=8.8, leading=12, textColor=INK)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.2, leading=9.5, textColor=MUTED)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=7.6, leading=9.4)


def _esc(s):
    return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("₹", "Rs ")


def n(x, nd=2, suffix=""):
    if x is None or x == "":
        return "-"
    if isinstance(x, bool):
        return "Yes" if x else "No"
    if isinstance(x, (int, float)):
        if abs(x) >= 1e5 and nd <= 2:
            return f"{x:,.0f}{suffix}"
        return f"{x:,.{nd}f}{suffix}"
    return _esc(x)


def pct(x, nd=1):
    return "-" if x is None else f"{x:+.{nd}f}%" if isinstance(x, (int, float)) else _esc(x)


def _score_color(v, invert=False):
    if not isinstance(v, (int, float)):
        return MUTED
    good = v >= 60 if not invert else v < 25
    bad = v < 40 if not invert else v >= 50
    return GREEN if good else RED if bad else AMBER


def table(rows, widths, header=True, align_right_from=1, zebra=True, font=7.6):
    data = [[Paragraph(c, CELL) if isinstance(c, str) and ("<" in c or "&amp;" in c or "&lt;" in c or len(c) > 28) else c for c in r] for r in rows]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    st = [("FONT", (0, 0), (-1, -1), "Helvetica", font), ("TEXTCOLOR", (0, 0), (-1, -1), INK),
          ("GRID", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]
    if align_right_from is not None:
        st.append(("ALIGN", (align_right_from, 1 if header else 0), (-1, -1), "RIGHT"))
    if header:
        st += [("BACKGROUND", (0, 0), (-1, 0), HEAD), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", font)]
    if zebra:
        for i in range(1 if header else 0, len(rows)):
            if i % 2 == 0:
                st.append(("BACKGROUND", (0, i), (-1, i), ZEBRA))
    t.setStyle(TableStyle(st))
    return t


def cards(items, width):
    """Row of KPI boxes: [(label, value, color)]."""
    w = width / len(items)
    cells, st = [[]], [("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    for i, (lbl, val, c) in enumerate(items):
        tint, strong = ACCENTS[i % len(ACCENTS)]
        vc = c.hexval()[2:] if c not in (INK,) else strong[1:]
        cells[0].append(Paragraph(f'<font size="6.8" color="{strong}"><b>{_esc(lbl).upper()}</b></font><br/><font size="12.5" color="#{vc}"><b>{_esc(val)}</b></font>', BODY))
        st += [("BACKGROUND", (i, 0), (i, 0), colors.HexColor(tint)), ("LINEABOVE", (i, 0), (i, 0), 2.6, colors.HexColor(strong)),
               ("LINEAFTER", (i, 0), (i, 0), 3, colors.white)]
    t = Table(cells, colWidths=[w] * len(items))
    t.setStyle(TableStyle(st))
    return t


_SEC_N = [0]


def sec(text):
    """Coloured section banner (the colour moves on with every section)."""
    tint, strong = ACCENTS[_SEC_N[0] % len(ACCENTS)]
    _SEC_N[0] += 1
    t = Table([["", Paragraph(f'<font color="{strong}" size="11"><b>{_esc(text)}</b></font>', BODY)]], colWidths=[3.2 * mm, W - 3.2 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, 0), colors.HexColor(strong)), ("BACKGROUND", (1, 0), (1, 0), colors.HexColor(tint)),
                           ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (1, 0), (1, 0), 7)]))
    return KeepTogether([Spacer(1, 9), t, Spacer(1, 4)])


def price_chart(ch, smc=None, width=180 * mm, height=66 * mm, bars_n=180):
    """Daily candles (last ~9 months) with SMA50 / SMA200, demand (green) / supply (red) order blocks, open FVGs and liquidity levels."""
    d = Drawing(width, height)
    n_all = len(ch.get("c") or [])
    if n_all < 5:
        d.add(String(4, height / 2, "Not enough price data for a chart", fontSize=8, fillColor=MUTED))
        return d
    off = max(0, n_all - bars_n)
    cut = {k: (ch.get(k) or [])[off:] for k in ("d", "o", "h", "l", "c", "sma50", "sma200")}
    n = len(cut["c"])
    pad_l, pad_r, pad_b, pad_t = 34, 8, 14, 16
    every = [v for k in ("l", "h", "sma50", "sma200") for v in cut[k] if v is not None]
    lo, hi = min(every), max(every)
    zones = []
    if smc and smc.get("available"):
        for o in (smc.get("order_blocks") or {}).get("demand", []):
            zones.append((o["bottom"], o["top"], colors.Color(0.08, 0.5, 0.24, alpha=0.16), "Demand OB"))
        for o in (smc.get("order_blocks") or {}).get("supply", []):
            zones.append((o["bottom"], o["top"], colors.Color(0.72, 0.11, 0.11, alpha=0.14), "Supply OB"))
        for g in (smc.get("fvg") or {}).get("below", [])[:2] + (smc.get("fvg") or {}).get("above", [])[:2]:
            zones.append((g["bottom"], g["top"], colors.Color(0.11, 0.3, 0.85, alpha=0.12), "FVG"))
    span = (hi - lo) or 1
    lo -= span * 0.04
    hi += span * 0.04
    pw, ph = width - pad_l - pad_r, height - pad_b - pad_t
    step = pw / n
    X = lambda i: pad_l + step * (i + 0.5)  # noqa: E731
    Y = lambda v: pad_b + ph * (v - lo) / (hi - lo)  # noqa: E731
    d.add(Rect(pad_l, pad_b, pw, ph, strokeColor=LINE, fillColor=colors.white, strokeWidth=0.4))
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        d.add(Line(pad_l, Y(v), pad_l + pw, Y(v), strokeColor=LINE, strokeWidth=0.3))
        d.add(String(2, Y(v) - 2.5, f"{v:,.0f}", fontSize=6, fillColor=MUTED))
    for b, t, c, _ in zones:
        if t < lo or b > hi:
            continue
        d.add(Rect(pad_l, Y(max(b, lo)), pw, max(0.8, Y(min(t, hi)) - Y(max(b, lo))), fillColor=c, strokeColor=None))
    up_c, dn_c = colors.HexColor("#16a34a"), colors.HexColor("#dc2626")
    bw = max(0.6, step * 0.62)
    for i in range(n):
        o_, h_, l_, c_ = cut["o"][i], cut["h"][i], cut["l"][i], cut["c"][i]
        if None in (o_, h_, l_, c_):
            continue
        col = up_c if c_ >= o_ else dn_c
        d.add(Line(X(i), Y(l_), X(i), Y(h_), strokeColor=col, strokeWidth=0.45))
        d.add(Rect(X(i) - bw / 2, Y(min(o_, c_)), bw, max(0.5, abs(Y(c_) - Y(o_))), fillColor=col, strokeColor=None))
    for key, col, wdt in (("sma200", AMBER, 0.8), ("sma50", BLUE, 0.8)):
        pts = []
        for i, v in enumerate(cut[key]):
            if v is None:
                if len(pts) >= 4:
                    d.add(PolyLine(pts, strokeColor=col, strokeWidth=wdt))
                pts = []
                continue
            pts += [X(i), Y(v)]
        if len(pts) >= 4:
            d.add(PolyLine(pts, strokeColor=col, strokeWidth=wdt))
    if smc and smc.get("available"):
        liq = smc.get("liquidity") or {}
        for p in (liq.get("buy_side") or [])[:1] + (liq.get("sell_side") or [])[:1]:
            if lo <= p["level"] <= hi:
                d.add(Line(pad_l, Y(p["level"]), pad_l + pw, Y(p["level"]), strokeColor=colors.HexColor("#7c3aed"), strokeWidth=0.6, strokeDashArray=[2, 2]))
    dates = cut["d"]
    for k in (0, n // 2, n - 1):
        d.add(String(min(max(X(k) - 14, pad_l), pad_l + pw - 30), 3, dates[k], fontSize=6, fillColor=MUTED))
    lx = pad_l + 4
    for lbl, col in (("Up candle", up_c), ("Down candle", dn_c), ("SMA50", BLUE), ("SMA200", AMBER), ("Demand OB", GREEN), ("Supply OB", RED), ("FVG", colors.HexColor("#1d4ed8")), ("Liquidity", colors.HexColor("#7c3aed"))):
        d.add(Rect(lx, height - 9, 6, 4, fillColor=col, strokeColor=None))
        d.add(String(lx + 8, height - 9, lbl, fontSize=6, fillColor=INK))
        lx += 8 + len(lbl) * 3.4 + 8
    return d


def bars(vals, labels, width=85 * mm, height=38 * mm, color=PURPLE, title=""):
    d = Drawing(width, height)
    v = [x if isinstance(x, (int, float)) else 0 for x in vals]
    if not v:
        return d
    top = max(max(v), 0) or 1
    bot = min(min(v), 0)
    rng = (top - bot) or 1
    pad_b, pad_t = 12, 12
    ph = height - pad_b - pad_t
    bw = width / max(1, len(v)) * 0.62
    zero = pad_b + ph * (0 - bot) / rng
    d.add(String(0, height - 8, title, fontSize=7, fillColor=INK, fontName="Helvetica-Bold"))
    for i, x in enumerate(v):
        cx = width * (i + 0.5) / len(v)
        y = pad_b + ph * (x - bot) / rng
        d.add(Rect(cx - bw / 2, min(y, zero), bw, abs(y - zero) or 0.5, fillColor=(RED if x < 0 else color), strokeColor=None))
        d.add(String(cx - bw / 2, 2, str(labels[i])[:6], fontSize=6, fillColor=MUTED))
        d.add(String(cx - bw / 2, max(y, zero) + 1.5, f"{x:,.0f}" if abs(x) >= 100 else f"{x:.1f}", fontSize=5.6, fillColor=INK))
    return d


def _band(canv, x, y, w, h, cols, pos):
    """A horizontal colour gradient limited to one rectangle (a gradient alone would fill the whole page)."""
    canv.saveState()
    path = canv.beginPath()
    path.rect(x, y, w, h)
    canv.clipPath(path, stroke=0, fill=0)
    try:
        canv.linearGradient(x, y, x + w, y, cols, pos, extend=False)
    except Exception:  # noqa: BLE001 - old reportlab: one colour
        canv.setFillColor(cols[1])
        canv.rect(x, y, w, h, stroke=0, fill=1)
    canv.restoreState()


def _page(title, kind="Stock Analyzer"):
    """Every page: diagonal strameshraja.com watermark, gradient header band with the STRAMESHRAJA mark, gradient footer band."""
    def draw(canv, doc):
        pw_, ph_ = A4
        canv.saveState()
        # watermark (drawn first, so the content sits on top of it)
        canv.saveState()
        canv.setFillColor(colors.Color(0.55, 0.57, 0.62, alpha=0.08))   # very light grey: sits behind the content and never hides it
        canv.setFont("Helvetica-Bold", 58)
        canv.translate(pw_ / 2, ph_ / 2)
        canv.rotate(38)
        canv.drawCentredString(0, 0, SITE)
        canv.setFont("Helvetica-Bold", 30)
        canv.drawCentredString(0, -120, SITE)
        canv.drawCentredString(0, 120, SITE)
        canv.restoreState()
        # header band
        hh = 20 * mm
        y0 = ph_ - hh
        _band(canv, 0, y0, pw_, hh, (INDIGO, PURPLE, PINK), (0, 0.6, 1))
        canv.setFillColor(colors.HexColor("#f59e0b"))
        canv.rect(0, y0 - 1.2 * mm, pw_, 1.2 * mm, stroke=0, fill=1)
        cx, cy = 15 * mm + 5 * mm, y0 + hh / 2
        canv.setFillColor(colors.white)
        canv.circle(cx, cy, 5 * mm, stroke=0, fill=1)
        canv.setFillColor(colors.HexColor("#16a34a"))
        canv.setFont("Helvetica-Bold", 15)
        canv.drawCentredString(cx, cy - 5.2, "S")
        canv.setFillColor(colors.white)
        canv.setFont("Helvetica-Bold", 15)
        canv.drawString(cx + 8 * mm, cy + 1.2, "STRAMESHRAJA")
        canv.setFont("Helvetica", 7.5)
        canv.drawString(cx + 8 * mm, cy - 8, f"{kind} · NSE / BSE research")
        canv.setFont("Helvetica-Bold", 9)
        canv.drawRightString(pw_ - 15 * mm, cy + 1.2, SITE)
        canv.setFont("Helvetica", 7)
        canv.drawRightString(pw_ - 15 * mm, cy - 8, title[:70])
        # footer band
        fh = 11 * mm
        _band(canv, 0, 0, pw_, fh, (PINK, PURPLE, INDIGO), (0, 0.4, 1))
        canv.setFillColor(colors.white)
        canv.setFont("Helvetica-Bold", 7.5)
        canv.drawString(15 * mm, 4.2 * mm, f"{SITE}  ·  STRAMESHRAJA")
        canv.setFont("Helvetica", 7)
        canv.drawCentredString(pw_ / 2 + 8 * mm, 4.2 * mm, "Research aid only - not investment advice")
        canv.setFont("Helvetica-Bold", 7.5)
        canv.drawRightString(pw_ - 15 * mm, 4.2 * mm, f"Page {doc.page}")
        canv.restoreState()
    return draw


def _footer(title):   # kept for callers of the old name
    return _page(title)


def _doc(buf, title):
    _SEC_N[0] = 0
    return SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=27 * mm, bottomMargin=17 * mm,
                             title=title, author="STRAMESHRAJA Stock Analyzer", subject=SITE)


W = A4[0] - 30 * mm


def _paras(text):
    out = []
    for block in re.split(r"\n\s*\n", text or ""):
        block = block.strip()
        if not block:
            continue
        b = _esc(block).replace("\n", "<br/>")
        b = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", b)
        b = re.sub(r"^#+\s*(.+?)(<br/>|$)", r"<b>\1</b>\2", b)
        out.append(Paragraph(b, BODY))
        out.append(Spacer(1, 3))
    return out


# ---------------- stock ----------------
def stock_pdf(r: dict) -> bytes:
    buf = io.BytesIO()
    title = f"{r.get('name')} ({r.get('symbol')})"
    doc = _doc(buf, title)
    a = r.get("analysis") or {}
    sc, rk = a.get("score") or {}, a.get("risk") or {}
    t = r.get("technical") or {}
    f = r.get("fundamentals") or {}
    q = r.get("quote") or {}
    el = [Paragraph(_esc(title), H1),
          Paragraph(f"{_esc(r.get('exchange'))} · {_esc(r.get('sector') or '-')} · {_esc(r.get('industry') or '')} · generated {_esc(r.get('generated_at'))}", SMALL),
          Spacer(1, 4),
          Paragraph('<font color="#b91c1c"><b>Research aid only - not investment advice. Verify with audited filings and exchange data before acting.</b></font>',
                    ParagraphStyle("disc", parent=BODY, fontSize=8.6, borderColor=RED, borderWidth=0.8, borderPadding=4, backColor=colors.HexColor("#fdecec"))),
          Spacer(1, 8),
          cards([("Price", n(t.get("latest_close")), INK), ("1Y return", pct(t.get("return_1y_pct")), _score_color(60 if (t.get("return_1y_pct") or 0) > 0 else 30)),
                 ("Score", f"{n(sc.get('overall'), 1)} {sc.get('label') or ''}", _score_color(sc.get("overall"))),
                 ("Risk", f"{rk.get('score', '-')} {rk.get('grade', '')}", _score_color(rk.get("score"), invert=True)),
                 ("P/E (sector)", f"{n(q.get('symbol_pe') or f.get('trailing_pe'), 1)} ({n(q.get('sector_pe'), 1)})", INK),
                 ("Mkt cap", f"{n(f.get('market_cap_cr'), 0)} cr" if f.get("market_cap_cr") else "-", INK)], W),
          Spacer(1, 6)]
    subs = sc.get("subscores") or {}
    el.append(table([["Quality", "Growth", "Valuation", "Ownership", "Momentum", "SMC", "Raw score", "Risk penalty", "Coverage"],
                     [n(subs.get("quality"), 0), n(subs.get("growth"), 0), n(subs.get("valuation"), 0), n(subs.get("ownership"), 0),
                      n(subs.get("momentum"), 0), n(subs.get("smc"), 0), n(sc.get("raw"), 1), f"-{n(sc.get('risk_penalty'), 1)}",
                      f"{sc.get('coverage_pct', '-')}% ({sc.get('confidence', '-')})"]], [W / 9] * 9, align_right_from=0))
    el.append(sec("Summary"))
    el.append(Paragraph(f"<i>{_esc(a.get('narrative_source'))}</i>", SMALL))
    el += _paras(a.get("narrative"))
    el.append(sec("Price, order blocks, fair value gaps and liquidity (1 year)"))
    el.append(price_chart(r.get("chart") or {}, r.get("smc")))

    # technicals
    el.append(sec("Technicals"))
    el.append(table([["RSI 14", "SMA 50", "SMA 200", "MACD", "ATR %", "52W H / L", "Off 52W H", "Volatility", "Max DD 1Y", "Traded value"],
                     [n(t.get("rsi14"), 1), n(t.get("sma50")), n(t.get("sma200")), t.get("macd_state", "-"), n(t.get("atr_pct"), 2, "%"),
                      f"{n(t.get('high_52w'))} / {n(t.get('low_52w'))}", pct(t.get("from_52w_high_pct")), n(t.get("volatility_annual_pct"), 1, "%"),
                      pct(t.get("max_drawdown_1y_pct")), f"{n(t.get('avg_traded_value_cr'))} cr"]], [W / 10] * 10, align_right_from=0, font=7))
    ret = [["1W", "1M", "3M", "6M", "1Y"], [pct(t.get(k)) for k in ("return_1w_pct", "return_1m_pct", "return_3m_pct", "return_6m_pct", "return_1y_pct")]]
    el.append(Spacer(1, 3))
    el.append(table(ret, [W / 5] * 5, align_right_from=0))

    # financials
    fin = r.get("financials") or {}
    el.append(sec("Five-year financial statement analysis"))
    if fin.get("available"):
        el.append(Paragraph(_esc(fin.get("years_label")) + (" · " + _esc(fin["note"]) if fin.get("note") else "") + (" · financial-sector company: leverage ratios not applied" if fin.get("financial_sector") else ""), SMALL))
        yrs = fin.get("annual") or []
        hdr = ["Rs crore / ratio"] + [y["fy"] for y in yrs]
        rows_def = [("Revenue", "revenue_cr", 0), ("EBITDA", "ebitda_cr", 0), ("Net profit", "net_income_cr", 0), ("EPS", "eps", 2),
                    ("Operating cash flow", "cfo_cr", 0), ("Free cash flow", "fcf_cr", 0), ("Total debt", "total_debt_cr", 0),
                    ("OPM %", "opm_pct", 1), ("NPM %", "npm_pct", 1), ("ROE %", "roe_pct", 1), ("ROCE %", "roce_pct", 1),
                    ("Debt / equity", "debt_to_equity", 2), ("Interest cover", "interest_coverage", 1), ("CFO / PAT", "cfo_to_pat", 2),
                    ("Receivable days", "receivable_days", 0)]
        body = [hdr] + [[lbl] + [n(y.get(k), nd) for y in yrs] for lbl, k, nd in rows_def if any(y.get(k) is not None for y in yrs)]
        el.append(table(body, [44 * mm] + [(W - 44 * mm) / max(1, len(yrs))] * len(yrs)))
        g, s = fin.get("growth") or {}, fin.get("summary") or {}
        el.append(Spacer(1, 4))
        el.append(table([[f"Revenue CAGR {g.get('label')}", f"Profit CAGR {g.get('label')}", f"EPS CAGR {g.get('label')}", "Avg ROE", "Avg ROCE", "3Y CFO > PAT", "Piotroski"],
                         [pct(g.get("revenue_cagr_pct")), pct(g.get("net_income_cagr_pct")), pct(g.get("eps_cagr_pct")), n(s.get("avg_roe_pct"), 1, "%"),
                          n(s.get("avg_roce_pct"), 1, "%"), n(s.get("cfo_3y_gt_net_income_3y")),
                          f"{(fin.get('piotroski') or {}).get('score', '-')}/9" if fin.get("piotroski") else "n/a"]], [W / 7] * 7, align_right_from=0))
        rev = [y.get("revenue_cr") for y in yrs]
        np_ = [y.get("net_income_cr") for y in yrs]
        el.append(Spacer(1, 4))
        el.append(Table([[bars(rev, [y["fy"] for y in yrs], title="Revenue (Rs cr)"), bars(np_, [y["fy"] for y in yrs], color=GREEN, title="Net profit (Rs cr)")]], colWidths=[W / 2, W / 2]))
        el += _flag_lists(fin.get("positives"), fin.get("red_flags"))
    else:
        el.append(Paragraph(_esc(fin.get("note") or "Not available."), BODY))

    # ownership
    own = r.get("ownership") or {}
    el.append(sec("Promoter holding, pledge and institutional holding"))
    if own.get("available"):
        pr, pl, ins = own.get("promoter") or {}, own.get("pledge") or {}, own.get("institutions") or {}
        el.append(cards([("Promoter", n(pr.get("latest_pct"), 2, "%"), INK), ("Promoter 1Y chg", pct(pr.get("change_1y"), 2), INK),
                         ("Pledged (of promoter)", n(pl.get("pledged_pct_of_promoter"), 2, "%"), RED if (pl.get("pledged_pct_of_promoter") or 0) > 0 else GREEN),
                         ("FII", n(ins.get("fii_pct"), 2, "%"), INK), ("DII", n(ins.get("dii_pct"), 2, "%"), INK), ("Mutual funds", n(ins.get("mf_pct"), 2, "%"), INK)], W))
        el.append(Paragraph(_esc(ins.get("signal") or ""), SMALL))
        hist = own.get("history") or []
        if hist:
            el.append(Spacer(1, 3))
            el.append(table([["Quarter", "Promoter %", "Public %", "FII %", "DII %", "MF %"]] +
                            [[h.get("date") or "-", n(h.get("promoter")), n(h.get("public")), n(h.get("fii")), n(h.get("dii")), n(h.get("mutual_funds"))] for h in hist[:8]],
                            [W * 0.25] + [W * 0.15] * 5))
        if pl.get("note"):
            el.append(Paragraph(_esc(pl["note"]), SMALL))
        el += _flag_lists(own.get("positives"), own.get("red_flags"))
        el.append(Paragraph("Sources: " + _esc(", ".join(own.get("sources") or [])), SMALL))
    else:
        el.append(Paragraph(_esc(own.get("note") or "Not available."), BODY))

    # SMC
    smc = r.get("smc") or {}
    el.append(sec("Smart Money Concepts - structure, liquidity and imbalance"))
    if smc.get("available"):
        pdz = smc.get("premium_discount") or {}
        wk = r.get("smc_weekly") or {}
        el.append(cards([("Daily bias", f"{smc.get('bias')} ({smc.get('bias_score')})", _score_color((smc.get("bias_score") or 0) / 2 + 50)),
                         ("Weekly bias", f"{wk.get('bias', '-')} ({wk.get('bias_score', '-')})", _score_color(((wk.get("bias_score") or 0) / 2 + 50) if wk else None)),
                         ("Zone", f"{pdz.get('zone', '-')} {pdz.get('position_pct', '')}%", INK),
                         ("Equilibrium", n(pdz.get("equilibrium")), INK), ("Open FVGs", str((smc.get("fvg") or {}).get("open_count", "-")), INK)], W))
        el.append(Spacer(1, 3))
        for s in smc.get("summary") or []:
            el.append(Paragraph("• " + _esc(s), BODY))
        lv = []
        for o in (smc.get("order_blocks") or {}).get("supply", []):
            lv.append(["Supply order block", f"{n(o['bottom'])} - {n(o['top'])}", o["status"], o["date"]])
        for g in (smc.get("fvg") or {}).get("above", []):
            lv.append([f"{g['type'].title()} FVG (above)", f"{n(g['bottom'])} - {n(g['top'])}", f"{g['status']} {g['filled_pct']}%", g["date"]])
        for p in (smc.get("liquidity") or {}).get("buy_side", []):
            lv.append(["Buy-side liquidity (" + p["kind"] + ")", n(p["level"]), f"{p['touches']} touches", p["last_date"]])
        lv.append(["Current price", n(smc.get("price")), "", ""])
        for p in (smc.get("liquidity") or {}).get("sell_side", []):
            lv.append(["Sell-side liquidity (" + p["kind"] + ")", n(p["level"]), f"{p['touches']} touches", p["last_date"]])
        for g in (smc.get("fvg") or {}).get("below", []):
            lv.append([f"{g['type'].title()} FVG (below)", f"{n(g['bottom'])} - {n(g['top'])}", f"{g['status']} {g['filled_pct']}%", g["date"]])
        for o in (smc.get("order_blocks") or {}).get("demand", []):
            lv.append(["Demand order block", f"{n(o['bottom'])} - {n(o['top'])}", o["status"], o["date"]])
        el.append(Spacer(1, 3))
        el.append(table([["Level (top = above price)", "Price", "Status", "Formed"]] + lv, [W * 0.38, W * 0.26, W * 0.18, W * 0.18]))
        refs = (smc.get("liquidity") or {}).get("reference") or []
        if refs:
            el.append(Spacer(1, 3))
            el.append(table([[x["name"] for x in refs], [f"{n(x['level'])} ({pct(x['distance_pct'])})" for x in refs]], [W / len(refs)] * len(refs), align_right_from=0, font=6.8))
        ev = (smc.get("external") or {}).get("events") or []
        if ev:
            el.append(Spacer(1, 3))
            el.append(table([["Date", "Event", "Direction", "Level broken"]] + [[e["date"], e["type"], e["dir"], n(e["level"])] for e in ev[-6:]], [W / 4] * 4))
        el.append(Paragraph(_esc(smc.get("method")), SMALL))

    # risk + screen
    el.append(sec("Risk report"))
    el.append(Paragraph(f"Risk score <b>{rk.get('score', '-')}/100 ({_esc(rk.get('grade', '-'))})</b>", BODY))
    if rk.get("reasons"):
        el.append(table([["Points", "Reason"]] + [[str(x["points"]), _esc(x["reason"])] for x in rk["reasons"]], [20 * mm, W - 20 * mm], align_right_from=None))
    else:
        el.append(Paragraph("No risk flags were triggered by the available data.", BODY))
    scr = r.get("screen")
    if scr:
        el.append(sec("Quality screen (8 rules)"))
        el.append(table([["Rule", "Result"]] + [[k.replace("_", " "), "pass" if v else ("fail" if v is False else "no data")] for k, v in (scr.get("checks") or {}).items()],
                        [W * 0.7, W * 0.3], align_right_from=None))
        el.append(Paragraph(_esc(scr.get("note")), SMALL))
    el.append(Spacer(1, 8))
    el.append(Paragraph("Data sources: " + _esc("; ".join(r.get("sources") or [])), SMALL))
    el.append(Paragraph(_esc(a.get("disclaimer") or ""), SMALL))
    doc.build(el, onFirstPage=_page(title, "Stock analysis"), onLaterPages=_page(title, "Stock analysis"))
    return buf.getvalue()


def _flag_lists(pos, neg):
    out = []
    if pos or neg:
        cells = [[Paragraph("<b>Strengths</b><br/>" + ("<br/>".join("+ " + _esc(x) for x in pos) if pos else "None found"), BODY),
                  Paragraph("<b>Red flags</b><br/>" + ("<br/>".join("- " + _esc(x) for x in neg) if neg else "None found"), BODY)]]
        t = Table(cells, colWidths=[W / 2, W / 2])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (0, 0), 0.4, GREEN), ("BOX", (1, 0), (1, 0), 0.4, RED),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        out += [Spacer(1, 4), t]
    return out


def _stock_rows(rows, deep=False):
    hdr = ["#", "Stock", "Sector", "Price", "1D", "1M", "1Y", "RSI", "SMC", "Score", "Risk"]
    body = [hdr]
    for i, r in enumerate(rows, 1):
        body.append([str(r.get("rank") or i), _esc(r.get("symbol")), _esc((r.get("sector") or "-")[:22]), n(r.get("price")), pct(r.get("chg_1d_pct")),
                     pct(r.get("return_1m_pct")), pct(r.get("return_1y_pct")), n(r.get("rsi14"), 0), _esc(r.get("smc_bias") or "-"),
                     f"{n(r.get('score'), 1)} {r.get('label') or ''}", f"{r.get('risk_score', '-')} {r.get('risk_grade') or ''}"])
    return table(body, [8 * mm, 22 * mm, 34 * mm, 16 * mm, 13 * mm, 13 * mm, 14 * mm, 10 * mm, 15 * mm, 18 * mm, W - 163 * mm], font=6.8, align_right_from=3)


def sector_pdf(s: dict) -> bytes:
    buf = io.BytesIO()
    title = f"Sector report - {s.get('sector')}"
    doc = _doc(buf, title)
    b, m = s.get("breadth") or {}, s.get("medians") or {}
    el = [Paragraph(_esc(title), H1), Paragraph(f"Universe {_esc(s.get('scope'))} · generated {_esc(s.get('generated_at'))}", SMALL), Spacer(1, 6),
          cards([("Stocks", str(b.get("stocks", "-")), INK), ("Adv / Dec", f"{b.get('advancing', '-')} / {b.get('declining', '-')}", INK),
                 ("Above 200 DMA", f"{b.get('above_sma200_pct', '-')}%", INK), ("Median 1M", pct(m.get("return_1m_pct")), INK),
                 ("Median P/E", n(m.get("pe"), 1), INK), ("Median score", n(m.get("score"), 1), _score_color(m.get("score")))], W),
          Spacer(1, 4), Paragraph(f"SMC: {b.get('smc_bullish', 0)} bullish, {b.get('smc_bearish', 0)} bearish · median ROE {n(m.get('roe_pct'), 1)}% · median 1Y {pct(m.get('return_1y_pct'))} · median risk {n(m.get('risk_score'), 0)}", BODY),
          sec("Stocks ranked by score"), _stock_rows(s.get("stocks") or [])]
    if s.get("missing"):
        el.append(Paragraph("No data: " + _esc(", ".join(s["missing"])), SMALL))
    el.append(Spacer(1, 6))
    el.append(Paragraph(_esc(s.get("note") or ""), SMALL))
    el.append(Paragraph("Research aid only - not investment advice.", SMALL))
    doc.build(el, onFirstPage=_page(title, "Sector report"), onLaterPages=_page(title, "Sector report"))
    return buf.getvalue()


def insight_day(o):
    """'23 Nov 2026' from the overview's generated_at ('2026-11-23 09:30 IST')."""
    import datetime as _dt
    try:
        return _dt.datetime.strptime(str(o.get("generated_at", ""))[:10], "%Y-%m-%d").strftime("%d %b %Y")
    except ValueError:
        return _dt.date.today().strftime("%d %b %Y")


def insight_title(o):
    return f"Market insight for today - {insight_day(o)}"


def insight_filename(o):
    return f"Market_insight_for_today_{insight_day(o).replace(' ', '-')}.pdf"


def overview_pdf(o: dict, ranking: dict | None = None) -> bytes:
    buf = io.BytesIO()
    title = insight_title(o)
    doc = _doc(buf, title)
    b = o.get("breadth") or {}
    el = [Paragraph(_esc(title), H1), Paragraph(f"{_esc(o.get('scope'))} market view · generated {_esc(o.get('generated_at'))} · universe: {(o.get('universe') or {}).get('total', '-')} listed stocks known", SMALL), Spacer(1, 6),
          cards([("Stocks", str(b.get("stocks", "-")), INK), ("Advancing", str(b.get("advancing", "-")), GREEN), ("Declining", str(b.get("declining", "-")), RED),
                 ("Above 50 DMA", f"{b.get('above_sma50_pct', '-')}%", INK), ("Above 200 DMA", f"{b.get('above_sma200_pct', '-')}%", INK),
                 ("SMC bull / bear", f"{b.get('smc_bullish', 0)} / {b.get('smc_bearish', 0)}", INK)], W)]
    if o.get("indices"):
        el.append(sec("Indices"))
        el.append(table([["Index", "Last", "1D", "1M", "1Y"]] + [[i["name"], n(i["last"]), pct(i["chg_1d_pct"]), pct(i["return_1m_pct"]), pct(i["return_1y_pct"])] for i in o["indices"]],
                        [W * 0.36] + [W * 0.16] * 4))
    if o.get("fii_dii"):
        el.append(sec("FII / DII cash market activity (Rs crore, NSE)"))
        el.append(table([["Category", "Date", "Buy", "Sell", "Net"]] + [[_esc(x["category"]), _esc(x["date"]), n(x["buy"]), n(x["sell"]), n(x["net"])] for x in o["fii_dii"]],
                        [W * 0.28, W * 0.18, W * 0.18, W * 0.18, W * 0.18]))
    if o.get("sectors"):
        el.append(sec("Sectors (median of their stocks)"))
        el.append(table([["Sector", "Stocks", "1D", "1M", "3M", "1Y", "> 200 DMA", "Score", "Risk"]] +
                        [[_esc(x["sector"]), str(x["stocks"]), pct(x["chg_1d_pct"]), pct(x["return_1m_pct"]), pct(x["return_3m_pct"]), pct(x["return_1y_pct"]),
                          f"{x['above_sma200_pct']}%", n(x["score"], 1), n(x["risk_score"], 0)] for x in o["sectors"]],
                        [W * 0.28] + [W * 0.09] * 8))
    el.append(sec("Top ranked"))
    el.append(_stock_rows(o.get("top_ranked") or []))
    el.append(sec("Highest risk"))
    el.append(_stock_rows(o.get("highest_risk") or []))
    if ranking and ranking.get("results"):
        el.append(PageBreak())
        el.append(sec("Full ranking (5-year financials + ownership + SMC)"))
        rows = ranking["results"]
        el.append(table([["#", "Stock", "Score", "Risk", "Rev CAGR", "Profit CAGR", "Avg ROE", "Promoter", "Pledge", "FII", "DII", "SMC"]] +
                        [[str(r.get("rank")), _esc(r["symbol"]), f"{n(r.get('score'), 1)}", f"{r.get('risk_score')} {r.get('risk_grade')}", pct(r.get("revenue_cagr_pct")),
                          pct(r.get("profit_cagr_pct")), n(r.get("avg_roe_pct"), 1), n(r.get("promoter_pct"), 1), n(r.get("pledge_pct"), 1),
                          n(r.get("fii_pct"), 1), n(r.get("dii_pct"), 1), _esc(r.get("smc_bias") or "-")] for r in rows],
                        [8 * mm, 22 * mm, 14 * mm, 22 * mm] + [(W - 66 * mm) / 8] * 8, font=6.6))
    el.append(Spacer(1, 8))
    el.append(Paragraph("Score = quality 25%, growth 20%, valuation 15%, ownership 15%, momentum 15%, SMC 10%, minus 0.25 per risk point above 40. Quick scores use prices, company data and SMC; the full ranking adds the 5-year statements and shareholding. Research aid only - not investment advice.", SMALL))
    doc.build(el, onFirstPage=_page(title, "Market insight"), onLaterPages=_page(title, "Market insight"))
    return buf.getvalue()
