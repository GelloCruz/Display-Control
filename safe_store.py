"""Crash-safe saving for TanghalDeck's JSON files.

A save goes to a temporary file first and then replaces the real one, so a crash or power
cut leaves either the old file or the new one. The previous good copy is kept as .bak.
"""
import json
import os
import tempfile
import time
from pathlib import Path


def _replace(source, target):
    for attempt in range(5):            # antivirus and sync tools can lock a file briefly
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


def _atomic(path, data):
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        _replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def _backup_of(path):
    return path.with_name(path.name + ".bak")


def write_text(path, text, backup=True):
    """Save JSON text. Raises OSError on failure, like Path.write_text."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup:
        try:
            old = path.read_bytes()
            json.loads(old.decode("utf-8"))        # never back up a damaged file
            _atomic(_backup_of(path), old)
        except (OSError, ValueError):
            pass
    _atomic(path, text.encode("utf-8"))


def read_json(path):
    """Load a JSON file. A damaged file is set aside and the .bak copy is restored."""
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        try:
            _replace(path, path.with_name(f"{path.name}.damaged-{int(time.time())}"))
        except OSError:
            pass
        backup = _backup_of(path)
        data = json.loads(backup.read_text(encoding="utf-8"))   # raises if there is none
        try:
            _atomic(path, backup.read_bytes())
        except OSError:
            pass
        return data
