"""Two-level cache: an in-memory dict in front of a SQLite table.

get_or_compute(key, ttl, fn):
  * fresh value (younger than ttl)  -> returned at once
  * stale value (older than ttl)    -> returned at once and refreshed in a background thread
  * nothing cached                  -> fn() runs (only once even if many threads ask for the same key)
Values must be JSON-serialisable. Errors are never cached.
"""
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .config import CACHE_DB

_MEM = {}
_MEM_MAX = 4000
_LOCK = threading.Lock()
_INFLIGHT = {}
_BG = ThreadPoolExecutor(max_workers=4, thread_name_prefix="stockmcp-refresh")
_DB_LOCK = threading.Lock()
_local = threading.local()


def _con():
    con = getattr(_local, "con", None)
    if con is None:
        CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(CACHE_DB), timeout=10, check_same_thread=False)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT NOT NULL, at REAL NOT NULL)")
        _local.con = con
    return con


def _db_get(key):
    try:
        row = _con().execute("SELECT v, at FROM cache WHERE k = ?", (key,)).fetchone()
        if row:
            return json.loads(row[0]), float(row[1])
    except Exception:  # noqa: BLE001 - a broken cache file must never break an analysis
        pass
    return None


def _db_put(key, value, at):
    try:
        with _DB_LOCK:
            con = _con()
            con.execute("INSERT OR REPLACE INTO cache (k, v, at) VALUES (?, ?, ?)", (key, json.dumps(value, default=str), at))
            con.commit()
    except Exception:  # noqa: BLE001
        pass


def peek(key):
    """(value, age_seconds) or (None, None)."""
    with _LOCK:
        hit = _MEM.get(key)
    if hit is None:
        hit = _db_get(key)
        if hit is not None:
            with _LOCK:
                _MEM[key] = hit
    if hit is None:
        return None, None
    return hit[0], time.time() - hit[1]


def put(key, value):
    at = time.time()
    with _LOCK:
        if len(_MEM) >= _MEM_MAX:
            for k in list(_MEM)[: _MEM_MAX // 4]:
                _MEM.pop(k, None)
        _MEM[key] = (value, at)
    _db_put(key, value, at)


def _run_once(key, fn):
    with _LOCK:
        ev = _INFLIGHT.get(key)
        owner = ev is None
        if owner:
            ev = _INFLIGHT[key] = {"event": threading.Event(), "value": None, "error": None}
    if not owner:
        ev["event"].wait(120)
        if ev["error"] is not None:
            raise ev["error"]
        return ev["value"]
    try:
        value = fn()
        put(key, value)
        ev["value"] = value
        return value
    except Exception as exc:  # noqa: BLE001
        ev["error"] = exc
        raise
    finally:
        ev["event"].set()
        with _LOCK:
            _INFLIGHT.pop(key, None)


def get_or_compute(key, ttl, fn, stale_ok=True, force=False):
    if not force:
        value, age = peek(key)
        if value is not None:
            if age <= ttl:
                return value
            if stale_ok:
                with _LOCK:
                    busy = key in _INFLIGHT
                if not busy:
                    _BG.submit(_quiet_refresh, key, fn)
                return value
    return _run_once(key, fn)


def _quiet_refresh(key, fn):
    try:
        _run_once(key, fn)
    except Exception:  # noqa: BLE001 - keep the stale copy
        pass


def age_of(key):
    return peek(key)[1]


def clear(prefix=""):
    with _LOCK:
        for k in [k for k in _MEM if k.startswith(prefix)]:
            _MEM.pop(k, None)
    try:
        with _DB_LOCK:
            con = _con()
            con.execute("DELETE FROM cache WHERE k LIKE ?", (prefix + "%",))
            con.commit()
    except Exception:  # noqa: BLE001
        pass
