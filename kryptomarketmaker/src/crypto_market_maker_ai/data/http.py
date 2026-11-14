"""Small read-only HTTP JSON client with rate limiting, retries and a hard GET/path allowlist.

Safety: this client can only issue GET requests to explicitly allowed path prefixes. Order endpoints
are not reachable through it by construction.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable


class DataError(Exception):
    """Raised when data cannot be obtained or fails validation. Callers must degrade to NO_TRADE."""


class ForbiddenEndpoint(DataError):
    pass


Transport = Callable[[str, dict], tuple[int, str]]  # (url, headers) -> (status, body)


def urllib_transport(url: str, headers: dict, timeout: float = 10.0) -> tuple[int, str]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


class JsonHttpClient:
    def __init__(self, base_url: str, allowed_prefixes: tuple[str, ...], min_interval_s: float = 0.25,
                 max_retries: int = 4, backoff_s: float = 0.5, transport: Transport | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self.base_url = base_url.rstrip("/")
        self.allowed_prefixes = allowed_prefixes
        self.min_interval_s = min_interval_s
        self.max_retries = max_retries
        self.backoff_s = backoff_s
        self.transport = transport or urllib_transport
        self._sleep, self._clock = sleep, clock
        self._last = -1e9
        self.request_count = 0

    def _throttle(self) -> None:
        wait = self.min_interval_s - (self._clock() - self._last)
        if wait > 0:
            self._sleep(wait)
        self._last = self._clock()

    def get(self, path: str, params: dict | None = None, headers: dict | None = None) -> dict:
        if not any(path.startswith(p) for p in self.allowed_prefixes):
            raise ForbiddenEndpoint(f"path not on read-only allowlist: {path}")
        qs = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in (None, "")})
        url = f"{self.base_url}{path}" + (f"?{qs}" if qs else "")
        last_err = "no attempt"
        for attempt in range(self.max_retries + 1):
            self._throttle()
            self.request_count += 1
            try:
                status, body = self.transport(url, headers or {"User-Agent": "crypto-market-maker-ai/paper"})
            except Exception as e:  # network errors -> retry with backoff (reconnect)
                last_err = f"network error: {e!r}"
            else:
                if status == 200:
                    try:
                        return json.loads(body)
                    except json.JSONDecodeError as e:
                        raise DataError(f"invalid JSON from {path}: {e}") from e
                last_err = f"HTTP {status}: {body[:200]}"
                if status not in (429, 500, 502, 503, 504):
                    break  # client errors are not retried
            if attempt < self.max_retries:
                self._sleep(self.backoff_s * (2 ** attempt))
        raise DataError(f"GET {path} failed: {last_err}")
