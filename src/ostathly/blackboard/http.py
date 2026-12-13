"""GuardedClient: the only way this program talks to Blackboard.

Hard line (PRD 4.1.2): reads are GET-only on allow-listed path prefixes. The only writes are the
attempt-submission calls, and they require a `WriteGrant` that only the submission manager
can mint after a human approves in the review UI. There is no generic request method.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from ..errors import (
    ForbiddenRequest,
    NotFound,
    OstathlyError,
    RateLimited,
    SessionExpired,
    UniversityUnavailable,
)
from ..session.store import SessionRecord

READ_PREFIXES = ("/learn/api/public/", "/learn/api/v1/", "/bbcswebdav/")

_ID = r"[A-Za-z0-9_:\-.]+"
WRITE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    # Blackboard Learn Ultra (student cookie session flow)
    ("POST", re.compile(r"^/learn/api/v1/files$")),
    ("POST", re.compile(rf"^/learn/api/v1/courses/(?P<course>{_ID})/gradebook/columns/(?P<column>{_ID})/attempts$")),
    ("PATCH", re.compile(rf"^/learn/api/v1/courses/(?P<course>{_ID})/gradebook/attempts/(?P<attempt>{_ID})$")),
    # Blackboard Learn Public REST API (Original / Classic fallback)
    ("POST", re.compile(r"^/learn/api/public/v1/uploads$")),
    ("POST", re.compile(rf"^/learn/api/public/v2/courses/(?P<course>{_ID})/gradebook/columns/(?P<column>{_ID})/attempts$")),
    ("POST", re.compile(rf"^/learn/api/public/v1/courses/(?P<course>{_ID})/gradebook/attempts/(?P<attempt>{_ID})/files$")),
    ("PATCH", re.compile(rf"^/learn/api/public/v2/courses/(?P<course>{_ID})/gradebook/columns/(?P<column>{_ID})/attempts/(?P<attempt>{_ID})$")),
)

# File content on Blackboard SaaS is served from these CDN hosts after a redirect.
CDN_SUFFIXES = (".blackboardcdn.com", ".files.blackboard.com")  # files.blackboard.com: Ultra embedded files (live UOH)
LOGIN_MARKERS = ("/webapps/login", "/auth-saml/", "/webapps/bb-auth-provider", "/ultra/logout", "/webapps/portal/execute/defaultTab")

MAX_RETRIES = 2


def _short_message(resp: httpx.Response) -> str:
    """Blackboard's own error text (e.g. 'bb-rest-attempt-past-due-exception'), never a full body."""
    try:
        data = resp.json()
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    parts = [str(data.get(k)) for k in ("code", "message") if data.get(k)]
    return " ".join(parts)[:240]


class _TokenBucket:
    def __init__(self, rate: float, burst: int) -> None:
        self.rate = max(rate, 0.1)
        self.capacity = max(burst, 1)
        self.tokens = float(self.capacity)
        self.updated = time.monotonic()
        self.lock = asyncio.Lock()

    async def take(self) -> None:
        async with self.lock:
            while True:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                await asyncio.sleep((1 - self.tokens) / self.rate)


_buckets: dict[str, _TokenBucket] = {}
_semaphores: dict[str, asyncio.Semaphore] = {}


def _limits_for(host: str, rate: float, burst: int, in_flight: int) -> tuple[_TokenBucket, asyncio.Semaphore]:
    if host not in _buckets:
        _buckets[host] = _TokenBucket(rate, burst)
        _semaphores[host] = asyncio.Semaphore(max(in_flight, 1))
    return _buckets[host], _semaphores[host]


def reset_limits() -> None:
    """Tests only: forget per-host limiter state (bound to an event loop)."""
    _buckets.clear()
    _semaphores.clear()


@dataclass
class WriteGrant:
    """Single-use permission for the submission calls of one approved review."""

    course_id: str
    column_id: str
    expires_monotonic: float
    used_calls: int = 0
    max_calls: int = 8
    revoked: bool = False
    attempt_id: str | None = None
    _minted_by_review: bool = field(default=False, repr=False)

    def bind_attempt(self, attempt_id: str) -> None:
        if not self._minted_by_review or self.revoked:
            raise ForbiddenRequest("Write grant is not valid.")
        if not attempt_id or not re.fullmatch(_ID, attempt_id):
            raise ForbiddenRequest("Invalid attempt id for write grant.")
        if self.attempt_id is not None and self.attempt_id != attempt_id:
            raise ForbiddenRequest("Write grant is already bound to a different attempt.")
        self.attempt_id = attempt_id

    def check(self, method: str, path: str) -> None:
        if not self._minted_by_review or self.revoked:
            raise ForbiddenRequest("Write grant is not valid.")
        if time.monotonic() > self.expires_monotonic:
            raise ForbiddenRequest("Write grant expired.")
        if self.used_calls >= self.max_calls:
            raise ForbiddenRequest("Write grant used up.")
        if "?" in path or ".." in path or "//" in path:
            raise ForbiddenRequest("Bad write path.")
        for m, pattern in WRITE_RULES:
            match = pattern.match(path)
            if m == method and match:
                g = match.groupdict()
                if "course" in g and g["course"] != self.course_id:
                    raise ForbiddenRequest("Write grant does not cover this course.")
                if "column" in g and g["column"] != self.column_id:
                    raise ForbiddenRequest("Write grant does not cover this assignment.")
                if "attempt" in g and (self.attempt_id is None or g["attempt"] != self.attempt_id):
                    raise ForbiddenRequest("Write grant does not cover this attempt.")
                self.used_calls += 1
                return
        raise ForbiddenRequest(f"{method} {path} is not an allow-listed write.")


class GuardedClient:
    def __init__(
        self,
        record: SessionRecord,
        *,
        rate: float = 12.0,
        burst: int = 20,
        max_in_flight: int = 8,
        timeout: float = 15.0,
        on_cookies_changed: Callable[[SessionRecord], None] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.record = record
        self.base_url = record.base_url.rstrip("/")
        self.host = record.host
        self._on_cookies_changed = on_cookies_changed
        self._bucket, self._sem = _limits_for(self.host, rate, burst, max_in_flight)
        client_timeout = (
            httpx.Timeout(connect=min(10.0, timeout), read=min(15.0, timeout), write=min(15.0, timeout), pool=10.0)
            if isinstance(timeout, (int, float))
            else timeout
        )
        self._client = httpx.AsyncClient(
            timeout=client_timeout,
            limits=httpx.Limits(max_keepalive_connections=8, keepalive_expiry=20.0),
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": record.user_agent or "Mozilla/5.0", "Accept": "application/json"},
        )
        self.requests_sent: list[tuple[str, str]] = []  # (method, path) for audit/tests, no bodies

    async def aclose(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------------ public reads
    async def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        resp = await self._send("GET", path, params=params)
        ctype = resp.headers.get("content-type", "")
        if "json" not in ctype:
            # Blackboard answers an expired session on API paths with an HTML login page.
            raise SessionExpired("Blackboard returned a login page instead of data.")
        return resp.json()

    async def get_bytes(self, path: str, *, max_bytes: int = 25 * 1024 * 1024) -> tuple[bytes, str, str | None]:
        resp = await self._send("GET", path, accept="*/*", max_bytes=max_bytes)
        disp = resp.headers.get("content-disposition", "")
        filename = None
        m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", disp)
        if m:
            filename = m.group(1)
        return resp.content, resp.headers.get("content-type", "application/octet-stream"), filename

    # ------------------------------------------------------------------ gated writes
    async def write(self, grant: WriteGrant, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if not isinstance(grant, WriteGrant):
            raise ForbiddenRequest("Writes need a WriteGrant from an approved review.")
        grant.check(method.upper(), path)
        headers = {}
        xsrf = self.record.xsrf_token()
        if xsrf:
            headers["X-Blackboard-XSRF"] = xsrf
        return await self._send(method.upper(), path, extra_headers=headers, _grant_checked=True, **kwargs)

    # ------------------------------------------------------------------ internals
    def _cookie_header(self, host: str) -> str | None:
        if host != self.host:
            return None  # never send university cookies to a CDN or any other host
        return "; ".join(f"{c['name']}={c['value']}" for c in self.record.cookies if c.get("value") is not None)

    def _check_read_path(self, path: str) -> None:
        if not path.startswith("/") or ".." in path or "//" in path:
            raise ForbiddenRequest("Bad path.")
        if not path.startswith(READ_PREFIXES):
            raise ForbiddenRequest(f"GET {path} is not on the read allow-list.")

    async def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        accept: str | None = None,
        max_bytes: int | None = None,
        extra_headers: dict[str, str] | None = None,
        _grant_checked: bool = False,
        **kwargs: Any,
    ) -> httpx.Response:
        if method == "GET":
            self._check_read_path(path)
            if kwargs:
                raise ForbiddenRequest("GET requests carry no body.")
        elif not _grant_checked:
            raise ForbiddenRequest(f"{method} is not allowed without an approved submission.")

        url = self.base_url + path
        redirects = 0
        attempt = 0
        while True:
            parts = urlsplit(url)
            host = parts.hostname or ""
            headers = dict(extra_headers or {})
            if accept:
                headers["Accept"] = accept
            cookie = self._cookie_header(host)
            if cookie:
                headers["Cookie"] = cookie
            await self._bucket.take()
            async with self._sem:
                if max_bytes is not None and method == "GET":
                    resp = None
                    try:
                        async with self._client.stream(
                            method, url, params=params if redirects == 0 else None, headers=headers, **kwargs
                        ) as stream_resp:
                            self.requests_sent.append((method, parts.path))
                            if stream_resp.status_code in (429, 500, 502, 503, 504):
                                resp = stream_resp
                            elif stream_resp.status_code in (301, 302, 303, 307, 308):
                                resp = stream_resp
                            elif stream_resp.status_code >= 400:
                                await stream_resp.aread()
                                resp = stream_resp
                            else:
                                cl = stream_resp.headers.get("content-length")
                                if cl and cl.isdigit() and int(cl) > max_bytes:
                                    raise OstathlyError("File is larger than the allowed size.", max_bytes=max_bytes)
                                buf = bytearray()
                                async for chunk in stream_resp.aiter_bytes():
                                    buf.extend(chunk)
                                    if len(buf) > max_bytes:
                                        raise OstathlyError("File is larger than the allowed size.", max_bytes=max_bytes)
                                # aiter_bytes() already decoded transfer/content encodings; strip those headers
                                # so httpx does not attempt to decompress `buf` a second time.
                                clean_headers = [
                                    (k, v)
                                    for k, v in stream_resp.headers.raw
                                    if k.lower() not in (b"content-encoding", b"transfer-encoding")
                                ]
                                resp = httpx.Response(
                                    stream_resp.status_code,
                                    headers=clean_headers,
                                    content=bytes(buf),
                                    request=stream_resp.request,
                                )
                    except httpx.TimeoutException:
                        resp = None
                    except httpx.TransportError as exc:
                        raise UniversityUnavailable(f"Could not reach {self.host}: {exc.__class__.__name__}")
                else:
                    try:
                        resp = await self._client.request(
                            method, url, params=params if redirects == 0 else None, headers=headers, **kwargs
                        )
                    except httpx.TimeoutException:
                        resp = None
                    except httpx.TransportError as exc:
                        raise UniversityUnavailable(f"Could not reach {self.host}: {exc.__class__.__name__}")
                    self.requests_sent.append((method, parts.path))
            if resp is None or resp.status_code in (429, 500, 502, 503, 504):
                attempt += 1
                if attempt > MAX_RETRIES:
                    if resp is not None and resp.status_code == 429:
                        raise RateLimited("Blackboard is rate limiting requests; try again in a minute.")
                    raise UniversityUnavailable(f"{self.host} is not responding properly right now.")
                retry_after = 0.0
                if resp is not None:
                    try:
                        retry_after = float(resp.headers.get("retry-after", "0"))
                    except ValueError:
                        retry_after = 0.0
                await asyncio.sleep(max(retry_after, 0.5 * 2 ** (attempt - 1)))
                continue

            if host == self.host:
                self._absorb_cookies(resp)

            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("location", "")
                target = httpx.URL(url).join(location)
                if any(marker in target.path for marker in LOGIN_MARKERS):
                    raise SessionExpired("Blackboard session has expired.")
                t_host = target.host or ""
                if method != "GET" or redirects >= 5:
                    raise UniversityUnavailable("Unexpected redirect from Blackboard.")
                if t_host == self.host:
                    self._check_read_path(target.path)
                elif not t_host.endswith(CDN_SUFFIXES):
                    raise ForbiddenRequest(f"Refusing redirect to {t_host}.")
                url = str(target)
                redirects += 1
                continue

            if method != "GET" and resp.status_code >= 400 and resp.status_code != 401:
                raise OstathlyError(
                    f"Blackboard refused the request (HTTP {resp.status_code}).",
                    status=resp.status_code,
                    blackboard_message=_short_message(resp),
                )
            if resp.status_code == 401:
                raise SessionExpired("Blackboard session has expired.")
            if resp.status_code == 403:
                raise OstathlyError("Blackboard refused access to this item for your account.", status=403)
            if resp.status_code == 404:
                raise NotFound("Not found on Blackboard.")
            if resp.status_code >= 400:
                raise OstathlyError(f"Blackboard returned HTTP {resp.status_code}.", status=resp.status_code)
            if max_bytes is not None and len(resp.content) > max_bytes:
                raise OstathlyError("File is larger than the allowed size.", max_bytes=max_bytes)
            return resp

    def _absorb_cookies(self, resp: httpx.Response) -> None:
        changed = False
        for name, value in resp.cookies.items():
            for c in self.record.cookies:
                if c.get("name") == name:
                    if c.get("value") != value:
                        c["value"] = value
                        changed = True
                    break
            else:
                self.record.cookies.append({"name": name, "value": value, "domain": self.host, "path": "/"})
                changed = True
        if changed and self._on_cookies_changed:
            self._on_cookies_changed(self.record)
