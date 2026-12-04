//+------------------------------------------------------------------+
//|                                                 CO2_Gold_EA.mq5  |
//|   CO2 Strategy (10-Min Trend / 1-Min Entry) for XAUUSD on MT5    |
//|   Built from "Saran Trading Notes" - educational use only.       |
//+------------------------------------------------------------------+
//| CORE RULES (from the notes, CO2 10M/1M framework):               |
//|  1. New 10-minute candle opens -> mark its running High / Low.   |
//|  2. Skip the first 1-minute candle (the "first 10%").            |
//|  3. 10-min candle colour decides direction (green=buy, red=sell) |
//|  4. BUY  : a 1-min candle CLOSES above the running 10-min high.  |
//|     SELL : a 1-min candle CLOSES below the running 10-min low.   |
//|  5. SL   : opposite side of the current 10-min candle.           |
//|  6. TP   : minimum 1:2 risk-reward.                              |
//|  7. Trail SL with 10-min highs/lows, skipping 1st minute of each |
//|     new 10-min candle before making a decision.                  |
//|  8. Trade only in London / New York kill zones.                  |
//|  9. Risk 1% per trade, stop after 2-3 losses or 3% daily loss,   |
//|     no new trades around high-impact USD news.                   |
//| OPTIONAL FILTERS (from the Gold momentum / MTFA chapters):       |
//|  - Candle strength |C-O|/(H-L) > 0.70 on the breakout candle     |
//|  - Higher-TF trend: price above 20 & 50 EMA, 20 EMA > 50 EMA     |
//|  - ATR expanding, ADX > 25                                        |
//| Attach to an XAUUSD M1 chart.                                     |
//+------------------------------------------------------------------+
#property copyright "CO2 Strategy by Saranraj - EA coded for Ramesh"
#property version   "1.00"
#property description "CO2 10-Min Trend / 1-Min Entry strategy for Gold (XAUUSD)."

#include <Trade/Trade.mqh>

enum ENUM_TRAIL_MODE
  {
   TRAIL_OFF          = 0, // No trailing (fixed SL/TP)
   TRAIL_PREV_10M     = 1, // Trail to previous completed 10-min candle extreme (safer)
   TRAIL_RUNNING_10M  = 2  // Trail to running 10-min candle extreme (literal notes rule)
  };

//--- inputs -----------------------------------------------------------
input group "=== Risk management ==="
input double   InpRiskPercent      = 1.0;    // Risk per trade (% of equity)
input double   InpFixedLot         = 0.0;    // Fixed lot (0 = use risk %)
input double   InpRR               = 2.0;    // Take-profit as multiple of risk (1:RR)
input int      InpMaxLossesPerDay  = 3;      // Stop after this many losing trades per day
input double   InpMaxDailyLossPct  = 3.0;    // Stop after this % daily loss
input int      InpMaxTradesPerDay  = 6;      // Max trades per day
input double   InpMaxSpread        = 0.40;   // Max spread allowed (price units, e.g. 0.40 = $0.40)

input group "=== Stop loss ==="
input double   InpSLBuffer         = 0.20;   // Extra buffer beyond 10-min high/low ($)
input double   InpMinSL            = 1.00;   // Minimum SL distance ($) - widened if smaller
input double   InpMaxSL            = 8.00;   // Maximum SL distance ($) - trade skipped if larger
input ENUM_TRAIL_MODE InpTrailMode = TRAIL_PREV_10M; // Trailing stop mode
input double   InpBreakEvenR       = 1.0;    // Move SL to entry at this R profit (0 = off)
input double   InpBELock           = 0.10;   // Profit locked when moving to break-even ($)

input group "=== Kill zones (New York clock = server clock - shift) ==="
input bool     InpUseKillZones     = true;   // Trade only inside kill zones
input int      InpNYShift          = 7;      // Server clock minus New York clock, hours (GMT+2/+3 brokers = 7)
input int      InpLondonStartNY    = 2;      // London kill zone start (NY hour) = 07:00 London
input int      InpLondonEndNY      = 5;      // London kill zone end (NY hour)   = 10:00 London
input int      InpNYStartNY        = 7;      // New York kill zone start (NY hour)
input int      InpNYEndNY          = 10;     // New York kill zone end (NY hour)

input group "=== News filter (live only, MT5 economic calendar) ==="
input bool     InpUseNewsFilter    = true;   // Block new trades near high-impact USD news
input int      InpNewsMinsBefore   = 30;     // Minutes before news
input int      InpNewsMinsAfter    = 30;     // Minutes after news

input group "=== Optional filters (Gold momentum chapter) ==="
input bool     InpUseStrength      = true;   // Breakout candle strength filter
input double   InpMinStrength      = 0.70;   // Min |Close-Open|/(High-Low)
input bool     InpUseEMATrend      = true;   // Higher-TF EMA trend filter
input ENUM_TIMEFRAMES InpTrendTF   = PERIOD_H1; // Trend timeframe
input int      InpEMAFast          = 20;     // Fast EMA
input int      InpEMASlow          = 50;     // Slow EMA
input bool     InpUseATRExpansion  = false;  // ATR expanding filter (10-min ATR)
input int      InpATRPeriod        = 14;     // ATR period
input int      InpATRLookback      = 5;      // ATR must exceed avg of last N bars
input bool     InpUseADX           = false;  // ADX trend-strength filter (trend TF)
input int      InpADXPeriod        = 14;     // ADX period
input double   InpMinADX           = 25.0;   // Minimum ADX

input group "=== General ==="
input ulong    InpMagic            = 20261119; // Magic number
input int      InpSlippagePoints   = 30;     // Max slippage (points)
input bool     InpDrawLevels       = true;   // Draw running 10-min high/low on chart

//--- globals ----------------------------------------------------------
CTrade   trade;
datetime g_lastM1Bar      = 0;
datetime g_lastTradeBlock = 0;
int      hEmaFast = INVALID_HANDLE, hEmaSlow = INVALID_HANDLE;
int      hAtr     = INVALID_HANDLE, hAdx     = INVALID_HANDLE;
string   g_status = "";

const int BLOCK = 600; // 10 minutes in seconds

//+------------------------------------------------------------------+
int OnInit()
  {
   if(_Period != PERIOD_M1)
      Print("CO2 EA: please attach to an M1 chart. Signals use M1 bars regardless of chart TF.");

   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippagePoints);
   trade.SetTypeFillingBySymbol(_Symbol);

   if(InpUseEMATrend)
     {
      hEmaFast = iMA(_Symbol, InpTrendTF, InpEMAFast, 0, MODE_EMA, PRICE_CLOSE);
      hEmaSlow = iMA(_Symbol, InpTrendTF, InpEMASlow, 0, MODE_EMA, PRICE_CLOSE);
      if(hEmaFast == INVALID_HANDLE || hEmaSlow == INVALID_HANDLE)
         return INIT_FAILED;
     }
   if(InpUseATRExpansion)
     {
      hAtr = iATR(_Symbol, PERIOD_M10, InpATRPeriod);
      if(hAtr == INVALID_HANDLE) return INIT_FAILED;
     }
   if(InpUseADX)
     {
      hAdx = iADX(_Symbol, InpTrendTF, InpADXPeriod);
      if(hAdx == INVALID_HANDLE) return INIT_FAILED;
     }
   return INIT_SUCCEEDED;
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   if(hEmaFast != INVALID_HANDLE) IndicatorRelease(hEmaFast);
   if(hEmaSlow != INVALID_HANDLE) IndicatorRelease(hEmaSlow);
   if(hAtr     != INVALID_HANDLE) IndicatorRelease(hAtr);
   if(hAdx     != INVALID_HANDLE) IndicatorRelease(hAdx);
   ObjectDelete(0, "CO2_10M_High");
   ObjectDelete(0, "CO2_10M_Low");
   Comment("");
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   datetime curBar = iTime(_Symbol, PERIOD_M1, 0);
   if(curBar == 0 || curBar == g_lastM1Bar)
      return;                 // act only once per closed 1-min candle
   g_lastM1Bar = curBar;

   ManageOpenPosition(curBar);
   CheckForEntry();
   Comment("CO2 Gold EA\n", g_status);
  }

//+------------------------------------------------------------------+
//| Entry logic - runs when a 1-min candle has just closed           |
//+------------------------------------------------------------------+
void CheckForEntry()
  {
   datetime t1 = iTime(_Symbol, PERIOD_M1, 1);          // just-closed 1-min candle
   if(t1 == 0) return;
   datetime blockStart = BlockStart(t1);             // current 10-min candle open time
   int minuteIdx = (int)((t1 - blockStart) / 60);       // 0..9

   // Rule 2: skip the first 1-minute candle of every 10-min candle
   if(minuteIdx == 0) { g_status = "Skipping first minute of new 10-min candle"; return; }

   MqlRates r[];
   ArraySetAsSeries(r, false);
   int n = CopyRates(_Symbol, PERIOD_M1, blockStart, t1, r);
   if(n < 2 || r[n - 1].time != t1) return;

   // running 10-min high / low formed BEFORE the breakout candle
   double refHigh = r[0].high, refLow = r[0].low;
   for(int i = 1; i < n - 1; i++)
     {
      refHigh = MathMax(refHigh, r[i].high);
      refLow  = MathMin(refLow,  r[i].low);
     }
   double blockOpen = r[0].open;
   MqlRates b = r[n - 1];                               // breakout candidate
   bool bullish10 = b.close > blockOpen;                // Rule 3: 10-min colour
   bool bearish10 = b.close < blockOpen;

   if(InpDrawLevels) DrawLevels(refHigh, refLow);

   int dir = 0;
   if(bullish10 && b.close > refHigh) dir = 1;          // Rule 4: close-confirmed breakout
   if(bearish10 && b.close < refLow)  dir = -1;

   string blockStr = TimeToString(blockStart, TIME_MINUTES);
   g_status = StringFormat("10M %s  open %.2f  H %.2f  L %.2f  colour %s",
                           blockStr, blockOpen, refHigh, refLow,
                           bullish10 ? "GREEN" : (bearish10 ? "RED" : "DOJI"));
   if(dir == 0) return;

   // --- gates -------------------------------------------------------
   if(HasOpenPosition())                { g_status += "\nSignal ignored: position open"; return; }
   if(g_lastTradeBlock == blockStart)   { g_status += "\nSignal ignored: already traded this 10-min candle"; return; }
   if(InpUseKillZones && !InKillZone(TimeTradeServer())) { g_status += "\nSignal ignored: outside kill zone"; return; }
   if(NewsBlocked())                    { g_status += "\nSignal ignored: high-impact USD news window"; return; }
   if(!DailyLimitsOK())                 return;

   double spread = SymbolInfoDouble(_Symbol, SYMBOL_ASK) - SymbolInfoDouble(_Symbol, SYMBOL_BID);
   if(spread > InpMaxSpread)            { g_status += StringFormat("\nSignal ignored: spread %.2f", spread); return; }

   // --- optional filters --------------------------------------------
   if(InpUseStrength)
     {
      double range = b.high - b.low;
      double strength = range > 0 ? MathAbs(b.close - b.open) / range : 0;
      if(strength < InpMinStrength) { g_status += StringFormat("\nFiltered: candle strength %.2f", strength); return; }
     }
   if(InpUseEMATrend && !EMATrendOK(dir, b.close)) { g_status += "\nFiltered: against higher-TF EMA trend"; return; }
   if(InpUseATRExpansion && !ATRExpanding())        { g_status += "\nFiltered: ATR not expanding"; return; }
   if(InpUseADX && !ADXOK())                        { g_status += "\nFiltered: ADX too low"; return; }

   // --- build the order ---------------------------------------------
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double entry, sl, tp;

   if(dir == 1)
     {
      entry = ask;
      sl    = MathMin(refLow, b.low) - InpSLBuffer;      // Rule 5: current 10-min low
      if(entry - sl < InpMinSL) sl = entry - InpMinSL;
     }
   else
     {
      entry = bid;
      sl    = MathMax(refHigh, b.high) + InpSLBuffer;    // Rule 5: current 10-min high
      if(sl - entry < InpMinSL) sl = entry + InpMinSL;
     }
   double risk = MathAbs(entry - sl);
   if(risk > InpMaxSL) { g_status += StringFormat("\nSkipped: SL %.2f > max %.2f", risk, InpMaxSL); return; }

   double stopLevel = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
   if(risk < stopLevel) { g_status += "\nSkipped: SL inside broker stop level"; return; }

   tp = (dir == 1) ? entry + InpRR * risk : entry - InpRR * risk;   // Rule 6
   sl = NormalizePrice(sl);
   tp = NormalizePrice(tp);

   double lots = (InpFixedLot > 0) ? NormalizeLots(InpFixedLot) : LotsForRisk(risk);
   if(lots <= 0) { g_status += "\nSkipped: lot size below broker minimum for this risk"; return; }

   bool ok = (dir == 1) ? trade.Buy(lots, _Symbol, 0, sl, tp, "CO2 BUY")
                        : trade.Sell(lots, _Symbol, 0, sl, tp, "CO2 SELL");
   if(ok && (trade.ResultRetcode() == TRADE_RETCODE_DONE || trade.ResultRetcode() == TRADE_RETCODE_PLACED))
     {
      g_lastTradeBlock = blockStart;
      PrintFormat("CO2 %s %.2f lots @ %.2f  SL %.2f  TP %.2f  (10M H %.2f L %.2f)",
                  dir == 1 ? "BUY" : "SELL", lots, entry, sl, tp, refHigh, refLow);
     }
   else
      PrintFormat("CO2 order failed: %d %s", trade.ResultRetcode(), trade.ResultRetcodeDescription());
  }

//+------------------------------------------------------------------+
//| Trailing / break-even management (once per closed 1-min candle)  |
//+------------------------------------------------------------------+
void ManageOpenPosition(datetime formingBar)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;

      long   type  = PositionGetInteger(POSITION_TYPE);
      double open  = PositionGetDouble(POSITION_PRICE_OPEN);
      double curSL = PositionGetDouble(POSITION_SL);
      double curTP = PositionGetDouble(POSITION_TP);
      double bid   = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double ask   = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double stopLevel = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
      double newSL = curSL;

      // initial risk derived from TP (TP = RR x risk)
      double initRisk = (curTP > 0 && InpRR > 0) ? MathAbs(curTP - open) / InpRR : 0;

      // --- break-even ---
      if(InpBreakEvenR > 0 && initRisk > 0)
        {
         if(type == POSITION_TYPE_BUY && bid - open >= InpBreakEvenR * initRisk)
            newSL = MathMax(newSL, open + InpBELock);
         if(type == POSITION_TYPE_SELL && open - ask >= InpBreakEvenR * initRisk)
            newSL = (newSL == 0) ? open - InpBELock : MathMin(newSL, open - InpBELock);
        }

      // --- 10-min trailing ---
      double hi, lo;
      if(InpTrailMode != TRAIL_OFF && Get10MTrailLevels(formingBar, hi, lo))
        {
         if(type == POSITION_TYPE_BUY)  newSL = MathMax(newSL, lo - InpSLBuffer);
         if(type == POSITION_TYPE_SELL) newSL = (newSL == 0) ? hi + InpSLBuffer : MathMin(newSL, hi + InpSLBuffer);
        }

      newSL = NormalizePrice(newSL);
      bool improve = (type == POSITION_TYPE_BUY)  ? (newSL > curSL + _Point && newSL < bid - stopLevel)
                                                  : ((curSL == 0 || newSL < curSL - _Point) && newSL > ask + stopLevel);
      if(improve)
         trade.PositionModify(ticket, newSL, curTP);
     }
  }

//+------------------------------------------------------------------+
//| 10-min levels used for trailing                                  |
//+------------------------------------------------------------------+
bool Get10MTrailLevels(datetime formingBar, double &hi, double &lo)
  {
   MqlRates r[];
   ArraySetAsSeries(r, false);
   datetime curBlock = BlockStart(formingBar);
   int n = 0;

   if(InpTrailMode == TRAIL_PREV_10M)
     {
      datetime prevBlock = curBlock - BLOCK;
      n = CopyRates(_Symbol, PERIOD_M1, prevBlock, prevBlock + BLOCK - 60, r);
     }
   else // TRAIL_RUNNING_10M - closed minutes of the running 10-min candle
     {
      datetime t1 = formingBar - 60;
      datetime runBlock = BlockStart(t1);
      if(t1 == runBlock) return false;          // skip 1st minute of new 10-min candle
      n = CopyRates(_Symbol, PERIOD_M1, runBlock, t1, r);
     }
   if(n < 1) return false;
   hi = r[0].high; lo = r[0].low;
   for(int i = 1; i < n; i++) { hi = MathMax(hi, r[i].high); lo = MathMin(lo, r[i].low); }
   return true;
  }

//+------------------------------------------------------------------+
//| Filters                                                          |
//+------------------------------------------------------------------+
bool EMATrendOK(int dir, double price)
  {
   double f[1], s[1];
   if(CopyBuffer(hEmaFast, 0, 1, 1, f) != 1 || CopyBuffer(hEmaSlow, 0, 1, 1, s) != 1) return false;
   if(dir == 1)  return (price > f[0] && price > s[0] && f[0] > s[0]);
   return (price < f[0] && price < s[0] && f[0] < s[0]);
  }

bool ATRExpanding()
  {
   double a[];
   ArraySetAsSeries(a, true);
   if(CopyBuffer(hAtr, 0, 1, InpATRLookback + 1, a) != InpATRLookback + 1) return false;
   double avg = 0;
   for(int i = 1; i <= InpATRLookback; i++) avg += a[i];
   avg /= InpATRLookback;
   return a[0] > avg;
  }

bool ADXOK()
  {
   double a[1];
   if(CopyBuffer(hAdx, 0, 1, 1, a) != 1) return false;   // buffer 0 = main ADX line
   return a[0] >= InpMinADX;
  }

bool InKillZone(datetime serverTime)
  {
   datetime nyTime = serverTime - InpNYShift * 3600;     // same convention as the web app (DST-safe for GMT+2/+3 brokers)
   MqlDateTime dt;
   TimeToStruct(nyTime, dt);
   int h = dt.hour;
   bool london = (h >= InpLondonStartNY && h < InpLondonEndNY);
   bool ny     = (h >= InpNYStartNY     && h < InpNYEndNY);
   return london || ny;
  }

bool NewsBlocked()
  {
   if(!InpUseNewsFilter || MQLInfoInteger(MQL_TESTER)) return false;
   datetime now = TimeTradeServer();
   MqlCalendarValue vals[];
   int cnt = CalendarValueHistory(vals, now - InpNewsMinsAfter * 60, now + InpNewsMinsBefore * 60, NULL, "USD");
   for(int i = 0; i < cnt; i++)
     {
      MqlCalendarEvent ev;
      if(CalendarEventById(vals[i].event_id, ev) && ev.importance == CALENDAR_IMPORTANCE_HIGH)
         return true;
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Daily limits (Rule 9)                                            |
//+------------------------------------------------------------------+
bool DailyLimitsOK()
  {
   MqlDateTime dt;
   TimeToStruct(TimeCurrent(), dt);
   dt.hour = 0; dt.min = 0; dt.sec = 0;
   datetime dayStart = StructToTime(dt);
   if(!HistorySelect(dayStart, TimeCurrent() + 60)) return true;

   int losses = 0, trades = 0;
   double pnl = 0;
   int total = HistoryDealsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong d = HistoryDealGetTicket(i);
      if(d == 0) continue;
      if(HistoryDealGetString(d, DEAL_SYMBOL) != _Symbol) continue;
      if((ulong)HistoryDealGetInteger(d, DEAL_MAGIC) != InpMagic) continue;
      long entry = HistoryDealGetInteger(d, DEAL_ENTRY);
      pnl += HistoryDealGetDouble(d, DEAL_COMMISSION);
      if(entry == DEAL_ENTRY_IN) trades++;
      if(entry == DEAL_ENTRY_OUT || entry == DEAL_ENTRY_OUT_BY)
        {
         double p = HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP);
         pnl += p;
         if(p < 0) losses++;
        }
     }
   double startBalance = AccountInfoDouble(ACCOUNT_BALANCE) - pnl;
   double lossPct = (startBalance > 0 && pnl < 0) ? -pnl / startBalance * 100.0 : 0;

   if(losses >= InpMaxLossesPerDay)   { g_status += StringFormat("\nDay stopped: %d losses", losses); return false; }
   if(lossPct >= InpMaxDailyLossPct)  { g_status += StringFormat("\nDay stopped: daily loss %.2f%%", lossPct); return false; }
   if(trades >= InpMaxTradesPerDay)   { g_status += StringFormat("\nDay stopped: %d trades", trades); return false; }
   return true;
  }

datetime BlockStart(datetime t)
  {
   return (datetime)(((long)t / BLOCK) * BLOCK);
  }

//+------------------------------------------------------------------+
//| Helpers                                                          |
//+------------------------------------------------------------------+
bool HasOpenPosition()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) == _Symbol &&
         (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return true;
     }
   return false;
  }

double LotsForRisk(double slDistance)
  {
   double tickSize  = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(tickValue <= 0) tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   if(tickSize <= 0 || tickValue <= 0 || slDistance <= 0) return 0;

   double lossPerLot = slDistance / tickSize * tickValue;
   double riskMoney  = AccountInfoDouble(ACCOUNT_EQUITY) * InpRiskPercent / 100.0;
   double lots = riskMoney / lossPerLot;

   double minLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   if(lots < minLot) return 0;          // never exceed the planned risk
   return NormalizeLots(lots);
  }

double NormalizeLots(double lots)
  {
   double step   = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double minLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   if(step <= 0) step = 0.01;
   lots = MathFloor(lots / step) * step;
   lots = MathMax(minLot, MathMin(maxLot, lots));
   return NormalizeDouble(lots, 2);
  }

double NormalizePrice(double price)
  {
   double tick = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(tick <= 0) tick = _Point;
   return NormalizeDouble(MathRound(price / tick) * tick, _Digits);
  }

void DrawLevels(double hi, double lo)
  {
   if(ObjectFind(0, "CO2_10M_High") < 0)
     {
      ObjectCreate(0, "CO2_10M_High", OBJ_HLINE, 0, 0, hi);
      ObjectSetInteger(0, "CO2_10M_High", OBJPROP_COLOR, clrLime);
      ObjectSetInteger(0, "CO2_10M_High", OBJPROP_STYLE, STYLE_DASH);
     }
   if(ObjectFind(0, "CO2_10M_Low") < 0)
     {
      ObjectCreate(0, "CO2_10M_Low", OBJ_HLINE, 0, 0, lo);
      ObjectSetInteger(0, "CO2_10M_Low", OBJPROP_COLOR, clrTomato);
      ObjectSetInteger(0, "CO2_10M_Low", OBJPROP_STYLE, STYLE_DASH);
     }
   ObjectSetDouble(0, "CO2_10M_High", OBJPROP_PRICE, hi);
   ObjectSetDouble(0, "CO2_10M_Low",  OBJPROP_PRICE, lo);
  }
//+------------------------------------------------------------------+
