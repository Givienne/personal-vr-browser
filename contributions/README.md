# Private contribution tools

The contribution utilities are administrator-only; no public HTTP endpoint
invokes them or exposes device inventory, credentials, or APKs.

## Scan an authorized connected Quest (read-only)

On your **local computer with ADB and Quest USB debugging**, not the VPS:

```bash
cd contributions
python3 device_scan.py \\
  --catalog /path/to/catalog.json
```

Add `--serial SERIAL` if more than one authorized device is connected.
This performs `adb shell pm list packages -f -3 --show-versioncode`;
it does **not** pull APKs, use a mirror key, or upload files.
Missing and newer version codes are candidates.

Android package paths can include split APKs. Splits are intentionally
excluded from automatic single-APK staging, rather than uploading a broken
partial install.

## Privately stage apps you are permitted to redistribute

Only for your own builds or software whose rights holder has authorized
redistribution, create an owner-only allowlist (JSON array of package IDs),
and a private mode-0700 staging directory. Do not include personal app data.

```bash
python3 device_scan.py \\
  --catalog /path/to/catalog.json \\
  --pull-approved \\
  --allowlist /private/redistribution-allowlist.json \\
  --incoming /private/authorized-apks
```

The allowlist file must be mode 0600. Each candidate is revalidated with
`aapt2` after ADB copying. Split packages are skipped.

`auto_contribute.py --device --pull-approved --allowlist ...` incorporates
that inventory/staging step into its periodic detection loop, including a
read-only dry-run. Without `--send`, it never transfers anything.

## Provider upload (not yet verified against the live service)

When VRSRC approves the app and issues runtime credentials, its authenticated
mirror metadata sync preserves `meta.7z` and extracts **only the official**
`.meta/upload.config` into the private catalog data directory.
The stored `meta-probe.json` includes a SHA256 record of that configuration.
`provider_upload.py` verifies its position and provenance; no arbitrary
user-named upload config can be used. The target remote must be a section in
that official configuration.

The provider-specific remote naming/path layout is still unverified. The
adapter currently requires a private operator-specified layout, so the
**final VRSRC contribution format has not been proven**. Never invent an
upload path or run the `--send` flag before confirming its expectations and
obtaining permissions.

Uploads also require `VRSRC_ACCESS_APPROVED=1`,
`VRSRC_UPLOAD_AUTHORIZED=1`, an explicit allowlist, a connected device,
and the `--send` flag. Rclone's successful transfer is *not* evidence of
provider acceptance. No device or mirror access is attempted during unit
tests. The legacy manual queue/preflight tools remain offline.

Only redistribute material you have rights to distribute.
