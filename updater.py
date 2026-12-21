"""Secure GitHub Releases updater for Display Control (Windows)."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

REPOSITORY = "GelloCruz/Display-Control"
RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
SETUP_ASSET = "DisplayControl_Setup.exe"
CHECKSUM_ASSET = f"{SETUP_ASSET}.sha256"
MIN_INSTALLER_SIZE = 100_000


def version_tuple(value):
    """Convert a release version to comparable numeric parts."""
    parts = []
    for part in str(value).lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    parts = parts or [0]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts)


def _request(url, timeout=15, accept=None):
    headers = {"User-Agent": "Display-Control-Updater"}
    if accept:
        headers["Accept"] = accept
    return urllib.request.Request(url, headers=headers)


def latest_release(timeout=12):
    """Return the latest stable release and its installer checksum location."""
    with urllib.request.urlopen(
        _request(RELEASE_API, timeout, "application/vnd.github+json"),
        timeout=timeout,
    ) as response:
        data = json.loads(response.read().decode("utf-8"))

    if data.get("draft") or data.get("prerelease"):
        raise ValueError("The latest GitHub release is a draft or prerelease.")

    assets = data.get("assets", [])
    asset = next((item for item in assets if item.get("name") == SETUP_ASSET), None)
    checksum_asset = next(
        (item for item in assets if item.get("name") == CHECKSUM_ASSET), None
    )
    if not asset or not asset.get("browser_download_url"):
        raise ValueError(f"The GitHub release does not contain {SETUP_ASSET}.")

    # GitHub may expose an asset digest directly. The workflow also publishes a
    # checksum sidecar so integrity verification works consistently.
    digest = str(asset.get("digest") or "")
    sha256 = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
    checksum_url = checksum_asset.get("browser_download_url") if checksum_asset else None
    version = str(data.get("tag_name", "")).lstrip("vV")
    if not version:
        raise ValueError("GitHub returned a release without a version tag.")

    return {
        "version": version,
        "url": asset["browser_download_url"],
        "sha256": sha256 or None,
        "checksum_url": checksum_url,
        "html_url": data.get(
            "html_url", f"https://github.com/{REPOSITORY}/releases/latest"
        ),
        "notes": data.get("body", "") or "No release notes were provided.",
    }


def _read_checksum(checksum_url, timeout):
    with urllib.request.urlopen(_request(checksum_url, timeout), timeout=timeout) as response:
        content = response.read(4096).decode("utf-8", errors="replace")
    match = re.search(r"\b([a-fA-F0-9]{64})\b", content)
    if not match:
        raise RuntimeError("The release checksum file is missing a valid SHA-256 hash.")
    return match.group(1).lower()


def download_installer(
    url, progress=None, timeout=30, sha256=None, checksum_url=None
):
    """Download the installer, report byte progress, and verify its SHA-256 hash."""
    expected_hash = (sha256 or "").strip().lower()
    if not expected_hash and checksum_url:
        expected_hash = _read_checksum(checksum_url, timeout)
    if not re.fullmatch(r"[a-f0-9]{64}", expected_hash):
        raise RuntimeError("The installer checksum is unavailable or invalid.")

    folder = Path(tempfile.mkdtemp(prefix="DisplayControlUpdate_"))
    destination = folder / SETUP_ASSET
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(_request(url, timeout=timeout), timeout=timeout) as response:
            total = int(response.headers.get("Content-Length", 0) or 0)
            received = 0
            with destination.open("wb") as output:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
                    if progress:
                        progress(received, total)

        if not destination.exists() or destination.stat().st_size < MIN_INSTALLER_SIZE:
            raise RuntimeError("The downloaded installer appears incomplete.")

        actual_hash = digest.hexdigest()
        if actual_hash != expected_hash:
            raise RuntimeError(
                "Installer integrity verification failed. The downloaded file "
                "does not match the SHA-256 checksum published with the release."
            )
        return destination
    except Exception:
        try:
            destination.unlink(missing_ok=True)
            folder.rmdir()
        except OSError:
            pass
        raise


def launch_installer_after_exit(
    installer, app_exe, process_id=None, version="", notes="", release_url=""
):
    """Wait for Display Control to exit, show Inno Setup's real progress UI, and relaunch."""
    installer = Path(installer).resolve()
    app_exe = Path(app_exe).resolve()
    script = installer.parent / "install_update.ps1"
    process_id = int(process_id or os.getpid())

    script.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        "$installer = $env:DISPLAYCONTROL_INSTALLER\n"
        "$app = $env:DISPLAYCONTROL_APP\n"
        "$appPid = [int]$env:DISPLAYCONTROL_PID\n"
        "$log = Join-Path (Split-Path -Parent $installer) 'DisplayControl_Update.log'\n"
        "$deadline = (Get-Date).AddSeconds(60)\n"
        "while (Get-Process -Id $appPid -ErrorAction SilentlyContinue) {\n"
        "  if ((Get-Date) -ge $deadline) {\n"
        "    Add-Type -AssemblyName System.Windows.Forms\n"
        "    [System.Windows.Forms.MessageBox]::Show('Display Control did not close in time. The update was not started. Please close the app and try again.', 'Display Control Update', 'OK', 'Warning') | Out-Null\n"
        "    exit 2\n"
        "  }\n"
        "  Start-Sleep -Milliseconds 300\n"
        "}\n"
        "try {\n"
        "  # /SILENT keeps Inno Setup's native installation progress window visible.\n"
        "  $setupArgs = @('/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', ('/LOG=\"' + $log + '\"'))\n"
        "  $setup = Start-Process -FilePath $installer -ArgumentList $setupArgs -PassThru -Wait\n"
        "  if ($setup.ExitCode -eq 0) {\n"
        "    $dataDir = Join-Path $env:APPDATA 'DisplayControl'\n"
        "    New-Item -ItemType Directory -Force -Path $dataDir | Out-Null\n"
        "    $pending = [ordered]@{\n"
        "      version = $env:DISPLAYCONTROL_VERSION\n"
        "      notes = $env:DISPLAYCONTROL_NOTES\n"
        "      url = $env:DISPLAYCONTROL_RELEASE_URL\n"
        "      installed_at = (Get-Date).ToString('o')\n"
        "    }\n"
        "    $pending | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $dataDir 'pending_update.json') -Encoding UTF8\n"
        "    if (Test-Path -LiteralPath $app) { Start-Process -FilePath $app }\n"
        "  } else {\n"
        "    Add-Type -AssemblyName System.Windows.Forms\n"
        "    [System.Windows.Forms.MessageBox]::Show(('The update installer returned exit code ' + $setup.ExitCode + '. The update may not have completed. See the installation log: ' + $log), 'Display Control Update', 'OK', 'Warning') | Out-Null\n"
        "    if (Test-Path -LiteralPath $app) { Start-Process -FilePath $app }\n"
        "  }\n"
        "} catch {\n"
        "  Add-Type -AssemblyName System.Windows.Forms\n"
        "  [System.Windows.Forms.MessageBox]::Show(('Could not complete the update: ' + $_.Exception.Message + '`n`nLog: ' + $log), 'Display Control Update', 'OK', 'Error') | Out-Null\n"
        "  if (Test-Path -LiteralPath $app) { Start-Process -FilePath $app }\n"
        "}\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["DISPLAYCONTROL_INSTALLER"] = str(installer)
    env["DISPLAYCONTROL_APP"] = str(app_exe)
    env["DISPLAYCONTROL_PID"] = str(process_id)
    env["DISPLAYCONTROL_VERSION"] = str(version)
    env["DISPLAYCONTROL_NOTES"] = str(notes or "No release notes were provided.")
    env["DISPLAYCONTROL_RELEASE_URL"] = str(release_url or "")
    flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    )
    return subprocess.Popen(
        [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-WindowStyle", "Hidden", "-File", str(script),
        ],
        cwd=str(installer.parent),
        env=env,
        creationflags=flags,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
