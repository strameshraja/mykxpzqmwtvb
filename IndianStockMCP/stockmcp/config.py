"""Settings for the Indian Stock Research MCP. Every value can be changed in .env (never commit .env)."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:  # noqa: BLE001 - python-dotenv is optional
    pass


def _int(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("STOCKMCP_DATA_DIR", str(ROOT / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DB = DATA_DIR / "stockmcp_cache.db"
REPORT_DIR = DATA_DIR / "reports"

# Price / statement provider: "yahoo" (default) or "paid_api" (your own vendor gateway, see README)
DATA_PROVIDER = os.getenv("DATA_PROVIDER", "yahoo").lower()
PAID_API_BASE_URL = os.getenv("PAID_API_BASE_URL", "").rstrip("/")
PAID_API_TOKEN = os.getenv("PAID_API_TOKEN", "")
PAID_API_TIMEOUT = _int("PAID_API_TIMEOUT", 20)

# NSE / BSE public pages (shareholding, pledge, symbol lists). Set to 0 to switch off.
NSE_ENABLED = os.getenv("NSE_ENABLED", "1") != "0"
BSE_ENABLED = os.getenv("BSE_ENABLED", "1") != "0"
HTTP_TIMEOUT = _int("HTTP_TIMEOUT", 12)

# Parallel workers used when many stocks are read at once (sector / overview / ranking)
MAX_WORKERS = max(2, min(_int("STOCKMCP_WORKERS", 8), 24))

# Cache lifetimes in seconds. A stale value is still served at once while a fresh copy is read in the background.
TTL = {
    "universe": _int("TTL_UNIVERSE", 24 * 3600),
    "prices": _int("TTL_PRICES", 60),
    "info": _int("TTL_INFO", 12 * 3600),
    "financials": _int("TTL_FINANCIALS", 7 * 24 * 3600),
    "ownership": _int("TTL_OWNERSHIP", 3 * 24 * 3600),
    "flows": _int("TTL_FLOWS", 3 * 3600),
    "report": _int("TTL_REPORT", 60),
    "nse": _int("TTL_NSE", 60),          # NSE quote page and FII/DII flows
    "narrative": _int("TTL_NARRATIVE", 24 * 3600),
}

# Optional AI write-up for the reports (Claude). Without a key the report uses a rule-based summary.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
AI_MODEL = os.getenv("ANALYZER_AI_MODEL", "claude-haiku-5-5")
AI_ENABLED = bool(ANTHROPIC_API_KEY) and os.getenv("ANALYZER_AI", "1") != "0"

# Old starter screener list (still accepted by stock_screener when no symbols are given)
SCREENER_UNIVERSE = [s.strip().upper() for s in os.getenv(
    "SCREENER_UNIVERSE", "RELIANCE,TCS,INFY,HDFCBANK,ICICIBANK,ITC,LT,SBIN,BHARTIARTL").split(",") if s.strip()]
