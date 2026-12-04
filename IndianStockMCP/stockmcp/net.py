"""Shared HTTP sessions for the public NSE / BSE pages.

NSE answers its /api/ pages only with the cookies its home page sets, so the session first opens the home page,
keeps the cookies for 4 minutes and reopens it after a 401/403. Calls are spaced (about 3 per second) to stay polite.
"""
import threading
import time

import requests

from .config import HTTP_TIMEOUT

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126.0 Safari/537.36")


class _Throttle:
    def __init__(self, per_sec):
        self.gap = 1.0 / per_sec
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self):
        with self.lock:
            now = time.time()
            if now < self.next_at:
                time.sleep(self.next_at - now)
            self.next_at = max(now, self.next_at) + self.gap


class NseSession:
    HOME = "https://www.nseindia.com/"

    def __init__(self):
        self.lock = threading.Lock()
        self.sess = None
        self.warm_at = 0.0
        self.throttle = _Throttle(3)

    def _new(self):
        s = requests.Session()
        s.headers.update({"User-Agent": UA, "Accept": "application/json,text/plain,*/*", "Accept-Language": "en-US,en;q=0.9",
                          "Referer": "https://www.nseindia.com/get-quotes/equity"})
        adapter = requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=1)
        s.mount("https://", adapter)
        return s

    def _warm(self, force=False):
        with self.lock:
            if self.sess is None or force or time.time() - self.warm_at > 240:
                self.sess = self.sess or self._new()
                try:
                    self.sess.get(self.HOME, timeout=HTTP_TIMEOUT)
                except requests.RequestException:
                    pass
                self.warm_at = time.time()
            return self.sess

    def get_json(self, url, params=None, referer=None, warm_page=None):
        """referer / warm_page: some NSE pages (the equity quote) only answer after their own web page has been opened."""
        last = None
        for attempt in range(3):
            sess = self._warm(force=attempt > 0)
            if attempt > 0 and warm_page:
                try:
                    self.throttle.wait()
                    sess.get(warm_page, timeout=HTTP_TIMEOUT, headers={"Accept": "text/html,application/xhtml+xml,*/*"})
                except requests.RequestException:
                    pass
            self.throttle.wait()
            try:
                r = sess.get(url, params=params, timeout=HTTP_TIMEOUT, headers={"Referer": referer} if referer else None)
                if r.status_code in (401, 403):
                    last = RuntimeError(f"NSE refused {url} ({r.status_code})")
                    continue
                r.raise_for_status()
                return r.json()
            except (requests.RequestException, ValueError) as exc:
                last = exc
        raise RuntimeError(f"NSE request failed: {url}: {last}")

    def get_text(self, url):
        last = None
        for attempt in range(2):
            sess = self._warm(force=attempt > 0)
            self.throttle.wait()
            try:
                r = sess.get(url, timeout=HTTP_TIMEOUT)
                r.raise_for_status()
                return r.text
            except requests.RequestException as exc:
                last = exc
        raise RuntimeError(f"NSE download failed: {url}: {last}")


_plain = None
_plain_lock = threading.Lock()


def plain_session():
    global _plain
    with _plain_lock:
        if _plain is None:
            _plain = requests.Session()
            _plain.headers.update({"User-Agent": UA, "Accept": "*/*"})
            _plain.mount("https://", requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=1))
        return _plain


NSE = NseSession()
