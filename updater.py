"""GitHub Releases updater for Display Control (Windows)."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

REPOSITORY = "GelloCruz/Display-Control"
RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
SETUP_ASSET = "DisplayControl_Setup.exe"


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


def latest_release(timeout=8):
    request = urllib.request.Request(
        RELEASE_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Display-Control-Updater"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data.get("draft") or data.get("prerelease"):
        raise ValueError("The latest GitHub release is a draft or prerelease.")
    asset = next((item for item in data.get("assets", []) if item.get("name") == SETUP_ASSET), None)
    if not asset or not asset.get("browser_download_url"):
        raise ValueError(f"The GitHub release does not contain {SETUP_ASSET}.")
    return {
        "version": str(data.get("tag_name", "")).lstrip("vV"),
        "url": asset["browser_download_url"],
        "html_url": data.get("html_url", f"https://github.com/{REPOSITORY}/releases/latest"),
        "notes": data.get("body", ""),
    }


def download_installer(url, progress=None, timeout=30):
    """Download installer to a unique temporary folder, reporting 0..100 progress."""
    folder = Path(tempfile.mkdtemp(prefix="DisplayControlUpdate_"))
    destination = folder / SETUP_ASSET
    request = urllib.request.Request(url, headers={"User-Agent": "Display-Control-Updater"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        total = int(response.headers.get("Content-Length", 0) or 0)
        received = 0
        with destination.open("wb") as output:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                output.write(chunk)
                received += len(chunk)
                if progress:
                    progress(received, total)
    if not destination.exists() or destination.stat().st_size < 100_000:
        raise RuntimeError("The downloaded installer appears incomplete.")
    return destination


def launch_installer_after_exit(installer, app_exe, process_id=None):
    """Show the Inno Setup progress window, wait for this app to exit, then relaunch it."""
    installer = Path(installer).resolve()
    app_exe = Path(app_exe).resolve()
    script = installer.parent / "install_update.ps1"
    process_id = int(process_id or os.getpid())
    # /SILENT keeps Inno Setup's real installation progress window visible.
    # /VERYSILENT would hide that window and leave users with no install feedback.
    script.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        "$installer = $env:DISPLAYCONTROL_INSTALLER\n"
        "$app = $env:DISPLAYCONTROL_APP\n"
        "$appPid = [int]$env:DISPLAYCONTROL_PID\n"
        "while (Get-Process -Id $appPid -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 250 }\n"
        "$setup = Start-Process -FilePath $installer -ArgumentList '/SILENT /SUPPRESSMSGBOXES /NORESTART /SP-' -PassThru -Wait\n"
        "if ($setup.ExitCode -ne 0) {\n"
        "  Add-Type -AssemblyName System.Windows.Forms\n"
        "  [System.Windows.Forms.MessageBox]::Show('The update installer did not finish successfully (exit code ' + $setup.ExitCode + '). Display Control will reopen so you can try again.', 'Display Control Update', 'OK', 'Warning') | Out-Null\n"
        "}\n"
        "if (Test-Path $app) { Start-Process -FilePath $app }\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["DISPLAYCONTROL_INSTALLER"] = str(installer)
    env["DISPLAYCONTROL_APP"] = str(app_exe)
    env["DISPLAYCONTROL_PID"] = str(process_id)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script)],
        cwd=str(installer.parent), env=env, creationflags=flags, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
