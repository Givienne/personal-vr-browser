import unittest
from unittest.mock import patch
try:
    import httpx
except ImportError:
    httpx = None
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vrsrc_http2 as net


@unittest.skipUnless(httpx is not None, 'Optional HTTPX/H2 client not installed')
class MirrorTransportTests(unittest.TestCase):
    def mock_client(self, handler):
        def factory(**kwargs):
            self.assertTrue(kwargs["http2"])
            self.assertFalse(kwargs["follow_redirects"])
            self.assertFalse(kwargs["trust_env"])
            return httpx.Client(transport=httpx.MockTransport(handler), **kwargs)
        return factory

    def test_requires_http2_and_requested_user_agent(self):
        seen = []
        def handler(request):
            seen.append(request)
            return httpx.Response(200, content=b"small metadata",
                request=request, extensions={"http_version": b"HTTP/2"})
        with net.open_mirror("GET", "/meta.7z", "mock-key",
                            client_factory=self.mock_client(handler)) as result:
            self.assertEqual(result.status, 200)
            self.assertEqual(result.read(1024), b"small metadata")
            self.assertEqual(result.read(1024), b"")
        self.assertEqual(len(seen), 1)
        self.assertEqual(str(seen[0].url), "https://go.srcdl1.xyz/meta.7z")
        self.assertEqual(seen[0].headers["x-api-key"], "mock-key")
        self.assertIn("rclone/v1.7", seen[0].headers["user-agent"])

    def test_http11_is_rejected(self):
        def handler(request):
            return httpx.Response(200, request=request,
                                  extensions={"http_version": b"HTTP/1.1"})
        with self.assertRaisesRegex(net.MirrorProtocolError, "HTTP/2"):
            with net.open_mirror("HEAD", "/meta.7z", "mock-key",
                                 client_factory=self.mock_client(handler)):
                pass

    def test_redirect_blocked_without_following_host(self):
        seen = []
        def handler(request):
            seen.append(str(request.url))
            return httpx.Response(302, headers={"location":"https://evil.invalid"},
                request=request, extensions={"http_version": b"HTTP/2"})
        with self.assertRaisesRegex(net.MirrorProtocolError, "redirect"):
            with net.open_mirror("GET", "/meta.7z", "mock-key",
                                 client_factory=self.mock_client(handler)):
                pass
        self.assertEqual(seen, ["https://go.srcdl1.xyz/meta.7z"])

    def test_only_approved_metadata_route(self):
        for method, path in (("POST","/meta.7z"), ("GET","/game.apk"),
                             ("GET","https://evil.invalid/meta.7z")):
            with self.assertRaises(ValueError):
                with net.open_mirror(method, path, "mock-key"):
                    pass

    def test_caller_cannot_override_key_or_host(self):
        for header in ("Host", "X-API-Key", "user-agent"):
            with self.assertRaises(ValueError):
                with net.open_mirror("GET", "/meta.7z", "mock-key",
                                     headers={header:"evil"}):
                    pass


if __name__=="__main__":
    unittest.main()
