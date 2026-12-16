"""Async HTTP transport: origin-pinning DEFAULT, idempotent-only retry,
client-wide 429 pause, typed errors, credentials never leaked.

Origin pinning: every request URL (including vendor pagination `next` URLs
and redirect Locations) must resolve to the configured instance origin or an
explicitly allowlisted additional origin, else OriginViolation and the
request is NOT sent. Auth headers are only ever attached after the origin
check passes, so they can never cross to an unlisted origin.
"""
from __future__ import annotations

import asyncio
import time
from urllib.parse import urljoin

import httpx

from .config import AdapterConfig, origin_of
from .errors import (AuthError, Conflict, NetsotError, NotFound,
                     OriginViolation, PermissionDenied, PreconditionFailed,
                     RateLimit, ServerError, TransportError, ValidationError)

IDEMPOTENT = {"GET", "HEAD", "PUT", "DELETE", "OPTIONS"}
RETRY_STATUSES = {502, 503, 504}


def _retry_after(resp: httpx.Response) -> float | None:
    v = resp.headers.get("Retry-After")
    if v is None:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        return None  # HTTP-date form: caller falls back to backoff


class HttpTransport:
    """One client per adapter instance. Nothing happens at import time."""

    def __init__(self, config: AdapterConfig, *, transport: httpx.AsyncBaseTransport | None = None):
        self.config = config
        t = config.timeouts
        self._client = httpx.AsyncClient(
            base_url=config.base_url.rstrip("/") + "/",
            timeout=httpx.Timeout(connect=t.connect, read=t.read,
                                  write=t.write, pool=t.pool),
            verify=config.verify,
            proxy=config.proxy,
            trust_env=False,   # explicit config only; no ambient env proxies/CA
            follow_redirects=False,   # handled manually with origin check
            transport=transport,
            headers={"User-Agent": config.user_agent, "Accept": "application/json"},
        )
        self._sem = asyncio.Semaphore(config.concurrency)
        self._pause_until = 0.0       # monotonic; client-wide 429 pause

    async def aclose(self):
        await self._client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    # -- safety helpers -------------------------------------------------
    def _resolve(self, path_or_url: str) -> str:
        base = self.config.base_url.rstrip("/") + "/"
        url = urljoin(base, path_or_url)
        if origin_of(url) not in self.config.allowed_origins:
            raise OriginViolation(
                f"refusing cross-origin request to {origin_of(url)}; "
                f"allowed origins: {sorted(self.config.allowed_origins)}")
        return url

    def _auth_headers(self) -> dict[str, str]:
        token = self.config.resolve_token()
        if token and self.config.auth_scheme:
            return {"Authorization": f"{self.config.auth_scheme} {token}"}
        return {}

    def _redact(self, text: str) -> str:
        token = self.config.resolve_token()
        if token:
            text = text.replace(token, "***")
        if self.config.password:
            text = text.replace(self.config.password, "***")
        return text[:500]

    def _map_error(self, resp: httpx.Response) -> NetsotError:
        detail = self._redact(resp.text or "")
        kw = dict(status=resp.status_code, detail=detail or None)
        cls = {401: AuthError, 403: PermissionDenied, 404: NotFound,
               409: Conflict, 412: PreconditionFailed,
               400: ValidationError, 422: ValidationError}.get(resp.status_code)
        if resp.status_code == 429:
            return RateLimit("rate limited by vendor", retry_after=_retry_after(resp), **kw)
        if cls:
            return cls(f"vendor returned {resp.status_code}", **kw)
        if resp.status_code >= 500:
            return ServerError(f"vendor server error {resp.status_code}", **kw)
        return NetsotError(f"vendor returned {resp.status_code}", **kw)

    # -- main entry -----------------------------------------------------
    async def request(self, method: str, path_or_url: str, *,
                      json=None, params=None, headers=None, data=None,
                      content=None, idempotent: bool | None = None) -> httpx.Response:
        """headers: vendor auth/custom headers, attached ONLY after the
        origin check passes (never cross-origin). data/content: form or
        raw bodies (XML-RPC etc.). idempotent: explicit override for
        read-only POST query APIs (e.g. GraphQL/SWQL search) — never use
        it to retry a create."""
        method = method.upper()
        url = self._resolve(path_or_url)          # origin check BEFORE auth
        if idempotent is None:
            idempotent = method in IDEMPOTENT
        attempt = 0
        redirects = 0
        while True:
            # client-wide 429 pause
            wait = self._pause_until - time.monotonic()
            if wait > 0:
                await asyncio.sleep(min(wait, 60.0))
            try:
                async with self._sem:
                    auth = None
                    if self.config.username and self.config.password:
                        auth = (self.config.username, self.config.password)
                    hdrs = {**self._auth_headers(), **(headers or {})}
                    resp = await self._client.request(
                        method, url, json=json, params=params, data=data,
                        content=content, headers=hdrs, auth=auth)
            except httpx.TransportError as e:
                if idempotent and attempt < self.config.max_retries:
                    attempt += 1
                    await asyncio.sleep(self.config.retry_backoff * (2 ** (attempt - 1)))
                    continue
                raise TransportError(f"transport failure: {type(e).__name__}") from None

            if resp.status_code in (301, 302, 303, 307, 308):
                redirects += 1
                if redirects > 5:
                    raise TransportError("too many redirects")
                loc = resp.headers.get("Location", "")
                # _resolve raises OriginViolation for cross-origin; auth is
                # re-attached only after that check passes.
                url = self._resolve(loc)
                if resp.status_code == 303:
                    method, json, data, content, idempotent = \
                        "GET", None, None, None, True
                continue

            if resp.status_code == 429:
                ra = _retry_after(resp)
                pause = ra if ra is not None else self.config.retry_backoff
                self._pause_until = time.monotonic() + pause
                if idempotent and attempt < self.config.max_retries:
                    attempt += 1
                    continue        # loop top honours the pause
                raise self._map_error(resp)

            if resp.status_code in RETRY_STATUSES and idempotent \
                    and attempt < self.config.max_retries:
                attempt += 1
                await asyncio.sleep(self.config.retry_backoff * (2 ** (attempt - 1)))
                continue
            # Non-idempotent (POST create etc.) is NEVER auto-retried:
            # a 502 may mean the object was created. Caller reconciles.

            if resp.status_code >= 400:
                raise self._map_error(resp)
            return resp

    async def request_json(self, method: str, path_or_url: str, **kw):
        resp = await self.request(method, path_or_url, **kw)
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()
