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
    asset = next(
        (item for item in assets if item.get("name") == SETUP_ASSET),
        None,
    )
    checksum_asset = next(
        (item for item in assets if item.get("name") == CHECKSUM_ASSET),
        None,
    )

    if not asset or not asset.get("browser_download_url"):
        raise ValueError(
            f"The GitHub release does not contain {SETUP_ASSET}."
        )

    digest = str(asset.get("digest") or "")
    sha256 = (
        digest.split(":", 1)[1].lower()
        if digest.lower().startswith("sha256:")
        else ""
    )

    checksum_url = (
        checksum_asset.get("browser_download_url")
        if checksum_asset
        else None
    )

    version = str(data.get("tag_name", "")).lstrip("vV")
    if not version:
        raise ValueError("GitHub returned a release without a version tag.")

    return {
        "version": version,
        "url": asset["browser_download_url"],
        "sha256": sha256 or None,
        "checksum_url": checksum_url,
        "html_url": data.get(
            "html_url",
            f"https://github.com/{REPOSITORY}/releases/latest",
        ),
        "notes": data.get("body", "") or "No release notes were provided.",
    }


def _read_checksum(checksum_url, timeout):
    with urllib.request.urlopen(
        _request(checksum_url, timeout),
        timeout=timeout,
    ) as response:
        content = response.read(4096).decode(
            "utf-8",
            errors="replace",
        )

    match = re.search(r"\b([a-fA-F0-9]{64})\b", content)

    if not match:
        raise RuntimeError(
            "The release checksum file is missing a valid SHA-256 hash."
        )

    return match.group(1).lower()


def download_installer(
    url,
    progress=None,
    timeout=30,
    sha256=None,
    checksum_url=None,
):
    """Download the installer, report byte progress, and verify its SHA-256 hash."""
    expected_hash = (sha256 or "").strip().lower()

    if not expected_hash and checksum_url:
        expected_hash = _read_checksum(checksum_url, timeout)

    if not re.fullmatch(r"[a-f0-9]{64}", expected_hash):
        raise RuntimeError(
            "The installer checksum is unavailable or invalid."
        )

    folder = Path(
        tempfile.mkdtemp(prefix="DisplayControlUpdate_")
    )
    destination = folder / SETUP_ASSET
    digest = hashlib.sha256()

    try:
        with urllib.request.urlopen(
            _request(url, timeout=timeout),
            timeout=timeout,
        ) as response:

            total = int(
                response.headers.get("Content-Length", 0) or 0
            )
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

        if (
            not destination.exists()
            or destination.stat().st_size < MIN_INSTALLER_SIZE
        ):
            raise RuntimeError(
                "The downloaded installer appears incomplete."
            )

        actual_hash = digest.hexdigest()

        if actual_hash != expected_hash:
            raise RuntimeError(
                "Installer integrity verification failed. "
                "The downloaded file does not match the SHA-256 "
                "checksum published with the release."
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
    installer,
    app_exe,
    process_id=None,
    version="",
    notes="",
    release_url="",
):
    """Start a hidden helper that waits for the app, installs, logs, and relaunches."""
    installer = Path(installer).resolve()
    app_exe = Path(app_exe).resolve()

    if not installer.is_file():
        raise FileNotFoundError(
            f"Update installer was not found: {installer}"
        )

    if not app_exe.is_file():
        raise FileNotFoundError(
            f"Display Control executable was not found: {app_exe}"
        )

    process_id = int(process_id or os.getpid())

    if process_id <= 0:
        raise ValueError(
            "A valid application process ID is required."
        )

    script = installer.parent / "install_update.ps1"
    log_file = installer.parent / "DisplayControl_Update.log"

    powershell_script = r"""
$ErrorActionPreference = 'Stop'

$installer = $env:DISPLAYCONTROL_INSTALLER
$app = $env:DISPLAYCONTROL_APP
$appPid = [int]$env:DISPLAYCONTROL_PID
$log = Join-Path (Split-Path -Parent $installer) 'DisplayControl_Update.log'

function Write-UpdateLog([string]$message) {
    $line = ('[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $message)
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
}

function Show-UpdateError([string]$message) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show(
            $message,
            'Display Control Update',
            'OK',
            'Error'
        ) | Out-Null
    } catch {
        Write-UpdateLog ('Could not display error dialog: ' + $_.Exception.Message)
    }
}

# Keep this flag at script scope. It remains false if the original app
# does not close before the timeout, preventing a second instance from opening.
$appExited = $false

try {
    Write-UpdateLog 'Update helper started.'
    Write-UpdateLog ('Installer: ' + $installer)
    Write-UpdateLog ('Application: ' + $app)
    Write-UpdateLog ('Waiting for application PID: ' + $appPid)

    if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
        throw ('Installer file does not exist: ' + $installer)
    }

    if (-not (Test-Path -LiteralPath $app -PathType Leaf)) {
        throw ('Application executable does not exist: ' + $app)
    }

    $deadline = (Get-Date).AddSeconds(90)

    while (Get-Process -Id $appPid -ErrorAction SilentlyContinue) {
        if ((Get-Date) -ge $deadline) {
            throw 'Display Control did not close within 90 seconds. The installation was cancelled. Close the application and try again.'
        }

        Start-Sleep -Milliseconds 250
    }

    $appExited = $true

    Write-UpdateLog 'Application process has exited. Starting Inno Setup.'

    $setupArgs = @(
        '/SILENT',
        '/NORESTART',
        '/SP-',
        ('/LOG="' + $log + '"')
    )

    $setup = Start-Process `
        -FilePath $installer `
        -ArgumentList $setupArgs `
        -PassThru `
        -Wait

    Write-UpdateLog ('Installer exited with code: ' + $setup.ExitCode)

    if ($setup.ExitCode -ne 0) {
        throw ('The installer returned exit code ' + $setup.ExitCode + '. See the update log: ' + $log)
    }

    $dataDir = Join-Path $env:APPDATA 'DisplayControl'

    New-Item `
        -ItemType Directory `
        -Force `
        -Path $dataDir | Out-Null

    $pendingPath = Join-Path $dataDir 'pending_update.json'
    $pendingTemp = $pendingPath + '.tmp'

    $pending = [ordered]@{
        version = $env:DISPLAYCONTROL_VERSION
        notes = $env:DISPLAYCONTROL_NOTES
        url = $env:DISPLAYCONTROL_RELEASE_URL
        installed_at = (Get-Date).ToString('o')
    }

    $pending |
        ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath $pendingTemp -Encoding UTF8

    Move-Item `
        -LiteralPath $pendingTemp `
        -Destination $pendingPath `
        -Force

    Write-UpdateLog 'Post-update release notes marker saved.'

    Write-UpdateLog 'Launching updated application.'

    Start-Process -FilePath $app

    Write-UpdateLog 'Updated application launch requested.'
}
catch {
    $message = $_.Exception.Message

    Write-UpdateLog ('UPDATE FAILED: ' + $message)

    Show-UpdateError (
        $message + "`r`n`r`nUpdate log: " + $log
    )

    # Relaunch only if the original app has actually exited.
    if (
        $appExited -and
        (Test-Path -LiteralPath $app -PathType Leaf)
    ) {
        try {
            Start-Process -FilePath $app
            Write-UpdateLog 'Original application relaunch requested after failure.'
        } catch {
            Write-UpdateLog (
                'Could not relaunch application: ' +
                $_.Exception.Message
            )
        }
    }
}
"""

    script.write_text(
        powershell_script.lstrip(),
        encoding="utf-8",
    )

    env = os.environ.copy()

    env["DISPLAYCONTROL_INSTALLER"] = str(installer)
    env["DISPLAYCONTROL_APP"] = str(app_exe)
    env["DISPLAYCONTROL_PID"] = str(process_id)
    env["DISPLAYCONTROL_VERSION"] = str(version)

    env["DISPLAYCONTROL_NOTES"] = str(
        notes or "No release notes were provided."
    )

    env["DISPLAYCONTROL_RELEASE_URL"] = str(
        release_url or ""
    )

    powershell = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32",
        "WindowsPowerShell",
        "v1.0",
        "powershell.exe",
    )

    if not Path(powershell).is_file():
        powershell = "powershell.exe"

    from datetime import datetime

    with log_file.open("a", encoding="utf-8") as log:
        log.write(
            f"\n[{datetime.now().isoformat(timespec='seconds')}] "
            f"Launching update helper for PID {process_id}.\n"
        )

    # Keep CREATE_NEW_PROCESS_GROUP.
    # Do not use DETACHED_PROCESS because it previously prevented
    # the update helper from launching correctly.
    flags = getattr(
        subprocess,
        "CREATE_NEW_PROCESS_GROUP",
        0x00000200,
    )

    # Hide the PowerShell console window.
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE

    return subprocess.Popen(
        [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script),
        ],
        cwd=str(installer.parent),
        env=env,
        creationflags=flags,
        startupinfo=startupinfo,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
