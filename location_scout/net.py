"""Polite HTTP fetcher: robots.txt-aware, per-host rate limiting, retries, disk cache.

Everything goes through the environment's HTTPS proxy (requests reads HTTPS_PROXY and
REQUESTS_CA_BUNDLE on its own). Sites that answer with a bot challenge are reported,
never worked around.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.robotparser
from urllib.parse import urlsplit

import requests

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


class Blocked(Exception):
    """The site refused us (bot challenge, robots.txt, or 403)."""


class Fetcher:
    def __init__(self, cache_dir: str, min_interval: float = 0.6, max_age_s: float = 6 * 3600,
                 timeout: float = 45, retries: int = 4, verbose: bool = False):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)
        self.min_interval = min_interval          # seconds between requests to the same host
        self.max_age_s = max_age_s                # cache freshness (availability changes!)
        self.timeout = timeout
        self.retries = retries
        self.verbose = verbose
        self._local = threading.local()
        self._host_lock: dict[str, threading.Lock] = {}
        self._host_next: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._glock = threading.Lock()
        self.stats = {"net": 0, "cache": 0, "errors": 0, "bytes": 0}

    # -- plumbing ---------------------------------------------------------------------
    def _session(self) -> requests.Session:
        s = getattr(self._local, "s", None)
        if s is None:
            s = requests.Session()
            s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
            self._local.s = s
        return s

    def _wait_turn(self, host: str):
        with self._glock:
            lock = self._host_lock.setdefault(host, threading.Lock())
        with lock:
            now = time.monotonic()
            nxt = self._host_next.get(host, 0.0)
            if nxt > now:
                time.sleep(nxt - now)
            self._host_next[host] = time.monotonic() + self.min_interval

    def _cache_path(self, url: str) -> str:
        h = hashlib.sha1(url.encode()).hexdigest()
        return os.path.join(self.cache_dir, h[:2], h)

    def allowed(self, url: str) -> bool:
        """robots.txt check (cached per host). Unreachable robots.txt => allowed."""
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self._session().get(base + "/robots.txt", timeout=20)
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                else:
                    rp = None
            except requests.RequestException:
                rp = None
            self._robots[base] = rp
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch("*", url)

    # -- public -----------------------------------------------------------------------
    def get(self, url: str, *, headers: dict | None = None, as_json: bool = False,
            max_age_s: float | None = None, check_robots: bool = True):
        """GET with cache. Returns str (or parsed JSON). Raises Blocked / RuntimeError."""
        max_age = self.max_age_s if max_age_s is None else max_age_s
        cp = self._cache_path(url)
        if os.path.exists(cp) and (time.time() - os.path.getmtime(cp)) < max_age:
            self.stats["cache"] += 1
            with open(cp, "r", encoding="utf-8") as f:
                body = f.read()
            return json.loads(body) if as_json else body

        if check_robots and not self.allowed(url):
            raise Blocked(f"robots.txt disallows {url}")

        host = urlsplit(url).netloc
        last = None
        for attempt in range(self.retries):
            self._wait_turn(host)
            try:
                r = self._session().get(url, headers=headers or {}, timeout=self.timeout)
            except requests.RequestException as e:          # connection reset, timeout...
                last = e
                time.sleep(2 ** attempt)
                continue
            self.stats["net"] += 1
            if r.status_code == 200:
                body = r.text
                self.stats["bytes"] += len(r.content)
                os.makedirs(os.path.dirname(cp), exist_ok=True)
                with open(cp, "w", encoding="utf-8") as f:
                    f.write(body)
                if self.verbose:
                    print(f"  GET {r.status_code} {len(r.content)//1024}KB {url[:110]}")
                return json.loads(body) if as_json else body
            if r.status_code == 403 and ("cf-ray" in r.headers or "challenge" in r.text[:4000]):
                raise Blocked(f"bot challenge at {host} (not bypassing)")
            if r.status_code in (403, 401):
                raise Blocked(f"HTTP {r.status_code} at {url}")
            if r.status_code == 404:
                raise RuntimeError(f"404 {url}")
            last = RuntimeError(f"HTTP {r.status_code} {url}")
            time.sleep(min(30, 2 ** (attempt + 1)))          # 429 / 5xx backoff
        self.stats["errors"] += 1
        raise RuntimeError(f"giving up on {url}: {last}")

    def get_bytes(self, url: str) -> bytes | None:
        """Binary GET (photos) with the same cache + politeness. None on failure."""
        cp = self._cache_path(url) + ".bin"
        if os.path.exists(cp):
            with open(cp, "rb") as f:
                return f.read()
        host = urlsplit(url).netloc
        for attempt in range(self.retries):
            self._wait_turn(host)
            try:
                r = self._session().get(url, timeout=self.timeout)
            except requests.RequestException:
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 200:
                os.makedirs(os.path.dirname(cp), exist_ok=True)
                with open(cp, "wb") as f:
                    f.write(r.content)
                return r.content
            if r.status_code in (403, 404):
                return None
            time.sleep(2 ** (attempt + 1))
        return None
