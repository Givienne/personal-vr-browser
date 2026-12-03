#!/usr/bin/env python3
"""Read installed Android APK versions from an authorized device over ADB.

Defaults to inventory-only. No APK contents are copied, no network uploads.
Only explicitly allowlisted redistribution-authorized single-APK packages
can be copied to a private staging folder when --pull-approved is supplied.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from auto_contribute import catalog_codes
from apk_validation import require_apk_identity

PACKAGE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$")
VERSION = re.compile(r"^package:(?P<apk>/[^\r\n ]+\.apk)=(?P<package>[A-Za-z0-9_.]+) versionCode:(?P<code>[0-9]+)$")
ADB_SERIAL = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
APK_PATH = re.compile(r"^package:(/[^\r\n ]+\.apk)$")
MAX_LIST_BYTES = 2_000_000


def adb_command(serial=None):
    if serial is not None and not ADB_SERIAL.fullmatch(serial):
        raise ValueError("Invalid ADB device serial")
    return ["adb"] + (["-s", serial] if serial else [])


def adb_text(args, *, serial=None, runner=None):
    run = runner or subprocess.run
    result = run(adb_command(serial) + args, capture_output=True,
                 text=True, timeout=30, check=True)
    output = result.stdout
    if len(output) > MAX_LIST_BYTES:
        raise ValueError("ADB response too large")
    return output


def parse_installed(text):
    """Strict parser for `pm list packages -f -3 --show-versioncode` output."""
    if not isinstance(text, str) or len(text) > MAX_LIST_BYTES:
        raise ValueError("Invalid device package listing")
    items = {}
    for row in text.splitlines():
        if not row.strip():
            continue
        match = VERSION.fullmatch(row.strip())
        if not match:
            raise ValueError("Unsupported ADB version-list response")
        package = match["package"]
        path = match["apk"]
        code = int(match["code"])
        if not PACKAGE.fullmatch(package) or code < 0:
            raise ValueError("Unsafe device package identity")
        if package in items:
            raise ValueError("Duplicate installed package")
        items[package] = {"package":package,"versionCode":code,"devicePath":path}
    return items


def installed_candidates(catalog, *, serial=None, runner=None):
    """Only read third-party installed package metadata (no app data/permissions)."""
    data = adb_text(["shell", "pm", "list", "packages", "-f", "-3",
                     "--show-versioncode"], serial=serial, runner=runner)
    installed = parse_installed(data)
    known = catalog_codes(Path(catalog))
    return [
        {**item, "catalogVersionCode": known.get(package),
         "reason": "not listed" if package not in known else "newer version"}
        for package,item in sorted(installed.items())
        if item["versionCode"] > known.get(package, -1)
    ]


def approved_packages(filename):
    """Local explicit allowlist of app package IDs the operator may redistribute."""
    path = Path(filename)
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("Authorized package file must be owner-only (chmod 600)")
    content = json.loads(path.read_text("utf-8"))
    if not isinstance(content, list) or len(content) > 1000:
        raise ValueError("Approved packages must be a short JSON list")
    if not all(isinstance(pkg, str) and PACKAGE.fullmatch(pkg) for pkg in content):
        raise ValueError("Invalid authorized package name")
    return set(content)


def stage_approved(candidates, *, incoming, allowlist, serial=None, runner=None):
    """Copy only explicitly authorized single-APK apps, never installed app data.

    Split APK apps need their own verified bundle handling and are skipped.
    """
    incoming = Path(incoming)
    if incoming.is_symlink() or not incoming.is_dir() or incoming.stat().st_mode & 0o077:
        raise ValueError("Private staging directory must already exist with mode 0700")
    allowed = approved_packages(allowlist)
    run = runner or subprocess.run
    results = []
    for candidate in candidates:
        package, version = candidate["package"], candidate["versionCode"]
        if package not in allowed:
            continue
        paths = adb_text(["shell", "pm", "path", package], serial=serial, runner=run)
        locations = [m.group(1) for row in paths.splitlines()
                     if (m := APK_PATH.fullmatch(row.strip()))]
        if len(locations) != 1 or locations[0] != candidate["devicePath"]:
            # Can't upload a partial split install as a valid distributable.
            continue
        output = incoming / f"{package}-v{version}.apk"
        if output.exists() or output.is_symlink():
            continue
        fd, tempname = tempfile.mkstemp(prefix=".adb-", suffix=".apk", dir=incoming)
        os.close(fd)
        temp = Path(tempname)
        try:
            run(adb_command(serial) + ["pull", locations[0], str(temp)],
                capture_output=True, text=True, check=True, timeout=300)
            require_apk_identity(temp, package, version)
            os.chmod(temp, 0o600)
            os.replace(temp, output)
            results.append(output)
        finally:
            temp.unlink(missing_ok=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--serial", help="ADB device serial if more than one device is attached")
    parser.add_argument("--pull-approved", action="store_true")
    parser.add_argument("--allowlist", type=Path, help="Private JSON list of redistributable package IDs")
    parser.add_argument("--incoming", type=Path, help="Private directory for approved APK staging")
    args = parser.parse_args()
    if args.pull_approved and (args.allowlist is None or args.incoming is None):
        parser.error("--pull-approved requires --allowlist and --incoming")
    try:
        candidates = installed_candidates(args.catalog, serial=args.serial)
        print(json.dumps(candidates, indent=2))
        if args.pull_approved:
            copied = stage_approved(candidates, incoming=args.incoming,
                                    allowlist=args.allowlist, serial=args.serial)
            print(f"Staged {len(copied)} explicitly authorized APK(s). No uploads performed.")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Device scan failed ({type(exc).__name__}): {exc}\n")


if __name__ == "__main__":
    main()
