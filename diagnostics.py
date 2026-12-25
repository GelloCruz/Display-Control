"""Local diagnostics and crash reporting for TanghalDeck.

All reports stay on this computer. No network upload or telemetry is performed.
"""
from __future__ import annotations

import datetime as _dt
import importlib.util
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import platform
import re
import sys
import threading
import traceback
from typing import Optional

_LOGGER = logging.getLogger("tanghaldeck")
_LOGGER.setLevel(logging.INFO)
_LOGGER.propagate = False
_ORIGINAL_SYS_EXCEPTHOOK = sys.excepthook
_ORIGINAL_THREAD_EXCEPTHOOK = getattr(threading, "excepthook", None)
_DATA_DIR: Optional[Path] = None
_APP_VERSION = "unknown"
_HANDLER_INSTALLED = False
_HANDLER_PATH = None
_SECRET_PATTERNS = (
    (re.compile(r"(?i)(access[_ -]?key|api[_ -]?key|token|password|passwd|secret)(\s*[=:]\s*)([^\s,;]+)"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)(authorization:\s*(?:bearer|basic)\s+)[^\s]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(rtmps?://[^:/\s]+:)[^@/\s]+(@)"), r"\1[REDACTED]\2"),
)


def redact(text: object) -> str:
    """Remove common credentials before diagnostic text is written or exported."""
    value = str(text)
    for pattern, replacement in _SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def _timestamp() -> str:
    return _dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")


def _write_crash(kind: str, detail: str) -> Optional[Path]:
    if _DATA_DIR is None:
        return None
    try:
        folder = _DATA_DIR / "diagnostics" / "crashes"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{_timestamp()}-{threading.get_ident()}-{kind}.txt"
        header = (
            f"TanghalDeck crash report\nTime: {_dt.datetime.now().astimezone().isoformat()}\n"
            f"Application version: {_APP_VERSION}\nPython: {sys.version.split()[0]}\n"
            f"Platform: {platform.platform()}\nThread: {threading.current_thread().name}\n\n"
        )
        path.write_text(redact(header + detail), encoding="utf-8", errors="replace")
        return path
    except Exception:
        _LOGGER.exception("Could not write crash report")
        return None


def _sys_exception_hook(exc_type, exc_value, exc_tb):
    detail = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    _LOGGER.critical("Uncaught main-thread exception\n%s", redact(detail))
    _write_crash("main", detail)
    if sys.__excepthook__:
        sys.__excepthook__(exc_type, exc_value, exc_tb)


def _thread_exception_hook(args):
    detail = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
    thread_name = getattr(args.thread, "name", "unknown")
    _LOGGER.error("Uncaught exception in worker thread %s\n%s", thread_name, redact(detail))
    _write_crash("thread", f"Worker thread: {thread_name}\n\n{detail}")


def install(data_dir, app_version="unknown") -> Path:
    """Install rotating local logs and process/thread exception hooks; safe to call twice."""
    global _DATA_DIR, _APP_VERSION, _HANDLER_INSTALLED, _HANDLER_PATH
    _DATA_DIR = Path(data_dir)
    _APP_VERSION = str(app_version)
    log_dir = _DATA_DIR / "diagnostics"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "tanghaldeck.log"
    if not _HANDLER_INSTALLED or _HANDLER_PATH != str(log_path):
        for existing in list(_LOGGER.handlers):
            _LOGGER.removeHandler(existing)
            try:
                existing.close()
            except Exception:
                pass
        handler = RotatingFileHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(message)s"))
        _LOGGER.addHandler(handler)
        sys.excepthook = _sys_exception_hook
        if hasattr(threading, "excepthook"):
            threading.excepthook = _thread_exception_hook
        _HANDLER_INSTALLED = True
        _HANDLER_PATH = str(log_path)
    _LOGGER.info("Application started; version=%s; python=%s; platform=%s", _APP_VERSION,
                 sys.version.split()[0], platform.platform())
    return log_path


def shutdown() -> None:
    """Flush and close the diagnostics log handler.

    Call this during application shutdown. It is also safe to call repeatedly.
    Closing the handler is important on Windows, where an open log file cannot
    be removed or its containing temporary directory deleted.
    """
    global _DATA_DIR, _HANDLER_INSTALLED, _HANDLER_PATH

    for handler in list(_LOGGER.handlers):
        _LOGGER.removeHandler(handler)
        try:
            handler.flush()
        except Exception:
            pass
        try:
            handler.close()
        except Exception:
            pass

    if sys.excepthook is _sys_exception_hook:
        sys.excepthook = _ORIGINAL_SYS_EXCEPTHOOK

    if (hasattr(threading, "excepthook")
            and threading.excepthook is _thread_exception_hook):
        threading.excepthook = _ORIGINAL_THREAD_EXCEPTHOOK

    _HANDLER_INSTALLED = False
    _HANDLER_PATH = None
    _DATA_DIR = None


def log_exception(context: str, exc: BaseException) -> None:
    """Record a handled exception without terminating the application."""
    detail = traceback.format_exc()
    _LOGGER.error("%s: %s\n%s", redact(context), redact(exc), redact(detail))


def install_tk_exception_handler(root) -> None:
    """Route uncaught Tk callback errors to the same local crash-report system."""
    def report_callback_exception(exc_type, exc_value, exc_tb):
        detail = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        _LOGGER.error("Tk callback exception\n%s", redact(detail))
        _write_crash("tk-callback", detail)
        try:
            root.bell()
        except Exception:
            pass
    root.report_callback_exception = report_callback_exception


def _dependency_status() -> list[str]:
    modules = ("PIL", "mss", "numpy", "soundcard", "sounddevice", "PySide6", "ffpyplayer", "imageio_ffmpeg", "cyndilib", "win32api")
    lines = []
    for name in modules:
        try:
            present = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            present = False
        lines.append(f"{name}: {'available' if present else 'not detected'}")
    return lines


def create_diagnostics_report(destination=None) -> Path:
    """Create a shareable, credential-redacted text report; never includes settings files."""
    if _DATA_DIR is None:
        raise RuntimeError("Diagnostics have not been initialized")
    stamp = _dt.datetime.now().astimezone().isoformat()
    active = sorted((t.name for t in threading.enumerate()))
    lines = [
        "TanghalDeck diagnostics report",
        f"Generated: {stamp}",
        f"Application version: {_APP_VERSION}",
        f"Python: {sys.version.split()[0]}",
        f"Platform: {platform.platform()}",
        f"Process ID: {os.getpid()}",
        "",
        "Dependencies:", *_dependency_status(),
        "", "Active threads:", *(f"- {name}" for name in active),
    ]
    log_path = _DATA_DIR / "diagnostics" / "tanghaldeck.log"
    if log_path.exists():
        try:
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-250:]
            lines.extend(["", "Recent application log (last 250 lines):", *tail])
        except OSError as exc:
            lines.extend(["", f"Log unavailable: {exc}"])
    crash_dir = _DATA_DIR / "diagnostics" / "crashes"
    if crash_dir.exists():
        reports = sorted(crash_dir.glob("*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)[:3]
        for report in reversed(reports):
            try:
                lines.extend(["", f"Recent crash report: {report.name}", *report.read_text(encoding="utf-8", errors="replace").splitlines()[-160:]])
            except OSError:
                continue
    output = Path(destination) if destination else _DATA_DIR / f"TanghalDeck_Diagnostics_{_timestamp()}.txt"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(redact("\n".join(lines)), encoding="utf-8", errors="replace")
    return output


def logger() -> logging.Logger:
    return _LOGGER
