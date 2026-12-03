"""Real 7-Zip password-prompt regression; uses a tiny local fixture, no VRSRC traffic."""
import base64
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import vrsrc_source as source


class TinyMirror:
    def __init__(self, archive):
        self.archive = archive
        self.calls = []

    @contextmanager
    def open(self, method, relative, key, *, headers=None):
        self.calls.append((method, relative))
        class Response(io.BytesIO):
            status = 200
            def __init__(self, data):
                super().__init__(data)
                self.headers = {'ETag':'"local-encrypted-fixture"'}
        with Response(b'' if method == 'HEAD' else self.archive) as response:
            yield response


class RealSevenZipTests(unittest.TestCase):
    def test_password_protected_meta_extracts_from_stdin(self):
        extractor = shutil.which('7zz') or shutil.which('7z')
        if not extractor:
            self.skipTest('Install p7zip-full or 7zz for the real extractor test')
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            inputs = data / 'fixture'
            inputs.mkdir()
            (inputs/'GameList.txt').write_text(
                'Game Name;Package Name;Version Code;Release Name\n'
                'Real Fixture;org.example.fixture;7;Real Fixture v7\n')
            archive = data/'fixture.7z'
            create = subprocess.run(
                [extractor, 'a', '-t7z', '-mhe=on', '-pfixture-password',
                 str(archive), 'GameList.txt'],
                cwd=inputs, capture_output=True, text=True, timeout=40)
            self.assertEqual(create.returncode, 0, create.stderr)
            mirror = TinyMirror(archive.read_bytes())
            config = data/'ServerInfo.json'
            config.write_text(json.dumps({
                'baseUri':'https://go.srcdl1.xyz',
                'password':base64.b64encode(b'fixture-password').decode('ascii')}))
            with patch.object(source, 'SOURCE_FILE', config), \\
                 patch.object(source, 'provider_access_enabled', return_value=True), \\
                 patch.object(source, 'runtime_keys') as keys, \\
                 patch.object(source, 'open_mirror', mirror.open):
                keys.return_value.get.return_value = 'fixture-short-lived-key'
                self.assertTrue(source.sync_metadata(data, app.parse_gamelist,
                                                     app.write_catalog), 'Actual encrypted archive did not extract')
            entries = json.loads((data/'catalog.json').read_text('utf-8'))
            self.assertEqual(entries[0]['id'], 'org.example.fixture')
            self.assertEqual(entries[0]['version'], '7')
            self.assertEqual(mirror.calls, [('HEAD','/meta.7z'),('GET','/meta.7z')])
            self.assertTrue((data/'meta.7z').is_file())


if __name__=='__main__':
    unittest.main()
