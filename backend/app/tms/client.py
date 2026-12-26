"""Client for Dellivery's mock TMS.

Handles the things the TMS team warned about on the kick-off call:
  * 30 requests/min/key       -> shared token bucket + honour 429 Retry-After
  * random 500s / timeouts    -> retry with exponential backoff + jitter, bounded by a time budget
  * pagination (50 per page)  -> iter_ndr() follows next_page until null
  * duplicate reschedules     -> every write carries an Idempotency-Key chosen by the caller
                                 (see actions/executor.py, which reuses the same key on every retry)
"""
from __future__ import annotations

import random
import time
from typing import Any, Callable, Iterator

import httpx

from ..config import settings
from ..util import get_logger, key_hash
from .ratelimit import RateLimiter, RateLimitTimeout, default_limiter

log = get_logger("tms")

WRITE_ACTIONS = {"reattempt", "address", "payment-mode", "rto", "opt-out"}


class TMSError(Exception):
    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status, self.code = status, code


class TMSRejected(TMSError):
    """The TMS understood us and said no (4xx, e.g. SUNDAY, BAD_DATE, NOT_SERVICEABLE). Never retried."""


class TMSUnavailable(TMSError):
    """Gave up after retries/time budget. The write MAY have happened: callers must reconcile."""


class TMSClient:
    def __init__(self, api_key: str, *, base_url: str | None = None, limiter: RateLimiter | None = None,
                 http: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep,
                 max_retries: int | None = None, budget_s: float | None = None):
        if not api_key:
            raise ValueError("TMS api key is required")
        self.api_key = api_key
        self.key_hash = key_hash(api_key)
        self.base_url = (base_url or settings.tms_base_url).rstrip("/")
        self.limiter = limiter or default_limiter()
        self.http = http or httpx.Client(timeout=settings.tms_timeout_s)
        self.sleep = sleep
        self.max_retries = max_retries if max_retries is not None else settings.tms_max_retries
        self.budget_s = budget_s if budget_s is not None else settings.tms_retry_budget_s
        self.calls = 0  # for tests / metrics

    # ------------------------------------------------------------------ core
    def _backoff(self, attempt: int) -> float:
        return min(8.0, 0.5 * (2 ** attempt)) * (0.5 + random.random() / 2)

    def request(self, method: str, path: str, *, json: dict | None = None, params: dict | None = None,
                idem_key: str | None = None) -> dict[str, Any]:
        deadline = time.time() + self.budget_s
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if idem_key:
            headers["Idempotency-Key"] = idem_key
        last: Exception | None = None
        attempt = 0
        while attempt < self.max_retries:
            try:
                self.limiter.acquire(self.key_hash, deadline)
            except RateLimitTimeout as e:
                raise TMSUnavailable(str(e)) from e
            self.calls += 1
            try:
                resp = self.http.request(method, self.base_url + path, json=json, params=params, headers=headers)
            except httpx.HTTPError as e:  # timeouts, resets, DNS... the write may or may not have landed
                last = TMSError(f"{type(e).__name__}: {e}")
                log.warning("tms %s %s transport error (attempt %d): %s", method, path, attempt + 1, type(e).__name__)
                attempt += 1
                self._sleep_or_give_up(self._backoff(attempt), deadline, last)
                continue

            if resp.status_code == 429:
                ra = _retry_after(resp)
                self.limiter.block(self.key_hash, ra)
                log.info("tms 429, retry after %.1fs", ra)
                last = TMSError("rate limited", 429, "RATE_LIMITED")
                # 429 means the request was NOT processed, so it doesn't use up a retry, only time budget.
                self._sleep_or_give_up(0, deadline, last, min_wait=ra)
                continue
            if resp.status_code >= 500:
                last = TMSError(f"server error {resp.status_code}", resp.status_code)
                log.warning("tms %s %s -> %d (attempt %d)", method, path, resp.status_code, attempt + 1)
                attempt += 1
                self._sleep_or_give_up(self._backoff(attempt), deadline, last)
                continue

            body = _json(resp)
            if resp.status_code >= 400:
                err = (body or {}).get("error", {}) if isinstance(body, dict) else {}
                raise TMSRejected(err.get("message", f"HTTP {resp.status_code}"), resp.status_code, err.get("code"))
            return body if isinstance(body, dict) else {"data": body}
        raise TMSUnavailable(f"gave up after {self.max_retries} attempts: {last}",
                             getattr(last, "status", None), getattr(last, "code", None))

    def _sleep_or_give_up(self, wait: float, deadline: float, last: Exception, min_wait: float = 0) -> None:
        wait = max(wait, min_wait)
        if time.time() + wait > deadline:
            raise TMSUnavailable(f"retry budget exhausted: {last}", getattr(last, "status", None), getattr(last, "code", None))
        if wait > 0:
            self.sleep(wait)

    # -------------------------------------------------------------- reads
    def iter_ndr(self, status: str | None = "open", per_page: int = 50, max_pages: int | None = None) -> Iterator[dict]:
        page, seen = 1, 0
        while page:
            params = {"page": page, "per_page": per_page}
            if status:
                params["status"] = status
            body = self.request("GET", "/v1/ndr", params=params)
            for item in body.get("data", []):
                yield item
            seen += 1
            if max_pages and seen >= max_pages:
                return
            page = body.get("next_page")

    def get_ndr_by_awb(self, awb: str) -> dict | None:
        body = self.request("GET", "/v1/ndr", params={"awb": awb})
        data = body.get("data") or []
        return data[0] if data else None

    def get_shipment(self, awb: str) -> dict:
        return self.request("GET", f"/v1/shipments/{awb}")

    def check_pincode(self, pincode: str) -> dict:
        return self.request("GET", f"/v1/pincodes/{pincode}")

    # -------------------------------------------------------------- writes
    def write(self, action: str, awb: str, payload: dict, idem_key: str) -> dict:
        if action not in WRITE_ACTIONS:
            raise ValueError(f"unknown TMS action {action}")
        if not idem_key:
            raise ValueError("writes must carry an Idempotency-Key")
        return self.request("POST", f"/v1/shipments/{awb}/{action}", json=payload, idem_key=idem_key)

    def register_webhook(self, url: str) -> dict:
        return self.request("POST", "/v1/webhooks", json={"url": url})


def _retry_after(resp: httpx.Response) -> float:
    try:
        return max(0.5, min(60.0, float(resp.headers.get("retry-after", "2"))))
    except ValueError:
        return 2.0


def _json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return {}


_clients: dict[str, TMSClient] = {}


def client_for(api_key: str) -> TMSClient:
    """One client per key (each key has its own rate bucket)."""
    c = _clients.get(api_key)
    if c is None:
        c = _clients[api_key] = TMSClient(api_key)
    return c
