# L2D Candle strategy - Forex (last two day candles)

MT5 back test in STRAMESHRAJA (Forex / MT5 page and Strategy Back Test page → "L2D Candle strategy-Forex (MT5)" tab). Server engine: `l2d_run` in app.py; routes `/api/mt5/l2d/backtest` and `/api/mt5/l2d/day` (admin only). The admin picks the trading dates (from / to). Day chart has a candle-by-candle replay.

## Pairs, watch list and live scanner (added 27 Nov 2026)
- Pairs: Gold (XAUUSD), EURUSD, USDJPY, GBPUSD, USDCHF, AUDUSD, USDCAD, NZDUSD (`L2D_PAIRS`). Broker symbol names are resolved automatically (suffixes like EURUSD.m); gold via the gold finder.
- Left-side "L2D watch list" next to the back test: price, % change, today's setups, open / last signal per pair; click a pair to back test it; "Back test all 8 pairs" gives a comparison table.
- Scanner (server thread `l2d-scan`, every 60 s, while "Scan + Telegram alerts" is on and MT5 is connected): runs the same `l2d_run` rules on the latest D1/H4/M15 candles; Telegram alert on a new entry (kind `l2d_signal`) and on its target / SL (kind `l2d_exit`). Alerts only — no orders. Entries older than 3 h are not alerted when the scanner is switched on late. Settings stored in flag `l2d_scan`; route `/api/mt5/l2d/watch`.
- Alert prices: $ for gold and XXXUSD pairs, plain for USDJPY / USDCHF / USDCAD.

## Days
- C1 = day -2, C2 = day -1, C3 = the trading day (broker server days, MT5 D1 candles). Only C1 and C2 are used for marking.

## Case 1 – Continuation (SELL; BUY is the mirror)
- C2 closes below C1's low.
- 4H OB inside C2: the opposite-colour (green) 4H candle that swept the previous 4H high (highest such candle). If none, the 4H candle that made C2's high, if it swept the previous 4H high. OB = that candle's high–low.
- 15 min from C3: price reaches the OB; CHoCH = first 15-min close (setting: or sweep) below the last swing low of the up move into the OB → SELL at the next 15-min open.
- SL = highest high since the OB was reached + buffer. TP = swing low (lowest low since the OB candle, normally C2's low).

## Case 2 – Reversal (BUY; SELL is the mirror)
- C2 sweeps C1's low and closes back above it (not above C1's high).
- 15 min from the sweep: lowest point; CHoCH = close above the last swing high before it; BOS = after a pullback, a close above the high made since the CHoCH.
- OB = the lowest 15-min candle between CHoCH and BOS, in the lower 50% of the move (setting).
- BUY limit at the OB top once C3 has started; SL below the OB + buffer; TP = swing high (higher of C1 / C2 high).

## Common settings (defaults)
- Setup valid 2 days from C3 · swing = 2 candles each side · SL buffer 30 points · min reward 1R · max hold 5 days · one position at a time · MT5 bar spread · 1% risk.
- Fills: stop first when stop and target fall in one candle; reversal limit fill does not count the target in the fill candle.

## Interpretation choices to confirm with Ramesh
- The reversal case requires C2 to actually sweep C1's low (not just close above it).
- The reversal OB is a single 15-min candle (pullback low); the screenshot box looked like a small zone.
- Setups stay valid for 2 days because the example trade triggered the day after C3.
