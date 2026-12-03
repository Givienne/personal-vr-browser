# Personal VR Browser

A small, self-hosted VR library browser for personal use. The interface is a
plain file listing with search, sorting, cover previews and individual file
downloads. It uses Python's standard library on the server and vanilla HTML,
CSS and JavaScript in the browser.

This project is independent of VR CyberDeck. It supports a compatible metadata
format but does not include CyberDeck, its credentials, or a copy of the vrSrc
catalog. Access to third-party services and distribution of game files require
permission from the relevant provider and rights holders.

## Running locally

Requires Python 3.12 or newer. The offline catalog browser needs no additional\nPython packages. Approved VRSRC metadata synchronization requires `python3-httpx`\nand `python3-h2` (Ubuntu 24.04 APT packages) for mandatory HTTP/2.

```sh
python3 app.py serve --demo
```

Open <http://127.0.0.1:4010/>. Demo mode displays a small fictional catalog and
does not contact third-party services.

Run the tests with:

```sh
python3 -m unittest discover -s tests -v
```

## Catalog and downloads

The application reads the following files from its data directory:

```text
data/
  catalog.json
  covers/
    org.example.app.jpg
  packages/
    org.example.app/
      example.zip
```

Import a local, authorized semicolon-delimited game list:

```sh
python3 import_catalog.py /path/to/GameList.txt --data-dir ./data
python3 app.py --data-dir ./data serve
```

`import_covers.py` is an optional administrator tool for copying matching JPGs
from a previously extracted metadata bundle. Its default destination is
`/srv/storage/vr-library`, and it requires that a catalog is already present.
Do not commit metadata archives, game binaries, or user-specific data.

Files placed in `packages/<package-id>/` become individually downloadable.
Only archive and app extensions recognized by the server are listed. There is
no download-all endpoint.

## Deployment

`install-ubuntu.sh` installs a dedicated systemd service on Ubuntu, bound to
`127.0.0.1:4010`. It expects the code at `/opt/vialenne-vr` and data at
`/srv/storage/vr-library`. Configure your HTTPS reverse proxy separately and
add authentication before allowing access to private files.

Provider access is **developer/maintainer-only**. The public HTTP server does not
serve remote mirror files or remote directory listings, even to logged-in friends.
Only separately authorized local files may be served through the local download
endpoint. Cached metadata remains readable through the private catalog browser.

The provider runtime client requests a short-lived key using a client ID and
private build secret at POST https://vrsrc.fyi/api/mirror/app-key. It caches keys
in memory, refreshes them after refreshAfter, retries once after a mirror 403,
and backs off after an app-key 503. The build secret is never committed.
The mirror is pinned to https://go.srcdl1.xyz with **no redirects**. A
persisted meta.7z plus conditional HEAD avoids repeated 150-MB downloads.\nMirror metadata requests require negotiated HTTP/2 and a User-Agent including\n`rclone/v1.7`. Failed archive extraction preserves `meta.7z` with a retry\ncooldown rather than downloading the archive again every hour.\nThe authenticated metadata archive may supply `.meta/upload.config`; the\nconfig is preserved privately, and must not be published.

The source configuration lives in /etc/vialenne-vr/ServerInfo.json; credentials
can be supplied only after approval via /etc/vialenne-vr/runtime.env (mode 0600,
owned by root). Never check either file into Git.

The repository intentionally omits server configuration, game files,
credentials, cached catalogs and cover images.

## API

- `GET /api/status` — library and sync status
- `GET /api/games` — paginated catalog with search and sorting
- `GET /api/games/<package>` — game details and available files
- `GET /covers/<package>` — cached artwork
- `GET /api/download/<package>/<filename>` — locally hosted individual file

There is no public remote mirror endpoint. Upstream metadata synchronization
requires provider approval and developer-only runtime credentials.

## Device-based version discovery and private contributions

Run the read-only `contributions/device_scan.py` on the computer where your
authorized Quest/Android device is connected. It queries the device's installed
third-party package IDs, APK paths and version codes with ADB, then compares
them to a locally supplied `catalog.json` (parsed from GameList.txt). Missing
and newer packages are reported automatically; no pasted manifests or
manually prepared release lists are needed.

The device inventory alone does **not** copy APKs. Copying installed APKs
requires a separate operator-controlled JSON allowlist of packages which the
maintainer owns or has explicit redistribution permission for. Split-APK
installations are detected but deliberately not staged as incomplete apps.

The contribution pipeline remains administrator-only and disabled by default.
Its rclone adapter accepts only `.meta/upload.config` extracted from the
authenticated `meta.7z` metadata sync, with archive-presence and SHA256
provenance checks. An arbitrary same-named file is not accepted.
See `contributions/README.md` for safe read-only commands.

**Important limitations:**

- VRSRC has not yet issued an app-specific client ID or build secret.
- The application does not distribute mirror games to friends through the
  developer's key.
- The actual VRSRC upload destination layout and acceptance rules still need
  to be verified using the official config and an approved test.
- Live HTTP/2 mirror access, password-protected 7-Zip extraction and device
  staging have been designed for separate integration tests. Mock tests alone
  do not demonstrate successful VRSRC uploads.

## License

MIT. See [LICENSE](LICENSE).