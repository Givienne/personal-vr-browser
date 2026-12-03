import io
import json
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vrsrc_source as src


class MockResponse(io.BytesIO):
    def __init__(self, status=200, headers=None, data=b"fake", url="https://go.srcdl1.xyz/meta.7z"):
        super().__init__(data)
        self.status = status
        self.headers = headers or {}
        self._url = url
    def geturl(self):
        return self._url


class MockKeys:
    def __init__(self):
        self.count = 0
        self.invalidated = 0
    def get(self):
        self.count += 1
        return "temporary-key"
    def invalidate(self, forbidden=False):
        self.invalidated += 1


class MockMirror:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
    @contextmanager
    def open(self, method, relative, key, *, headers=None):
        self.requests.append((method, relative, key, headers))
        answer = self.replies.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        with answer:
            yield answer


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.config = self.data / "server.json"

    def config_file(self, password=""):
        self.config.write_text(json.dumps({"baseUri": "https://go.srcdl1.xyz", "password": password}))

    def source_patches(self, mirror):
        from contextlib import ExitStack
        stack = ExitStack()
        stack.enter_context(patch.object(src, "SOURCE_FILE", self.config))
        stack.enter_context(patch.object(src, "provider_access_enabled", return_value=True))
        stack.enter_context(patch.object(src, "runtime_keys", return_value=MockKeys()))
        stack.enter_context(patch.object(src, "open_mirror", mirror.open))
        return stack

    def test_inaccessible_private_config_does_not_break_status(self):
        protected = Mock()
        protected.is_file.side_effect = PermissionError("config is private")
        with patch.object(src, "SOURCE_FILE", protected), patch.object(src, "provider_access_enabled", return_value=False):
            self.assertEqual(src.source_state(self.data)["state"], "authorization_required")
        with patch.object(src, "SOURCE_FILE", protected), patch.object(src, "provider_access_enabled", return_value=True):
            self.assertEqual(src.source_state(self.data)["state"], "error")

    def test_disabled_sync_does_not_read_private_config(self):
        with patch.object(src, "provider_access_enabled", return_value=False), patch.object(src, "read_source") as cfg:
            self.assertFalse(src.sync_metadata(self.data, lambda _: ([], 0), lambda *_: None))
            cfg.assert_not_called()

    def test_only_exact_mirror_origin_accepted(self):
        bad = ("https://elsewhere.invalid", "https://go.srcdl1.xyz.evil.invalid",
               "https://go.srcdl1.xyz:1234", "http://go.srcdl1.xyz",
               "https://go.srcdl1.xyz@evil.invalid", "https://go.srcdl1.xyz/elsewhere")
        for base in bad:
            self.config.write_text(json.dumps({"baseUri": base}))
            with patch.object(src, "SOURCE_FILE", self.config), self.assertRaises(ValueError):
                src.read_source()
        self.config_file()
        with patch.object(src, "SOURCE_FILE", self.config):
            self.assertEqual(src.read_source()["baseUri"], "https://go.srcdl1.xyz/")

    def test_no_public_mirror_api(self):
        self.assertFalse(hasattr(src, "remote_url"))
        self.assertFalse(hasattr(src, "list_remote_files"))

    def test_reject_unrelated_resources(self):
        with patch.object(src, "provider_access_enabled", return_value=True):
            with self.assertRaises(ValueError):
                with src._mirror_request("GET", "https://hostile.invalid/"):
                    pass

    def test_403_retries_once_with_new_key(self):
        keys = MockKeys()
        mirror = MockMirror([MockResponse(status=403), MockResponse()])
        with patch.object(src, "provider_access_enabled", return_value=True), \
             patch.object(src, "runtime_keys", return_value=keys), \
             patch.object(src, "open_mirror", mirror.open):
            with src._mirror_request("HEAD", "/meta.7z") as response:
                self.assertEqual(response.status, 200)
        self.assertEqual(keys.invalidated, 1)
        self.assertEqual(len(mirror.requests), 2)
        self.assertEqual([item[2] for item in mirror.requests], ["temporary-key"] * 2)

    def test_403_twice_fails(self):
        keys = MockKeys()
        mirror = MockMirror([MockResponse(status=403), MockResponse(status=403)])
        with patch.object(src, "provider_access_enabled", return_value=True), \
             patch.object(src, "runtime_keys", return_value=keys), \
             patch.object(src, "open_mirror", mirror.open):
            with self.assertRaises(src.AuthenticationUnavailable):
                with src._mirror_request("GET", "/meta.7z"):
                    pass
        self.assertEqual(keys.invalidated, 1)

    def test_unchanged_etag_skips_get(self):
        (self.data / "meta.7z").write_bytes(b"cached")
        (self.data / "catalog.json").write_text("[]")
        src._write_probe(self.data, {"etag": '"A"', "checkedAt": 0, "downloadedAt": 1})
        self.config_file()
        mirror = MockMirror([MockResponse(headers={"ETag": '"A"'})])
        with self.source_patches(mirror):
            self.assertTrue(src.sync_metadata(self.data, lambda _: ([], 0), lambda *_: None))
        self.assertEqual([r[0] for r in mirror.requests], ["HEAD"])

    def test_download_persists_before_extract_and_no_bare_p(self):
        self.config_file()
        mirror = MockMirror([MockResponse(headers={"ETag": '"NEW"'}),
                             MockResponse(headers={"ETag": '"NEW"'}, data=b"filebytes")])
        def fake_extract(cmd, **kwargs):
            self.assertNotIn("-p", cmd)
            self.assertEqual(kwargs.get("input"), "\n")
            archive = self.data / "meta.7z"
            self.assertEqual(archive.read_bytes(), b"filebytes")
            out = next(s[2:] for s in cmd if s.startswith("-o"))
            Path(out, "VRP-GameList.txt").write_text("sample")
            official = Path(out, ".meta")
            official.mkdir()
            (official / "upload.config").write_text("[official]\ntype = sftp\n")
            return subprocess.CompletedProcess(cmd, 0)
        with self.source_patches(mirror), \
             patch.object(src.shutil, "which", return_value="/usr/bin/7z"), \
             patch.object(src.subprocess, "run", side_effect=fake_extract):
            self.assertTrue(src.sync_metadata(self.data,
                          lambda _: ([{"id": "org.example.app"}], 0),
                          lambda entries, root: (root / "catalog.json").write_text(json.dumps(entries))))
            self.assertTrue(src.sync_metadata(self.data, lambda _: ([], 0), lambda *_: None))
        self.assertEqual([r[0] for r in mirror.requests], ["HEAD", "GET"])
        self.assertTrue((self.data / ".meta" / "upload.config").is_file())
        self.assertEqual((self.data / ".meta" / "upload.config").stat().st_mode & 0o777, 0o600)
        self.assertFalse(src._probe_headers(self.data)["pendingParse"])

    def test_failed_extract_never_redownloads_archive(self):
        self.config_file()
        mirror = MockMirror([MockResponse(headers={"ETag": '"FAIL"'}),
                             MockResponse(headers={"ETag": '"FAIL"'}, data=b"saved")])
        def bad_extract(cmd, **kwargs):
            raise subprocess.CalledProcessError(2, cmd)
        with self.source_patches(mirror), \
             patch.object(src.shutil, "which", return_value="/usr/bin/7z"), \
             patch.object(src.subprocess, "run", side_effect=bad_extract):
            self.assertFalse(src.sync_metadata(self.data, lambda _: ([], 0), lambda *_: None))
            self.assertFalse(src.sync_metadata(self.data, lambda _: ([], 0), lambda *_: None))
        self.assertEqual((self.data / "meta.7z").read_bytes(), b"saved")
        self.assertEqual([r[0] for r in mirror.requests], ["HEAD", "GET"])
        self.assertTrue(src._probe_headers(self.data)["pendingParse"])

    def test_failed_extract_can_recover_from_saved_archive(self):
        self.config_file()
        (self.data / "meta.7z").write_bytes(b"previous")
        src._write_probe(self.data, {"pendingParse": True, "lastFailedAt": 1, "downloadedAt": 1})
        mirror = MockMirror([])
        def recover(cmd, **kwargs):
            out = next(s[2:] for s in cmd if s.startswith("-o"))
            Path(out, "VRP-GameList.txt").write_text("sample")
            return subprocess.CompletedProcess(cmd, 0)
        with self.source_patches(mirror), \
             patch.object(src.shutil, "which", return_value="/usr/bin/7z"), \
             patch.object(src.subprocess, "run", side_effect=recover):
            self.assertTrue(src.sync_metadata(self.data,
                            lambda _: ([{"id": "org.example.app"}], 0),
                            lambda entries, root: (root / "catalog.json").write_text(json.dumps(entries))))
        self.assertEqual(mirror.requests, [])
        self.assertFalse(src._probe_headers(self.data)["pendingParse"])


if __name__ == "__main__":
    unittest.main()
