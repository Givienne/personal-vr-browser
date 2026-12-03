import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from device_scan import (adb_command, installed_candidates, parse_installed,
                         stage_approved, approved_packages)

SAMPLE = (
    "package:/data/app/~~abc/com.example.one-xyz/base.apk=com.example.one versionCode:8\n"
    "package:/data/app/~~def/com.example.other-abc/base.apk=com.example.other versionCode:2\n"
)


class DeviceInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text(json.dumps([
            {"packageName": "com.example.one", "version": "7"},
            {"packageName": "com.example.other", "version": "2"}]))
        self.incoming = self.root / "private"
        self.incoming.mkdir(mode=0o700)
        self.allowlist = self.root / "allowlist.json"
        self.allowlist.write_text(json.dumps(["com.example.one"]))
        self.allowlist.chmod(0o600)

    def runner(self, command, **kwargs):
        self.assertEqual(command[0:2], ["adb", "-s"] if "-s" in command[:2] else ["adb", "shell"])
        if "list" in command:
            return subprocess.CompletedProcess(command, 0, SAMPLE, "")
        if "path" in command:
            return subprocess.CompletedProcess(command, 0,
                "package:/data/app/~~abc/com.example.one-xyz/base.apk\n", "")
        if "pull" in command:
            Path(command[-1]).write_bytes(b"mock APK")
            return subprocess.CompletedProcess(command, 0, "1 file pulled", "")
        raise AssertionError(command)

    def test_parse_quest_installed_packages(self):
        rows = parse_installed(SAMPLE)
        self.assertEqual(rows["com.example.one"]["versionCode"], 8)
        self.assertEqual(rows["com.example.one"]["devicePath"],
                         "/data/app/~~abc/com.example.one-xyz/base.apk")

    def test_readonly_scan_filters_installed_versions(self):
        calls = []
        def runner(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0, SAMPLE, "")
        result = installed_candidates(self.catalog, serial="ABC123", runner=runner)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["package"], "com.example.one")
        self.assertEqual(result[0]["catalogVersionCode"], 7)
        self.assertEqual(result[0]["reason"], "newer version")
        self.assertEqual(calls, [["adb", "-s", "ABC123", "shell", "pm", "list",
                                  "packages", "-f", "-3", "--show-versioncode"]])

    def test_unlisted_quest_package_is_candidate(self):
        self.catalog.write_text("[]")
        self.assertEqual(len(installed_candidates(self.catalog, runner=self.runner)), 2)

    def test_malformed_device_list_does_not_turn_into_updates(self):
        with self.assertRaises(ValueError):
            parse_installed("package:com.example.one\n")
        with self.assertRaises(ValueError):
            parse_installed(SAMPLE + SAMPLE.splitlines()[0] + "\n")

    def test_serial_cannot_be_command_option(self):
        for value in ("--transport-id=2", "ABC 123", "$(rm -rf /)"):
            with self.assertRaises(ValueError):
                adb_command(value)

    def test_refuses_nonprivate_allowlist(self):
        self.allowlist.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "owner-only"):
            approved_packages(self.allowlist)

    def test_no_apk_pulled_without_allowlist(self):
        candidate = [{"package":"com.example.other","versionCode":2,
                      "devicePath":"/data/app/~~def/com.example.other-abc/base.apk"}]
        self.assertEqual(stage_approved(candidate, incoming=self.incoming,
                          allowlist=self.allowlist, runner=self.runner), [])

    def test_authorized_device_apk_can_be_staged(self):
        candidate = [{"package":"com.example.one","versionCode":8,
                      "devicePath":"/data/app/~~abc/com.example.one-xyz/base.apk"}]
        with patch("device_scan.require_apk_identity") as validate:
            staged = stage_approved(candidate, incoming=self.incoming,
                                    allowlist=self.allowlist, runner=self.runner)
        self.assertEqual([p.name for p in staged], ["com.example.one-v8.apk"])
        self.assertEqual(staged[0].stat().st_mode & 0o777, 0o600)
        validate.assert_called_once()

    def test_split_packages_not_staged_as_partial_app(self):
        candidate = [{"package":"com.example.one","versionCode":8,
                      "devicePath":"/data/app/~~abc/com.example.one-xyz/base.apk"}]
        commands = []
        def split_runner(cmd, **kwargs):
            commands.append(cmd)
            return subprocess.CompletedProcess(cmd, 0,
                "package:/data/app/~~abc/com.example.one-xyz/base.apk\n"
                "package:/data/app/~~abc/com.example.one-xyz/split_config.arm64.apk\n", "")
        self.assertEqual(stage_approved(candidate,incoming=self.incoming,
                          allowlist=self.allowlist,runner=split_runner), [])
        self.assertFalse(any("pull" in cmd for cmd in commands))


if __name__ == "__main__":
    unittest.main()
