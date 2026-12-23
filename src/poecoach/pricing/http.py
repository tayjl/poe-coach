"""One small HTTPS request: honest User-Agent, no cookies, no redirects, size and time limits."""

from __future__ import annotations

import http.client
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

from poecoach.engine.manager import _UA as USER_AGENT

_READ_TIMEOUT = 10  # seconds, for connect and for each socket read
_TOTAL_TIMEOUT = 30  # seconds, for the whole answer
_MAX_BYTES = 8 * 1024 * 1024  # after decompression; the largest real answer is under 1 MB
_CHUNK = 64 * 1024

Opener = Callable[[urllib.request.Request], AbstractContextManager[Any]]


class NoAnswer(Exception):
    """Offline, refused, timed out: the server did not answer."""


class BadAnswer(Exception):
    """The server answered with something we can't use: too big, corrupt or the wrong shape."""


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]  # lower-case names
    body: bytes


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # a 3xx comes back as a plain status, so we only ever talk to the host we chose


def _opener() -> urllib.request.OpenerDirector:
    # build_opener adds no cookie handler, so a Set-Cookie answer is never stored or sent back. Not
    # made at import: newer Pythons choose then who checks the certificates (see ui/app.py).
    return urllib.request.build_opener(_NoRedirect)


def _open(req: urllib.request.Request) -> AbstractContextManager[Any]:
    return _opener().open(req, timeout=_READ_TIMEOUT)


def conditional(validator: str | None) -> dict[str, str]:
    """Header for a stored ETag or Last-Modified value. An ETag is quoted; a date never is."""
    if not validator:
        return {}
    is_etag = validator.startswith(('"', "W/"))
    return {"If-None-Match" if is_etag else "If-Modified-Since": validator}


def validator_of(resp: Response) -> str | None:
    return resp.headers.get("etag") or resp.headers.get("last-modified")


def retry_after(resp: Response, now: datetime) -> float:
    """Seconds the server asked us to wait, 0 when it didn't say."""
    value = resp.headers.get("retry-after", "").strip()
    if not value:
        return 0.0
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except ValueError:
        return 0.0
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return max(0.0, (when - now).total_seconds())


def send(
    url: str,
    opener: Opener | None = None,
    headers: Mapping[str, str] | None = None,
) -> Response:
    """GET. Any HTTP status is a Response, 304 and 4xx included."""
    if not url.startswith("https://"):
        raise ValueError("only https is allowed")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            **(headers or {}),
        },
    )
    deadline = time.monotonic() + _TOTAL_TIMEOUT
    try:
        try:
            answer = (opener or _open)(req)
        except urllib.error.HTTPError as e:  # urllib raises for 304, 4xx and 5xx
            answer = e
        with answer as resp:
            head = {k.lower(): v for k, v in resp.headers.items()}
            return Response(resp.status, head, _read(resp, head, deadline))
    except (OSError, http.client.HTTPException) as e:  # URLError and timeouts are OSErrors
        raise NoAnswer(str(getattr(e, "reason", e) or type(e).__name__)) from e


def _read(resp: Any, head: dict[str, str], deadline: float) -> bytes:
    unzip = zlib.decompressobj(31) if head.get("content-encoding", "").lower() == "gzip" else None
    out = bytearray()
    while chunk := resp.read(_CHUNK):
        if time.monotonic() > deadline:
            raise NoAnswer("the answer took too long")
        try:
            out += unzip.decompress(chunk, _MAX_BYTES + 1) if unzip else chunk
        except zlib.error as e:
            raise BadAnswer("corrupt gzip data") from e
        if len(out) > _MAX_BYTES:
            raise BadAnswer("the answer is too large")
    if unzip and out and not unzip.eof:
        raise BadAnswer("the answer was cut short")
    return bytes(out)
