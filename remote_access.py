"""Remote access: edit saved lyrics from another computer's browser, over Tailscale.

The web server runs on its own threads. Anything that touches the songs is handed to the Tk
thread through a queue, because Tkinter must only be used from there.
"""
import base64
import io
import ipaddress
import json
import safe_store
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import remote_security
from remote_page import PAGE

PORT = 8765
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def tailscale_ip():
    """This PC's Tailscale address, or None while Tailscale is not connected."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("100.100.100.100", 53))       # sends nothing, only picks the route
            ip = s.getsockname()[0]
        return ip if ipaddress.ip_address(ip) in TAILSCALE else None
    except OSError:
        return None


def allowed_client(ip):
    return remote_security.client_is_allowed(ip)


class Conflict(Exception):
    pass


MAX_UPLOAD = 500_000_000
FILE_TYPES = {"image": (".jpg", ".jpeg", ".png", ".bmp", ".gif"),
              "bg_media": (".mp4", ".m4v", ".mov", ".wmv", ".avi", ".mpg", ".mpeg", ".mkv", ".webm",
                           ".gif", ".webp")}
ADJUST = {"brightness": (100, 0, 200), "contrast": (100, 0, 200), "saturation": (100, 0, 200),
          "softness": (0, 0, 100), "effect_opacity": (100, 0, 100), "motion_speed": (100, 25, 200)}
TIMING = {"lyrics_in_duration": (650, 80, 10000), "lyrics_out_duration": (350, 80, 10000),
          "lyrics_in_delay": (0, 0, 10000), "lyrics_out_delay": (0, 0, 10000), "font_size": (42, 18, 120)}


def find_song(app, old):
    for song in app.lyrics_songs:
        if all(str(song.get(k) or "").strip() == str(old.get(k) or "").strip()
               for k in ("title", "lyrics", "folder")):
            return song
    raise Conflict("This song was changed on the main PC. The list has been reloaded.")


def style_info(app, media_dir, data):
    """What the Background & Effects form starts with. Runs on the Tk thread."""
    song = find_song(app, data["old"]) if data.get("old") else None
    options = app.lyrics_options()
    options.pop("style_file")
    style = app.style_for(song)
    values = {k: style.get(k, d) for k, (d, _, _) in {**ADJUST, **TIMING}.items()}
    for key, default in (("mode", "Praise"), ("effect", ""), ("background", "#10091f"), ("text_color", "#ffffff"),
                         ("title_color", "#ffd966"), ("font", "Segoe UI"), ("lyrics_in_effect", "Fade In"),
                         ("lyrics_out_effect", "Fade Out"), ("lyrics_direction", "Left"),
                         ("auto_transition", False)):
        values[key] = style.get(key, default)
    files = sorted(p.name for p in media_dir.glob("*") if p.is_file()) if media_dir.is_dir() else []
    for key, types in FILE_TYPES.items():
        path = style.get(key) or ""
        values[key] = "keep" if path else ""                 # "keep": leave the file that is set now
        options[key] = {"current": os.path.basename(path),
                        "uploaded": [n for n in files if n.lower().endswith(types)]}
    return {"values": values, "options": options, "has_bg": bool(song and song.get("bg"))}


def apply_style(app, media_dir, data):
    """The same three choices as on the PC: this song, the default, or back to the default."""
    if app._default_bg is not None:
        raise ValueError("Close the Background & Effects window on the main PC first.")
    song = find_song(app, data["old"]) if data.get("old") else None
    target = data.get("target")
    if target not in ("song", "default", "clear", "all") or (target in ("song", "clear") and song is None):
        raise ValueError("Unknown request.")
    options = app.lyrics_options()
    old_style, old_bg = json.loads(json.dumps(app.lyrics_style)), song.get("bg") if song else None
    style = json.loads(json.dumps(old_style))
    now = app.style_for(song)
    if target != "clear":
        given = data.get("values") or {}
        new = {}
        for key, (default, low, high) in {**ADJUST, **TIMING}.items():
            new[key] = max(low, min(high, int(given.get(key, default))))
        for key in ("background", "text_color", "title_color"):
            new[key] = str(given.get(key, "")).strip()
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", new[key]):
                raise ValueError("Colors must use the #RRGGBB format.")
        new["mode"] = "Worship" if given.get("mode") == "Worship" else "Praise"
        for key, allowed in (("effect", options["effects"][new["mode"]]),
                             ("lyrics_in_effect", options["in_effects"]),
                             ("lyrics_out_effect", options["out_effects"]),
                             ("lyrics_direction", ["None", "Left", "Right", "Top", "Bottom"])):
            if given.get(key) not in allowed:
                raise ValueError("Choose a value from the list for " + key.replace("_", " ") + ".")
            new[key] = given[key]
        new["font"] = str(given.get("font") or "Segoe UI")[:100]
        new["auto_transition"] = bool(given.get("auto_transition"))
        for key in FILE_TYPES:       # only the current file or an uploaded one, never any other path
            name = given.get(key, "")
            if name == "keep":
                new[key] = now.get(key, "")
            elif name:
                path = media_dir / os.path.basename(str(name))
                if not path.is_file() or path.suffix.lower() not in FILE_TYPES[key]:
                    raise ValueError("That file is no longer on the main PC.")
                new[key] = str(path)
            else:
                new[key] = ""
        style.update(new)
        style.setdefault("background_effect_profiles", {})[new["effect"]] = {k: new[k] for k in ADJUST}
        for way, group in (("in", "entrance_effect_profiles"), ("out", "exit_effect_profiles")):
            profile = {k: new[k] for k in (f"lyrics_{way}_duration", f"lyrics_{way}_delay")}
            if way == "in":
                profile["direction"] = new["lyrics_direction"]
            style.setdefault(group, {})[new[f"lyrics_{way}_effect"]] = profile

    if target in ("song", "clear"):  # the shared default background stays as it was
        chosen = {k: style[k] for k in options["bg_keys"] if k in style}
        for key in options["bg_keys"]:
            if key in old_style:
                style[key] = old_style[key]
            else:
                style.pop(key, None)
    own = [(s, s["bg"]) for s in app.lyrics_songs if "bg" in s] if target == "all" else []
    for other, _ in own:             # every song follows the new default
        del other["bg"]
    if song is not None and target != "all":
        if target == "default":
            song.pop("bg", None)     # or its own background would keep hiding the new default
        elif target == "song":
            song["bg"] = chosen
        else:
            song.pop("bg", None)
    app.lyrics_style.clear()
    app.lyrics_style.update(style)
    try:
        if (song is not None or own) and not app.save_lyrics():
            raise OSError("songs not saved")
        path = options["style_file"]
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(style, indent=2), encoding="utf-8")
        temp.replace(path)
    except OSError:
        app.lyrics_style.clear()
        app.lyrics_style.update(old_style)
        for other, bg in own:
            other["bg"] = bg
        if song is not None:
            song.pop("bg", None)
            if old_bg is not None:
                song["bg"] = old_bg
        raise ValueError("The main PC could not save the settings.")
    app.refresh_lyrics_display()
    if app.lyrics_manager is not None and app.lyrics_manager.winfo_exists():
        app.draw_lyrics_manager_preview()


_frames, _frame_lock = {}, threading.Lock()


def cached_picture(app, mon):
    """One capture per screen per 0.7 s, shared by every connected device."""
    with _frame_lock:
        at, data = _frames.get(mon.idx, (0, b""))
        if time.monotonic() - at >= 0.7:
            data = screen_picture(app, mon)
            _frames[mon.idx] = (time.monotonic(), data)
        return data


def screen_picture(app, mon):
    """JPEG of a screen that is showing lyrics. Runs on a web server thread."""
    from PIL import Image
    if mon.virtual:
        frame = app.test_frame(mon)
    else:
        import mss
        with (getattr(mss, "MSS", None) or mss.mss)() as sct:
            shot = sct.grab({"left": mon.left, "top": mon.top, "width": mon.w, "height": mon.h})
            frame = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    frame.thumbnail((1920, 1920), Image.BILINEAR, reducing_gap=2.0)
    out = io.BytesIO()
    frame.save(out, "JPEG", quality=82)
    return out.getvalue()


def apply_change(app, data, by=""):
    """Apply one change from the browser to the app's songs. Runs on the Tk thread."""
    op = data.get("op")
    songs, folders = app.lyrics_songs, app.lyrics_folders
    text = lambda d, k: str(d.get(k) or "").strip()

    def find(old):
        for song in songs:
            if all(str(song.get(k) or "").strip() == text(old, k) for k in ("title", "lyrics", "folder")):
                return song
        raise Conflict("This song was changed on the main PC. The list has been reloaded.")

    def folder_name(name):
        if not name or len(name) > 100:
            raise ValueError("Enter a folder name (up to 100 characters).")
        if any(f.casefold() == name.casefold() for f in folders):
            raise ValueError("A folder with that name already exists.")
        return name

    backup = [(s, dict(s)) for s in songs], list(folders)
    selected = app.selected_song()
    expanded = getattr(app, "lyrics_expanded_index", None)
    expanded = songs[expanded] if expanded is not None and expanded < len(songs) else None

    if op == "restore_song":
        if not app.restore_song(str(data.get("id") or "")):
            raise Conflict("That song could not be restored. The list has been reloaded.")
    elif op == "save_song":
        title, lyrics, folder = text(data, "title"), text(data, "lyrics").replace("\r\n", "\n"), text(data, "folder")
        if not title or not lyrics:
            raise ValueError("Enter a song title and lyrics.")
        if folder and folder not in folders:
            raise Conflict("That folder no longer exists. The list has been reloaded.")
        if data.get("old"):
            song = find(data["old"])
        else:
            song = {}
            songs.append(song)
        song.update(title=title, lyrics=lyrics)      # in place, so the song keeps its background
        if folder:
            song["folder"] = folder
        else:
            song.pop("folder", None)
    elif op == "delete_song":
        gone = find(data.get("old") or {})
        trash = getattr(app, "trash_song", None)
        if trash is not None and not trash(gone, by or "Remote"):   # no copy kept, so keep the song
            raise ValueError("The main PC could not save the change.")
        songs.remove(gone)
    elif op == "new_folder":
        folders.append(folder_name(text(data, "name")))
    elif op in ("rename_folder", "delete_folder"):
        old = text(data, "folder")
        if old not in folders:
            raise Conflict("That folder no longer exists. The list has been reloaded.")
        if op == "rename_folder":
            new = folder_name(text(data, "name"))
            folders[folders.index(old)] = new
        else:
            new = ""
            folders.remove(old)
        for song in songs:
            if song.get("folder") == old:
                song["folder"] = new
                if not new:
                    del song["folder"]
    else:
        raise ValueError("Unknown request.")

    if not (app.save_lyrics() and app.save_folders()):
        saved, names = backup
        for song, values in saved:
            song.clear()
            song.update(values)
        app.lyrics_songs[:] = [song for song, _ in saved]
        folders[:] = names
        raise ValueError("The main PC could not save the change.")

    # what is on screen follows the change at once, no need to press Present again
    if op in ("save_song", "delete_song"):
        for idx, window in list(app.windows.items()):
            shown = window.arg.get("song") if window.mode == "lyrics" else None
            if shown is None:
                continue
            if not any(s is shown for s in app.lyrics_songs):
                app.close_display(idx)              # the song on screen was deleted
            elif op == "save_song" and shown is song:
                pages = slides(song["lyrics"])
                page = max(0, min(len(pages) - 1, window.lyrics_page))
                window.arg.update(title=song["title"], pages=pages)
                app.lyrics_page = window.lyrics_page = window._lyrics_anim_page = page
                window._lyrics_anim_text, window._lyrics_transition = pages[page], None
                window.draw_lyrics()

    # keep the main PC's selection on the same song, and do not move the page being presented
    index = lambda wanted: next((i for i, s in enumerate(app.lyrics_songs) if s is wanted), None)
    app.lyrics_selected_index = index(selected)
    app.lyrics_expanded_index = index(expanded)
    manager = app.lyrics_manager
    if manager is not None and manager.winfo_exists():
        page = app.lyrics_page
        app.refresh_lyrics_list()
        app.lyrics_page = page
        app.draw_lyrics_manager_preview()


def slides(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()] or [text]


def control_screen(app, data):
    """Present, step through or close lyrics on a screen of the main PC. Runs on the Tk thread."""
    mon = next((m for m in app.mons if m.idx == data.get("display")), None)
    if mon is None:
        raise Conflict("That screen is no longer connected.")
    window = app.windows.get(mon.idx)
    showing = window is not None and window.mode == "lyrics"
    if data["op"] == "close":
        if showing:                                   # never closes a timer, video and so on
            app.close_display(mon.idx)
        return
    if data["op"] == "step":
        if showing:
            app.lyrics_page = window.lyrics_page
            app.lyrics_step(1 if data.get("delta", 0) > 0 else -1)
        return
    old = data.get("old") or {}
    song = next((s for s in app.lyrics_songs
                 if all(str(s.get(k) or "").strip() == str(old.get(k) or "").strip()
                        for k in ("title", "lyrics", "folder"))), None)
    if song is None:
        raise Conflict("This song was changed on the main PC. The list has been reloaded.")
    here = app.controller_monitor()
    if here and here.idx == mon.idx:                  # checked here so no message box opens on the PC
        raise ValueError("The control window is on that screen. Choose another screen.")
    pages = slides(song.get("lyrics", ""))
    page = max(0, min(len(pages) - 1, int(data.get("page") or 0)))
    app.lyrics_target = mon
    if not (showing and window.arg.get("song") is song and window.arg.get("pages") == pages):
        app.show(mon, "lyrics", {"title": song.get("title", "Song"), "pages": pages, "song": song,
                                 "style": app.style_for(song)})
        window = app.windows.get(mon.idx)
    app.lyrics_page = window.lyrics_page = page
    window.draw_lyrics()


def state(app):
    """Screens, timer, media and PowerPoint, for another PC running Display Control."""
    here = app.controller_monitor()
    ppt = app.ppt_mon if app.ppt_ctl is not None else None
    screens = []
    for m in app.mons:
        window = app.windows.get(m.idx)
        showing = window.title if window else "PowerPoint" if ppt and ppt.idx == m.idx else ""
        screens.append({"idx": m.idx, "name": app.display_name(m), "here": bool(here and here.idx == m.idx),
                        "showing": showing, "preview": bool(window and window.mode != "mirror")})
    media = app.active_media()
    bible = {}                # what each screen is showing, whether presented here or from the browser
    for idx, window in app.windows.items():
        if window.mode == "scripture":
            slides, index = window.arg["slides"], window.arg["index"]
            text, reference = slides[index]
            bible[str(idx)] = {"text": text, "reference": reference, "index": index, "total": len(slides)}
    return {"screens": screens, "bible": bible,
            "ppt_layout": app.settings.get("ppt_remote_layout"),
            "timer": {"text": app.timer_text(), "running": app.running, "done": app.done},
            "media": os.path.basename(media.arg[0]) if media and media.player else "",
            "ppt": {"slide": app.ppt_last_idx, "count": app.ppt_count,
                    "name": os.path.basename(getattr(app, "ppt_path", "") or "")} if ppt else None}


_bibles = {}        # path -> (modified time, books): reading them again would stall the video


TIMER_BG_TYPES = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".apng", ".mp4", ".m4v", ".mov",
                  ".wmv", ".avi", ".mpg", ".mpeg", ".mkv", ".webm")


def timer_info(app, media_dir):
    """Everything the Timer section of the control window shows. Runs on the Tk thread."""
    import timer_styles
    left = app.end_at - time.time() if app.running else app.remaining
    text = app.timer_text()
    if app.done and app.settings.get("timer_overtime") == "Count up with + sign":
        over = max(0, int(-left))
        text = "+" + (f"{over // 3600}:{over % 3600 // 60:02}:{over % 60:02}" if over >= 3600
                      else f"{over // 60:02}:{over % 60:02}")
    files = sorted(p.name for p in media_dir.glob("*")
                   if p.suffix.lower() in TIMER_BG_TYPES) if media_dir.is_dir() else []
    button = "Pause" if app.running else "Resume" if 0 < app.total and app.remaining < app.total else "Start"
    return {"text": text, "running": app.running, "done": app.done, "total": app.total, "button": button,
            "style": app.settings.get("timer_style"), "color": app.settings.get("timer_color"),
            "overtime": app.settings.get("timer_overtime"), "sound": bool(app.sound.get()),
            "background": os.path.basename(app.settings.get("timer_bg_media") or ""), "files": files,
            "styles": list(timer_styles.STYLES), "colors": list(timer_styles.COLORS),
            "effects": list(timer_styles.EFFECTS)}


def timer_look(app, media_dir, data):
    """Style, color, time-up effect, background and alarm sound. Runs on the Tk thread."""
    import timer_styles
    key, value = data.get("key"), data.get("value")
    choices = {"timer_style": timer_styles.STYLES, "timer_color": tuple(timer_styles.COLORS),
               "timer_overtime": timer_styles.EFFECTS}
    if key == "sound":
        app.sound.set(bool(value))
        app.sound_toggled()
        return
    if key == "timer_bg_media":
        if value:
            path = media_dir / os.path.basename(str(value))
            if not path.is_file() or path.suffix.lower() not in TIMER_BG_TYPES:
                raise ValueError("That file is no longer on the main PC.")
            value = str(path)
        else:
            value = ""
    elif key not in choices or value not in choices[key]:
        raise ValueError("Unknown request.")
    app.settings.set(key, value)
    app.settings.save()
    if key == "timer_bg_media":
        app._timer_bg_path_last = None
        app.refresh_timer_background_label()
    for name, box in getattr(app, "timer_pickers", []):      # the lists on the main PC follow
        if name == key:
            box.set(value)
    app.draw_timer(app.digits)


def timer_picture(app):
    """The timer exactly as the app draws it: an output showing it, else the control window preview."""
    def find():
        mon = next((w.mon for w in app.windows.values() if w.mode == "timer"), None)
        if mon is not None:
            return mon, None
        face = app.digits
        ui = sys.modules[type(app).__module__]
        return None, ui.grab_hidden_window(face.winfo_id(), face.winfo_width(), face.winfo_height())
    return find


def bible_catalog(app):
    """Load the same bundled and user-imported Bible versions used by Scripture Library."""
    import scripture
    ui = __import__(type(app).__module__, fromlist=["DATA_DIR"])
    result = {}
    user_dir = ui.DATA_DIR / "my_bibles"
    for folder in (Path(__file__).parent / "bibles", user_dir):
        if folder.exists():
            for path in sorted(folder.glob("*.json")):
                try:
                    stamp = path.stat().st_mtime
                    if _bibles.get(path, (None,))[0] != stamp:
                        _bibles[path] = (stamp, scripture.read_bible(path))
                    result[path.stem] = _bibles[path][1]
                except Exception:
                    continue
    return result


def bible_search(app, query, version="All versions"):
    """Return bounded Bible search results without exposing local file paths."""
    import scripture
    bibles = bible_catalog(app)
    if version and version != "All versions":
        bibles = {version: bibles[version]} if version in bibles else {}
    rows = scripture.search(bibles, str(query or "")[:160], limit=100)
    return {"versions": ["All versions", *sorted(bible_catalog(app))],
            "results": [{"version": n, "book": scripture.BOOKS[b], "chapter": c + 1,
                         "verse": v + 1, "reference": f"{scripture.BOOKS[b]} {c + 1}:{v + 1}",
                         "text": t} for n, b, c, v, t in rows[:100]]}


def present_bible(app, data):
    """Present a selected Bible passage on the chosen output, never exposing live controls."""
    import scripture
    mon = next((m for m in app.mons if m.idx == data.get("display")), None)
    if mon is None:
        raise Conflict("That screen is no longer connected.")
    here = app.controller_monitor()
    if here and here.idx == mon.idx:
        raise ValueError("Choose an output screen, not the control screen.")
    version = str(data.get("version") or "")[:80]
    reference = str(data.get("reference") or "Bible passage")[:160]
    text = str(data.get("text") or "").strip()[:12000]
    if not text:
        raise ValueError("Select a Bible verse first.")
    bibles = bible_catalog(app)
    slides, index = [(text, f"{reference} ({version})" if version else reference)], 0
    # Match the desktop Scripture Library: selecting one verse presents its full chapter,
    # with the selected verse active, so Previous/Next works naturally from mobile.
    import scripture
    match = re.fullmatch(r"(.+?)\s+(\d+):(\d+)", reference)
    if version in bibles and match:
        book = scripture.find_book(match.group(1))
        chapter, verse = int(match.group(2)) - 1, int(match.group(3)) - 1
        books = bibles[version]
        if book is not None and book < len(books) and 0 <= chapter < len(books[book]):
            verses = [(v, t) for v, t in enumerate(books[book][chapter]) if t]
            slides = [(t, f"{scripture.BOOKS[book]} {chapter + 1}:{v + 1} ({version})") for v, t in verses]
            index = next((i for i, (v, _) in enumerate(verses) if v == verse), 0)
    ui = __import__(type(app).__module__, fromlist=["DATA_DIR"])
    style = dict(scripture.DEFAULT_STYLE)
    try:
        style.update(json.loads((ui.DATA_DIR / "scripture_style.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        pass
    arg = {"slides": slides, "index": index, "style": style}
    current = app.windows.get(mon.idx)
    if current is not None and current.mode == "scripture" and current.exists():
        current.arg = arg
        current.redraw_scripture()
    else:
        app.show(mon, "scripture", arg)


def control_app(app, data):
    """Screens, timer, media and PowerPoint buttons pressed on another PC. Runs on the Tk thread."""
    op, action = data.get("op"), data.get("action")
    if op == "screen":
        mon = next((m for m in app.mons if m.idx == data.get("display")), None)
        if mon is None:
            raise Conflict("That screen is no longer connected.")
        if action == "close":
            if app.ppt_ctl is not None and app.ppt_mon is not None and app.ppt_mon.idx == mon.idx:
                app.stop_ppt()
            app.close_display(mon.idx)
            return
        if action not in ("timer", "black", "message"):
            raise ValueError("Unknown request.")
        here = app.controller_monitor()
        if here and here.idx == mon.idx:              # checked here so no message box opens on the PC
            raise ValueError("The control window is on that screen. Choose another screen.")
        text = str(data.get("text") or "").strip()[:500]
        if action == "message" and not text:
            raise ValueError("Type a message first.")
        app.show(mon, action, text if action == "message" else None)
    elif op == "timer" and action == "toggle":
        app.toggle()
    elif op == "timer" and action == "reset":
        app.reset()
    elif op == "timer" and action == "set":
        app.set_time(max(1, min(359999, int(data.get("seconds") or 0))))
    elif op == "media" and action in ("toggle", "restart", "stop"):
        getattr(app, "media_" + action)()
    elif op == "ppt" and action in ("next", "previous", "end"):
        getattr(app, "ppt_" + action)()
    elif op == "ppt" and action == "goto":
        if app.ppt_ctl is None:
            raise ValueError("No PowerPoint presentation is running.")
        app.ppt_goto(max(1, min(max(1, app.ppt_count), int(data.get("slide") or 1))))
    elif op == "bible" and action == "next":
        window = app.windows.get(data.get("display"))
        if window is None or window.mode != "scripture": raise ValueError("No Bible passage is showing on that screen.")
        window.step_scripture(1)
    elif op == "bible" and action == "previous":
        window = app.windows.get(data.get("display"))
        if window is None or window.mode != "scripture": raise ValueError("No Bible passage is showing on that screen.")
        window.step_scripture(-1)
    elif op == "bible" and action == "close":
        mon = next((m for m in app.mons if m.idx == data.get("display")), None)
        if mon is None: raise Conflict("That screen is no longer connected.")
        window = app.windows.get(mon.idx)
        if window is not None and window.mode == "scripture": app.close_display(mon.idx)
    else:
        raise ValueError("Unknown request.")


EDIT_OPS = ("restore_song", "save_song", "delete_song", "new_folder", "rename_folder", "delete_folder", "style", "style_info")


class Forbidden(Exception):
    pass


def needed(data):
    """The permissions, any one of which allows this request."""
    op, action = data.get("op"), data.get("action")
    if op in EDIT_OPS:
        return ("edit",)
    if op in ("present", "step", "close"):
        return ("lyrics",)
    if op in ("bible", "bible_search"):
        return ("bible",)
    if op in ("timer", "ppt"):
        return (op,)
    if op == "media":
        return ("screens",)
    if op == "screen" and action in ("black", "message"):
        return ("screens",)
    if op == "screen" and action == "timer":
        return ("timer",)
    if op == "screen" and action == "close":
        return ("screens", "timer")        # "timer" alone only closes a timer, checked in check_close
    raise ValueError("Unknown request.")


def check_close(app, perms, data):
    """Runs on the Tk thread: without "screens", only a timer may be closed."""
    if data.get("op") == "screen" and data.get("action") == "close" and "screens" not in perms:
        window = app.windows.get(data.get("display"))
        if window is None or window.mode != "timer":
            raise Forbidden("You can only close the timer.")


def describe(app, data):
    """A short note for the activity log: what was acted on. Runs on the Tk thread."""
    old = data.get("old") if isinstance(data.get("old"), dict) else {}
    parts = [data.get("title") or old.get("title"), data.get("name") or data.get("folder"),
             data.get("reference"), data.get("key"), data.get("text") if data.get("op") == "screen" else None]
    if data.get("op") == "ppt" and data.get("action") == "goto":
        parts.append(f"slide {data.get('slide')}")
    if data.get("op") == "timer" and data.get("action") == "set":
        parts.append(f"{data.get('seconds')} seconds")
    mon = next((m for m in app.mons if m.idx == data.get("display")), None)
    if mon is not None:
        parts.append("on " + app.display_name(mon))
    return " ".join(str(p) for p in parts if p)[:100]


def last_action(data, note):
    op, action = data.get("op"), data.get("action")
    if op == "step":
        return "Next slide" if data.get("delta", 0) > 0 else "Previous slide"
    names = {"present": "Presented", "close": "Closed lyrics", "save_song": "Saved song",
             "delete_song": "Deleted song", "restore_song": "Restored a song", "style": "Changed background"}
    words = names.get(op) or " ".join(filter(None, (str(op or ""), str(action or "")))).replace("_", " ").capitalize()
    return f"{words} {note}".strip()[:80]


def device_name(agent):
    """"Safari on iPhone" and the like, from the browser's User-Agent."""
    agent = str(agent or "")
    system = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                  ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux"))
                   if k in agent), "")
    browser = next((n for k, n in (("TanghalDeck", "TanghalDeck app"), ("Edg", "Edge"), ("Firefox", "Firefox"),
                                   ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari"))
                    if k in agent), "Unknown browser")
    return f"{browser} on {system}" if system else browser


def library(app):
    keys = ("title", "lyrics", "folder")
    here = app.controller_monitor()
    live = {}
    for idx, window in app.windows.items():
        if window.mode == "lyrics":
            pages = window.arg.get("pages") or [""]
            page = max(0, min(len(pages) - 1, window.lyrics_page))
            live[str(idx)] = {"title": window.arg.get("title", "Song"), "page": page,
                              "total": len(pages), "text": pages[page],
                              "settle": sum(int((window.arg.get("style") or {}).get(k, d)) for k, (d, _, _)
                                            in TIMING.items() if k != "font_size")}
    deleted = getattr(app, "deleted_songs", None)
    return {"folders": list(app.lyrics_folders), "live": live, "deleted": deleted() if deleted else [],
            "displays": [{"idx": m.idx, "name": app.display_name(m), "here": bool(here and here.idx == m.idx)}
                         for m in app.mons],
            "songs": [{k: str(s.get(k) or "") for k in keys} for s in app.lyrics_songs]}


class RemoteAccess:
    def __init__(self, app, data_dir):
        self.app = app
        self.file = data_dir / "remote.json"
        self.media_dir = data_dir / "remote_media"
        self.server = None
        self.error = ""
        self.jobs = queue.Queue()
        try:
            self.config = safe_store.read_json(self.file)
            assert isinstance(self.config, dict)
        except Exception:
            self.config = {}
        had_key = self.config.pop("key", None) is not None     # the old shared key stops working
        self.security = remote_security.RemoteSecurity(data_dir / "remote_audit.log",
                                                       self.config, self.save_config)
        if had_key:
            self.save_config()
            self.security.audit("shared_key_removed", "local")
        self.pump()
        if self.config.get("enabled"):
            self.start()

    def save_config(self):
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with self.security._lock if hasattr(self, "security") else threading.Lock():
                safe_store.write_text(self.file, json.dumps(self.config), backup=False)
        except OSError as e:
            self.error = f"Could not save the remote access settings: {e}"

    def pump(self):
        while not self.jobs.empty():
            func, result, done = self.jobs.get()
            try:
                result["value"] = func()
            except Exception as e:
                result["error"] = e
            done.set()
        self.app.root.after(15, self.pump)

    def show_last(self, name, data, note):
        """A line at the bottom of the main window: who did what last. Never breaks the action itself."""
        try:
            text = f"{name}: {last_action(data, note)}  •  {time.strftime('%I:%M %p').lstrip('0')}"
            label = getattr(self, "last_label", None)
            if label is None or not label.winfo_exists():
                import tkinter as tk
                root = self.app.root
                label = self.last_label = tk.Label(root, bg="#161616", fg="#e5b84b", anchor="w",
                                                   padx=10, pady=3, font=("Segoe UI", 10, "bold"))
                packed = root.pack_slaves()
                if packed:
                    label.pack(side="bottom", fill="x", before=packed[0])
                else:
                    label.place(relx=0, rely=1, anchor="sw")
            label.config(text=text)
        except Exception:
            pass

    def announce(self, name, device):
        """Show who just signed in. Queued for the Tk thread; the sign-in does not wait for it."""
        def show():
            if not self.config.get("notify", True):
                return
            from remote_admin_ui import notify_sign_in
            notify_sign_in(self.app.root, name, device)
        self.jobs.put((show, {}, threading.Event()))

    def on_tk_thread(self, func):
        result, done = {}, threading.Event()
        self.jobs.put((func, result, done))
        if not done.wait(15):
            raise ValueError("The main PC is busy (is a message box open there?). Reload to check your change.")
        if "error" in result:
            raise result["error"]
        return result["value"]

    def start(self):
        if self.server:
            return True
        remote = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 20
            protocol_version = "HTTP/1.1"   # keep the connection open: no new handshake on every tap
            disable_nagle_algorithm = True

            def log_message(self, *args):
                pass                        # the installed app has no console to write to

            def reply(self, status, body, kind="application/json; charset=utf-8"):
                if not isinstance(body, bytes):
                    body = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
                self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'")
                self.end_headers()
                self.wfile.write(body)

            def signed_in(self, *perms):
                """The person making this request, or None after replying with the refusal."""
                ip = self.client_address[0]
                who = remote.security.session(self.headers.get("X-Session", ""), ip)
                if who is None:
                    self.close_connection = True   # a request body may be left unread
                    self.reply(401, {"error": "Please sign in with your PIN."})
                elif (self.command == "POST" and urlsplit(self.path).path not in ("/api/pin", "/api/logout")
                      and remote.security.first_time(who["uid"])):
                    # the popup is only a screen: removing it in the browser must not unlock control
                    self.close_connection = True
                    self.reply(403, {"error": "Save a new PIN or keep your given PIN first. "
                                              "Refresh this page to see the choice."})
                elif perms and not set(perms) & set(who["perms"]):
                    self.close_connection = True
                    remote.security.audit("denied", ip, user=who["name"], device=who["device"],
                                          detail="needs " + " or ".join(perms))
                    self.reply(403, {"error": "Your PIN does not allow this."})
                else:
                    return who

            def about(self, who):
                return {"name": who["name"], "perms": who["perms"],
                        "offer_pin": remote.security.first_time(who["uid"])}

            def login(self, size):
                if not 0 < size <= 1000:
                    raise ValueError("Unknown request.")
                data = json.loads(self.rfile.read(size))
                ip = self.client_address[0]
                token, reason, retry = remote.security.login(
                    ip, data.get("pin"), device_name(self.headers.get("User-Agent")), data.get("remember"))
                if token:
                    who = remote.security.session(token, ip)
                    remote.announce(who["name"], who["device"])
                    return self.reply(200, {"token": token, "me": self.about(who)})
                if reason == "locked":
                    return self.reply(429, {"error": "Too many wrong PINs. Try again later.", "retry": retry})
                self.reply(401, {"error": "Wrong PIN."})

            def handle_request(self, work):
                ip = self.client_address[0]
                try:
                    if not allowed_client(ip):
                        remote.security.audit("network_denied", ip)
                        self.close_connection = True
                        return self.reply(403, {"error": "Connect through Tailscale."})
                    work()
                except Conflict as e:
                    self.reply(409, {"error": str(e)})
                except Forbidden as e:
                    remote.security.audit("denied", ip, detail=str(e))
                    self.reply(403, {"error": str(e)})
                except Exception as e:
                    remote.security.audit("remote_error", ip, result=type(e).__name__)
                    self.close_connection = True
                    # only our own messages go out: others can name files and folders on this PC
                    self.reply(400, {"error": str(e) if isinstance(e, ValueError)
                                     else "The main PC could not do that."})

            def upload(self, url, size):
                query = parse_qs(url.query)
                kind = query.get("kind", [""])[0]
                who = self.signed_in("timer" if kind == "timer_bg" else "edit")
                if not who:
                    return
                name = re.sub(r"[^\w .()-]", "_", os.path.basename(query.get("name", [""])[0]))[-80:].lstrip(". ")
                stem, ext = os.path.splitext(name)
                types = {**FILE_TYPES, "timer_bg": TIMER_BG_TYPES}.get(kind, ())
                if ext.lower() not in types or not stem:
                    raise ValueError("That type of file cannot be used here.")
                if not 0 < size <= MAX_UPLOAD:
                    raise ValueError("The file must be smaller than 500 MB.")
                remote.media_dir.mkdir(parents=True, exist_ok=True)
                target, n = remote.media_dir / name, 1
                while target.exists():               # never overwrite a file a song may be using
                    n += 1
                    target = remote.media_dir / f"{stem} ({n}){ext}"
                part = remote.media_dir / (secrets.token_hex(6) + ".part")
                try:
                    with open(part, "wb") as out:
                        while size:
                            block = self.rfile.read(min(size, 262144))
                            if not block:
                                raise ValueError("The upload was interrupted.")
                            out.write(block)
                            size -= len(block)
                    part.replace(target)
                finally:
                    part.unlink(missing_ok=True)
                remote.security.audit("media_uploaded", self.client_address[0], user=who["name"],
                                      device=who["device"], file_type=kind, detail=target.name)
                self.reply(200, {"name": target.name})

            def do_GET(self):
                def work():
                    url = urlsplit(self.path)
                    if url.path == "/api/ping":          # keeps "Active" true while a window is open
                        if self.signed_in():
                            self.reply(200, {})
                        return
                    if url.path == "/api/state":
                        if self.signed_in():
                            self.reply(200, remote.on_tk_thread(
                                lambda: {**state(remote.app), "timer": timer_info(remote.app, remote.media_dir)}))
                        return
                    if url.path == "/api/timer_face":
                        if not self.signed_in("timer"):
                            return
                        mon, image = remote.on_tk_thread(timer_picture(remote.app))
                        if mon is not None:
                            return self.reply(200, cached_picture(remote.app, mon), "image/jpeg")
                        if image is None or image.getbbox() is None:     # minimized: nothing to copy
                            return self.reply(404, {"error": "No preview."})
                        out = io.BytesIO()
                        image.save(out, "JPEG", quality=85)
                        return self.reply(200, out.getvalue(), "image/jpeg")
                    if url.path == "/api/frame":
                        if not self.signed_in():
                            return
                        query = parse_qs(url.query)
                        wanted = query.get("display", [""])[0]
                        anything = query.get("any", [""])[0] == "1"

                        def lyrics_screen():       # the web page only sees lyrics; never a copy of a screen
                            return next((w.mon for i, w in remote.app.windows.items() if str(i) == wanted
                                         and (w.mode == "lyrics" or (anything and w.mode != "mirror"))), None)
                        mon = remote.on_tk_thread(lyrics_screen)
                        if mon is None:
                            return self.reply(404, {"error": "Nothing on that screen."})
                        return self.reply(200, cached_picture(remote.app, mon), "image/jpeg")
                    if url.path == "/api/slide":
                        if not self.signed_in("ppt"):
                            return
                        n = int(parse_qs(url.query).get("n", ["0"])[0])
                        big = bool(parse_qs(url.query).get("big"))
                        slide = remote.on_tk_thread(lambda: None if big and n not in remote.app.ppt_hi_ready
                                                    and not remote.app.exporter_failed else remote.app.get_slide(n))
                        if slide is None:
                            return self.reply(404, {"error": "Slide picture not ready."})
                        small = slide.convert("RGB")
                        side = 1920 if big else 320
                        small.thumbnail((side, side))
                        out = io.BytesIO()
                        small.save(out, "JPEG", quality=75)
                        return self.reply(200, out.getvalue(), "image/jpeg")
                    if self.path == "/":
                        self.reply(200, PAGE, "text/html; charset=utf-8")
                    elif self.path == "/icon.png":
                        self.reply(200, ICON, "image/png")
                    elif self.path != "/api/library":
                        self.reply(404, {"error": "Not found."})
                    else:
                        who = self.signed_in()
                        if who:
                            self.reply(200, {**remote.on_tk_thread(lambda: library(remote.app)),
                                             "me": self.about(who)})
                self.handle_request(work)

            def do_POST(self):
                def work():
                    size = int(self.headers.get("Content-Length") or 0)
                    url = urlsplit(self.path)
                    if url.path == "/api/upload":
                        return self.upload(url, size)
                    if url.path == "/api/login":
                        return self.login(size)
                    if url.path == "/api/logout":
                        who = self.signed_in()
                        if who:
                            self.close_connection = True
                            remote.security.sign_out(who["sid"], self.client_address[0])
                            self.reply(200, {})
                        return
                    if url.path == "/api/pin":
                        if not 0 < size <= 1000:
                            raise ValueError("Unknown request.")
                        if not self.signed_in():
                            return
                        data = json.loads(self.rfile.read(size))
                        if not data.get("keep") and not isinstance(data.get("pin"), str):
                            raise ValueError("Enter a 6-digit PIN.")
                        remote.security.choose_pin(self.headers.get("X-Session", ""), self.client_address[0],
                                                   None if data.get("keep") else data["pin"],
                                                   data.get("current"))
                        return self.reply(200, {})
                    if self.path != "/api/change" or not 0 < size <= 1_000_000:
                        self.close_connection = True
                        return self.reply(404, {"error": "Not found."})
                    if not self.signed_in():       # before reading a large body from a stranger
                        return
                    data = json.loads(self.rfile.read(size))
                    who = self.signed_in(*needed(data))
                    if not who:
                        return
                    me = self.about(who)
                    if data.get("op") == "style_info":
                        return self.reply(200, remote.on_tk_thread(
                            lambda: style_info(remote.app, remote.media_dir, data)))
                    if data.get("op") == "bible_search":
                        result = bible_search(remote.app, data.get("query"), data.get("version"))   # only reads files
                        return self.reply(200, result)
                    note = [""]

                    def change():
                        check_close(remote.app, who["perms"], data)
                        note[0] = describe(remote.app, data)
                        if data.get("op") == "style":
                            apply_style(remote.app, remote.media_dir, data)
                        elif data.get("op") in ("screen", "timer", "media", "ppt", "bible"):
                            if data.get("op") == "bible" and data.get("action") == "present":
                                present_bible(remote.app, data)
                            elif data.get("op") == "timer" and data.get("action") == "look":
                                timer_look(remote.app, remote.media_dir, data)
                            else:
                                control_app(remote.app, data)
                        else:
                            screen = data.get("op") in ("present", "step", "close")
                            if screen:
                                control_screen(remote.app, data)
                            else:
                                apply_change(remote.app, data, who["name"])
                        remote.show_last(who["name"], data, note[0])
                        return {**library(remote.app), "me": me}

                    def log(result):
                        remote.security.audit("action", self.client_address[0], user=who["name"],
                                              device=who["device"], operation=data.get("op"),
                                              action=data.get("action"), detail=note[0], result=result)
                    try:
                        result = remote.on_tk_thread(change)
                    except Exception:
                        log("failed")
                        raise
                    log("ok")
                    self.reply(200, result)
                self.handle_request(work)

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = os.name != "nt"    # on Windows this would let two programs share the port

            def handle_error(self, *args):
                pass

        try:
            self.server = Server(("0.0.0.0", PORT), Handler)
        except OSError as e:
            self.error = f"Remote access could not start on port {PORT}: {e}"
            return False
        self.error = ""
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return True

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def set_enabled(self, on):
        ok = self.start() if on else (self.stop() or True)
        self.config["enabled"] = bool(on and ok)
        self.save_config()


# the app icon, shown on a phone's Home Screen
ICON = base64.b64decode(
    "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"
    "AABJRU5ErkJggg==")
