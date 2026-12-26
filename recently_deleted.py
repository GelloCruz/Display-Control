"""Songs that were deleted, kept so they can be brought back (the newest 50)."""
import json
import secrets
import time

import safe_store

LIMIT = 50


def load(file):
    try:
        items = safe_store.read_json(file)
        return [i for i in items if isinstance(i, dict) and isinstance(i.get("song"), dict)]
    except Exception:
        return []


def save(file, items):
    safe_store.write_text(file, json.dumps(items[:LIMIT], ensure_ascii=False, indent=2))


def add(file, song, by):
    entry = {"id": secrets.token_hex(8), "time": time.time(), "by": by, "song": dict(song)}
    save(file, [entry] + load(file))


def remove(file, entry_id):
    save(file, [i for i in load(file) if i.get("id") != entry_id])


def describe(entry):
    """What the lists show: no lyrics, so it stays small."""
    return {"id": entry.get("id", ""), "title": str(entry["song"].get("title") or "Song"),
            "by": str(entry.get("by") or ""),
            "when": time.strftime("%b %d, %H:%M", time.localtime(entry.get("time", 0)))}
