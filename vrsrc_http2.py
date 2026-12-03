"""Strict, streaming HTTP/2 transport for the maintainer-only VRSRC mirror.

No fallback to HTTP/1.1; no redirects, proxies, or arbitrary request hosts.
The runtime key is never written to logs or passed in a command line.
"""
from __future__ import annotations

from contextlib import contextmanager
try:
    import httpx
except ImportError:  # Catalog browsing must work without optional mirror dependencies.
    httpx = None

from vrsrc_runtime import MIRROR_ORIGIN

USER_AGENT = "rclone/v1.7 personal-vr-browser/1.2.3"
ALLOWED_RESOURCES = {"/meta.7z"}


class MirrorProtocolError(RuntimeError):
    pass


class StreamAdapter:
    """Small streaming interface used by metadata extraction and its tests."""
    def __init__(self, response):
        self.status = response.status_code
        self.headers = response.headers
        self.http_version = response.http_version
        self._url = str(response.url)
        self._chunks = response.iter_bytes(chunk_size=1024 * 1024)

    def geturl(self):
        return self._url

    def read(self, size=1024 * 1024):
        if size < 1 or size > 1024 * 1024:
            raise ValueError("Mirror stream reads must be 1 MiB or smaller")
        return next(self._chunks, b"")


@contextmanager
def open_mirror(method, relative, key, *, headers=None, client_factory=None):
    """A single pin-checked HTTP/2 request; callers handle 403/304/405."""
    if method not in ("GET", "HEAD") or relative not in ALLOWED_RESOURCES:
        raise ValueError("Unapproved mirror request")
    if not isinstance(key, str) or not key or any(c in key for c in "\r\n"):
        raise ValueError("Invalid runtime key")
    if httpx is None:
        raise MirrorProtocolError("Approved mirror sync needs python3-httpx and python3-h2")
    url = MIRROR_ORIGIN + relative
    extra = dict(headers or {})
    if any(str(name).lower() in ("x-api-key", "host", "user-agent") for name in extra):
        raise ValueError("Cannot override credential/host/User-Agent headers")
    request_headers = {"User-Agent": USER_AGENT, **extra, "X-API-Key": key}
    factory = client_factory or httpx.Client
    with factory(http2=True, follow_redirects=False, trust_env=False,
                 timeout=httpx.Timeout(45.0)) as client:
        with client.stream(method, url, headers=request_headers) as response:
            if response.http_version != "HTTP/2":
                raise MirrorProtocolError("Mirror request did not negotiate HTTP/2")
            if str(response.url) != url:
                raise MirrorProtocolError("Mirror returned a different URL")
            if 300 <= response.status_code < 400 and response.status_code != 304:
                raise MirrorProtocolError("Mirror redirect blocked")
            yield StreamAdapter(response)
