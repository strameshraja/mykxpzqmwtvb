import math

import pandas as pd


def _number(value, nd=4):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else round(v, nd)


def analyze(df: pd.DataFrame) -> dict:
    """RSI-14, SMA 20/50/200, EMA20, MACD, ATR-14, returns, 52-week range, volatility, drawdown and liquidity."""
    close = df["Close"].astype(float)
    high, low = df["High"].astype(float), df["Low"].astype(float)
    vol = df["Volume"].astype(float)
    if len(close) < 30:
        raise ValueError("At least 30 daily candles are required for technical analysis.")

    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, float("nan"))
    rsi = 100 - (100 / (1 + rs))
    rsi = rsi.mask((loss == 0) & (gain > 0), 100)
    rsi = rsi.mask((loss == 0) & (gain == 0), 50)

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()

    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    last = float(close.iloc[-1])
    sma50 = close.rolling(50).mean().iloc[-1]
    sma200 = close.rolling(200).mean().iloc[-1] if len(close) >= 200 else float("nan")

    def ret(n):
        return _number((last / float(close.iloc[-n - 1]) - 1) * 100, 2) if len(close) > n else None

    yr = df.iloc[-252:]
    daily = close.pct_change().dropna()
    roll_max = close.cummax()
    dd = (close / roll_max - 1).iloc[-252:]
    avg_val = (close * vol).iloc[-20:].mean()
    return {
        "latest_close": _number(last, 2),
        "sma20": _number(close.rolling(20).mean().iloc[-1], 2),
        "sma50": _number(sma50, 2),
        "sma200": _number(sma200, 2),
        "ema20": _number(close.ewm(span=20, adjust=False).mean().iloc[-1], 2),
        "rsi14": _number(rsi.iloc[-1], 2),
        "macd": _number(macd.iloc[-1]),
        "macd_signal": _number(signal.iloc[-1]),
        "macd_state": "bullish" if macd.iloc[-1] > signal.iloc[-1] else "bearish",
        "atr14": _number(atr.iloc[-1], 2),
        "atr_pct": _number(atr.iloc[-1] / last * 100, 2),
        "trend_vs_sma50": "above" if last > sma50 else "below",
        "trend_vs_sma200": None if math.isnan(sma200) else ("above" if last > sma200 else "below"),
        "return_1w_pct": ret(5), "return_1m_pct": ret(21), "return_3m_pct": ret(63), "return_6m_pct": ret(126), "return_1y_pct": ret(251),
        "high_52w": _number(yr["High"].max(), 2), "low_52w": _number(yr["Low"].min(), 2),
        "from_52w_high_pct": _number((last / yr["High"].max() - 1) * 100, 2),
        "volatility_annual_pct": _number(daily.iloc[-252:].std() * math.sqrt(252) * 100, 2) if len(daily) > 20 else None,
        "max_drawdown_1y_pct": _number(dd.min() * 100, 2),
        "avg_traded_value_cr": _number(avg_val / 1e7, 2),
        "relative_volume": _number(vol.iloc[-1] / vol.iloc[-21:-1].mean(), 2) if len(vol) > 21 and vol.iloc[-21:-1].mean() > 0 else None,
        "data_points": int(len(df)),
        "last_date": pd.Timestamp(df.index[-1]).strftime("%Y-%m-%d"),
    }


def support_resistance(df: pd.DataFrame, window: int = 5) -> dict:
    if window < 2 or window > 20:
        raise ValueError("window must be between 2 and 20")
    highs, lows = df["High"], df["Low"]
    swing_highs, swing_lows = [], []
    for i in range(window, len(df) - window):
        if highs.iloc[i] == highs.iloc[i - window:i + window + 1].max():
            swing_highs.append(float(highs.iloc[i]))
        if lows.iloc[i] == lows.iloc[i - window:i + window + 1].min():
            swing_lows.append(float(lows.iloc[i]))
    return {
        "support_levels": sorted({round(x, 2) for x in swing_lows[-10:]}),
        "resistance_levels": sorted({round(x, 2) for x in swing_highs[-10:]}),
        "method": f"local swing highs/lows, {window}-candle radius",
    }
