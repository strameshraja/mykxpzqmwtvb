# Indian Stock Research MCP (v2)

A read-only research server for NSE and BSE stocks. The same code runs two ways:

* **As an MCP server** (`server.py`) for Claude Desktop, MCP Inspector or any MCP client: 18 tools.
* **Inside the STRAMESHRAJA web app** (`app.py` imports the `stockmcp` package directly, with no subprocess and no extra
  network hop). The app's **Stock Analyzer** page is built on it.

## What it does

| Feature | Tool(s) | Data source |
|---|---|---|
| Automatic NSE/BSE stock universe | `stock_universe` | NSE equity master (all NSE stocks), BSE active scrip list (adds BSE-only companies and BSE codes), NSE index files (sector and index membership). Merged on ISIN and rebuilt daily. The bundled NIFTY 50 list is used if the exchanges cannot be reached. |
| Five-year financial statement analysis | `financial_statements_5y` | Yahoo statements (usually 4-5 fiscal years), or your paid provider. Revenue, EBITDA, profit, EPS, CFO, FCF and debt by fiscal year; OPM, NPM, ROE, ROCE, D/E, interest cover, CFO/PAT, receivable and inventory days; CAGRs; 3-year CFO vs profit; Piotroski F-score; red flags. Banks and NBFCs skip the leverage ratios. |
| Promoter holding and pledge | `promoter_pledge_analysis` | NSE shareholding filings (quarterly promoter %) and NSE pledge (SAST) disclosures. |
| Institutional holding (FII/DII) | `institutional_holding_analysis` | NSE shareholding XBRL per quarter: FII, DII, mutual funds, insurance. Gives trends and an accumulation / distribution / rotation signal. Falls back to Yahoo's aggregate institutions figure. |
| Smart Money Concepts | `smc_analysis` | External and internal structure (BOS/CHoCH), order blocks (fresh / mitigated / invalidated), fair value gaps (open / partly filled), equal highs and lows, PDH/PDL, PWH/PWL, PMH/PML and 52-week levels, liquidity sweeps, premium/discount zone with OTE, a bias score, flip (breaker) zones, order-block quality tags (displacement, SWEEP, FVG, FLIP) and an entry model (SMC Flip: trend side, discount/premium, first return to the newest live order block, stop beyond it, 2.5R and structural targets). Runs on daily and weekly candles, with no look-ahead. |
| AI stock ranking and risk reports | `stock_report`, `rank_stocks`, `stock_risk_analysis` | A 0-100 score from six sub-scores (quality 25%, growth 20%, valuation 15%, ownership 15%, momentum 15%, SMC 10%) minus a risk penalty (0.25 per risk point above 40), with coverage and confidence; a 0-100 risk score with reasons. The written report comes from Claude when `ANTHROPIC_API_KEY` is set, otherwise from a rule-based summary. The report says which. |
| Sector and market views | `sector_analysis`, `market_overview` | Breadth, medians, ranked stocks, indices, sector table, and NSE FII/DII cash-market flows. |
| PDF reports | `generate_pdf_report` | One stock, one sector, or the overall view (reportlab). |
| Also | `stock_quote`, `stock_history`, `technical_analysis`, `support_resistance`, `fundamental_analysis`, `stock_screener` (the 8 quality rules), `compare_stocks` | |

### Why it is fast
* **Two-level cache** (memory plus SQLite in `data/`). A stale value is returned at once and refreshed in the background, so repeat
  views do not wait for the network. Lifetimes are set in `.env` (`TTL_*`).
* The six data sources for one stock are read **in parallel**. Whole sectors and indices use **one batch price download**.
* Prices, finished stock reports and NSE quote / FII-DII data are cached for 60 seconds (`TTL_PRICES`, `TTL_REPORT`, `TTL_NSE`); a stale copy is shown at once while the fresh one loads. Deep rankings of many stocks run as **background jobs** with progress.
* NSE calls share one cookie session and are spaced (about 3 per second) so NSE does not block them.

### Honest limits
* Yahoo Finance and the NSE/BSE public pages are unofficial for this use and can be delayed, incomplete or change their
  layout. Every parser is tolerant: anything it cannot read is shown as *not available* and never invented.
* Yahoo usually has **4-5 fiscal years** of statements. The report always says how many years it really had and labels
  growth with that span (for example "4Y CAGR" from FY21 to FY25). For 10-year history, connect a paid provider (section 6).
* "No pledge disclosure on NSE" is treated as nil pledge and labelled as such.
* Research software, not investment advice.

## 1. Install (Windows)
```powershell
cd C:\path\to\IndianStockMCP
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

## 2. Test
```powershell
pytest -q
```
The tests run offline: `tests/fakes.py` replaces only the network layer, so every parser and engine runs for real.

## 3. Run as an MCP server
```powershell
python server.py                       # stdio (Claude Desktop, MCP Inspector)
python server.py --http --port 8765    # HTTP endpoint; keep it on localhost or behind authentication
```
Claude Desktop (`claude_desktop_config.json`):
```json
{
  "mcpServers": {
    "indian-stock-research": {
      "command": "C:\\path\\to\\IndianStockMCP\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\IndianStockMCP\\server.py"]
    }
  }
}
```
MCP Inspector: `npx -y @modelcontextprotocol/inspector`, then choose STDIO with the same command and argument.

## 4. Use inside the STRAMESHRAJA web app
1. Put this folder **next to `app.py`** (for example `C:\strameshraja\app.py` and `C:\strameshraja\IndianStockMCP\`), or
   set `STOCK_MCP_DIR=C:\path\to\IndianStockMCP` in the app's `.env`.
2. Install the requirements into the **same Python that runs `app.py`**: `pip install -r IndianStockMCP\requirements.txt`.
3. Restart `python app.py`. The **Stock Analyzer** button appears at the top of the app.
   `GET /api/analyzer/status` shows whether the package loaded.

## 5. Settings (`.env`)
See `.env.example`. The main ones are `NSE_ENABLED` / `BSE_ENABLED`, `STOCKMCP_WORKERS`, the `TTL_*` cache lifetimes,
and `ANTHROPIC_API_KEY` / `ANALYZER_AI_MODEL` for the AI-written report text.

## 6. Paid data provider
Set `DATA_PROVIDER=paid_api`, `PAID_API_BASE_URL` and `PAID_API_TOKEN`. Put a small gateway in front of your vendor that
returns the canonical JSON shapes documented at the top of `stockmcp/providers/paid_api.py` (quote, history,
fundamentals, financials, shareholding). This is a generic contract, not any vendor's real API: map your vendor's
documented endpoints to it. Market-data display and redistribution may need an exchange or vendor licence.

## 7. Layout
```
server.py                 MCP tools
stockmcp/analyzer.py      one entry point used by the tools and the web app
stockmcp/cache.py         memory + SQLite cache (stale-while-refresh, single-flight)
stockmcp/net.py           shared NSE cookie session, polite rate limit
stockmcp/providers/       yahoo.py, nse.py, bse.py, paid_api.py
stockmcp/engines/         universe, financials, ownership, smc, technical, fundamental, ranking, screener
stockmcp/reports/pdf.py   stock / sector / overview PDFs
tests/                    offline tests + fakes
```

## 8. Security
* Keep `.env` private (it is in `.gitignore`). The server is read-only and places no orders.
* Do not expose the HTTP mode to the internet without authentication.
