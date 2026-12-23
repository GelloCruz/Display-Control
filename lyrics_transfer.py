"""Export and import saved lyrics, with their folders, backgrounds, style and media files.

A .dclyrics file is a zip: lyrics.json plus the pictures/videos under media/.
"""
import hashlib
import json
import os
import re
import shutil
import zipfile
from pathlib import Path

EXTENSION = ".dclyrics"
MANIFEST = "lyrics.json"
MEDIA_KEYS = ("image", "bg_media")
MEDIA_TYPES = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".mp4", ".m4v", ".mov", ".wmv",
               ".avi", ".mpg", ".mpeg", ".mkv", ".webm"}
# Settings shared by all songs: text look and transitions.
SHARED_KEYS = ("text_color", "title_color", "font", "font_size", "lyrics_in_effect", "lyrics_out_effect",
               "lyrics_direction", "auto_transition", "lyrics_in_duration", "lyrics_out_duration",
               "lyrics_in_delay", "lyrics_out_delay")
PROFILE_KEYS = ("background_effect_profiles", "entrance_effect_profiles", "exit_effect_profiles")


def export_file(path, songs, folders, style, bg_keys):
    """Write songs to `path`. Returns the media files that could not be found."""
    media, missing = {}, []                      # source path -> name inside the zip

    def pack(settings):
        for key in MEDIA_KEYS:
            source = settings.get(key)
            if not source:
                continue
            if not os.path.isfile(source):
                if source not in missing:
                    missing.append(source)
                settings[key] = ""
                continue
            if source not in media:
                media[source] = f"media/{len(media) + 1}/{Path(source).name}"
            settings[key] = media[source]
        return settings

    default_bg = {k: style[k] for k in bg_keys if k in style}
    packed = []
    for song in songs:
        item = dict(song)
        # Every song carries its full background, even one that was using the default.
        item["bg"] = pack({**default_bg, **(song.get("bg") or {})})
        packed.append(item)
    shared = {k: style[k] for k in SHARED_KEYS + PROFILE_KEYS if k in style}
    data = {"version": 1, "folders": folders, "songs": packed,
            "style": shared, "default_bg": pack(dict(default_bg))}

    temp = Path(str(path) + ".tmp")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_STORED) as z:   # videos are already compressed
            z.writestr(MANIFEST, json.dumps(data, ensure_ascii=False, indent=2))
            for source, name in media.items():
                z.write(source, name)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return missing


def read_file(path, media_dir):
    """Read an export, copying its media into `media_dir`. Returns the data with local paths."""
    with zipfile.ZipFile(path) as z:
        data = json.loads(z.read(MANIFEST).decode("utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("songs"), list):
            raise ValueError("This is not a lyrics export, or it was made by a newer version.")
        copied = {}

        def unpack(settings):
            if not isinstance(settings, dict):
                return {}
            for key in MEDIA_KEYS:
                name = settings.get(key)
                if not name:
                    continue
                if name not in copied:
                    copied[name] = _copy(z, name, Path(media_dir))
                settings[key] = copied[name]
            return _checked(settings)

        songs = []
        for song in data["songs"]:
            if isinstance(song, dict) and isinstance(song.get("title"), str) and isinstance(song.get("lyrics"), str):
                song["bg"] = unpack(song.get("bg"))
                if not isinstance(song.get("folder"), str) or not song["folder"]:
                    song.pop("folder", None)
                songs.append(song)
        folders = [n for n in data.get("folders", []) if isinstance(n, str) and n]
        style = data.get("style") if isinstance(data.get("style"), dict) else {}
        style = _checked({k: v for k, v in style.items() if k in SHARED_KEYS + PROFILE_KEYS})
        return {"songs": songs, "folders": folders, "style": style,
                "default_bg": unpack(data.get("default_bg"))}


def _checked(settings):
    """Drop values that would break drawing (bad colors, wrong types)."""
    clean = {}
    for key, value in settings.items():
        if key in ("background", "text_color", "title_color"):
            ok = isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)
        elif key in PROFILE_KEYS:
            ok = isinstance(value, dict)
        elif key == "auto_transition":
            ok = isinstance(value, bool)
        elif key in ("font_size", "brightness", "contrast", "saturation", "softness", "effect_opacity",
                     "motion_speed") or key.endswith(("_duration", "_delay")):
            ok = isinstance(value, (int, float))
        else:
            ok = isinstance(value, str)
        if ok:
            clean[key] = value
    return clean


def _copy(z, name, media_dir):
    """Copy one media file out of the zip. Only the file name is used, never the zip's folders."""
    filename = Path(str(name).replace("\\", "/")).name
    if Path(filename).suffix.lower() not in MEDIA_TYPES or name not in z.namelist():
        return ""
    media_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1()
    temp = media_dir / "import.tmp"
    with z.open(name) as source, open(temp, "wb") as out:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
            out.write(block)
    # Named by content, so importing again reuses the same file.
    target = media_dir / f"{digest.hexdigest()[:10]}_{filename}"
    if target.exists():
        temp.unlink()
    else:
        shutil.move(temp, target)
    return target.as_posix()


def merge(songs, folders, incoming):
    """Add imported songs. A song with the same folder and title is updated, not duplicated.

    Returns (songs, folders, added, updated); the lists passed in are not changed."""
    songs, folders = list(songs), list(folders)
    names = {n.casefold(): n for n in folders}

    def folder_name(name):
        if name.casefold() not in names:
            names[name.casefold()] = name
            folders.append(name)
        return names[name.casefold()]

    for name in incoming["folders"]:
        folder_name(name)

    def key(song):
        return (str(song.get("folder", "")).casefold(), str(song.get("title", "")).casefold())

    existing = {}
    for i, song in enumerate(songs):
        existing.setdefault(key(song), []).append(i)
    added = updated = 0
    for song in incoming["songs"]:
        song = dict(song)
        if song.get("folder"):
            song["folder"] = folder_name(song["folder"])
        matches = existing.get(key(song))
        if matches:
            songs[matches.pop(0)] = song
            updated += 1
        else:
            songs.append(song)
            added += 1
    return songs, folders, added, updated
