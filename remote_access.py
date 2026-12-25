"""Remote access: edit saved lyrics from another computer's browser, over Tailscale.

The web server runs on its own threads. Anything that touches the songs is handed to the Tk
thread through a queue, because Tkinter must only be used from there.
"""
import base64
import io
import hmac
import ipaddress
import json
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import remote_security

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


def apply_change(app, data):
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

    if op == "save_song":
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
        songs.remove(find(data.get("old") or {}))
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
    return {"folders": list(app.lyrics_folders), "live": live,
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
        self.security = remote_security.RemoteSecurity(data_dir / "remote_audit.log")
        try:
            self.config = json.loads(self.file.read_text(encoding="utf-8"))
            assert isinstance(self.config, dict)
        except Exception:
            self.config = {}
        _, key_changed = remote_security.ensure_access_key(self.config)
        if key_changed:
            self.save_config()
            self.security.audit("access_key_upgraded", "local")
        self.pump()
        if self.config.get("enabled"):
            self.start()

    def save_config(self):
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(self.config), encoding="utf-8")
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

            def authorised(self):
                ok, reason, retry = remote.security.authenticate(
                    self.client_address[0], self.headers.get("X-Key", ""), remote.config["key"])
                if ok:
                    return True
                self.close_connection = True   # a request body may be left unread
                if reason == "locked":
                    self.send_response(429)
                    self.send_header("Retry-After", str(retry))
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(b'{"error":"Too many failed attempts. Try again later."}')))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(b'{"error":"Too many failed attempts. Try again later."}')
                else:
                    self.reply(401, {"error": "Wrong access key."})
                return False

            def handle_request(self, work):
                try:
                    if not allowed_client(self.client_address[0]):
                        remote.security.audit("network_denied", self.client_address[0])
                        self.close_connection = True
                        return self.reply(403, {"error": "Connect through Tailscale."})
                    work()
                except Conflict as e:
                    remote.security.audit("remote_conflict", self.client_address[0], result="conflict")
                    self.reply(409, {"error": str(e)})
                except Exception as e:
                    remote.security.audit("remote_error", self.client_address[0], result=type(e).__name__)
                    self.close_connection = True
                    self.reply(400, {"error": str(e)})

            def upload(self, url, size):
                if not self.authorised():
                    return
                query = parse_qs(url.query)
                kind = query.get("kind", [""])[0]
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
                remote.security.audit("media_uploaded", self.client_address[0], file_type=kind)
                self.reply(200, {"name": target.name})

            def do_GET(self):
                def work():
                    url = urlsplit(self.path)
                    if url.path == "/api/state":
                        if self.authorised():
                            self.reply(200, remote.on_tk_thread(
                                lambda: {**state(remote.app), "timer": timer_info(remote.app, remote.media_dir)}))
                        return
                    if url.path == "/api/timer_face":
                        if not self.authorised():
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
                        if not self.authorised():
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
                        if not self.authorised():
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
                    elif self.authorised():
                        self.reply(200, remote.on_tk_thread(lambda: library(remote.app)))
                self.handle_request(work)

            def do_POST(self):
                def work():
                    size = int(self.headers.get("Content-Length") or 0)
                    url = urlsplit(self.path)
                    if url.path == "/api/upload":
                        return self.upload(url, size)
                    if self.path != "/api/change" or not 0 < size <= 1_000_000:
                        self.close_connection = True
                        return self.reply(404, {"error": "Not found."})
                    if not self.authorised():
                        return
                    data = json.loads(self.rfile.read(size))
                    if data.get("op") == "style_info":
                        return self.reply(200, remote.on_tk_thread(
                            lambda: style_info(remote.app, remote.media_dir, data)))
                    if data.get("op") == "bible_search":
                        result = bible_search(remote.app, data.get("query"), data.get("version"))   # only reads files
                        return self.reply(200, result)

                    def change():
                        if data.get("op") == "style":
                            apply_style(remote.app, remote.media_dir, data)
                            return library(remote.app)
                        if data.get("op") in ("screen", "timer", "media", "ppt", "bible"):
                            if data.get("op") == "bible" and data.get("action") == "present":
                                present_bible(remote.app, data)
                            elif data.get("op") == "timer" and data.get("action") == "look":
                                timer_look(remote.app, remote.media_dir, data)
                            else:
                                control_app(remote.app, data)
                            return library(remote.app)
                        screen = data.get("op") in ("present", "step", "close")
                        (control_screen if screen else apply_change)(remote.app, data)
                        return library(remote.app)
                    result = remote.on_tk_thread(change)
                    remote.security.audit("remote_action", self.client_address[0],
                                          operation=data.get("op", "unknown"),
                                          action=data.get("action", ""), result="success")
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

    def new_key(self):
        self.config["key"] = remote_security.new_access_key()
        self.save_config()
        self.security.audit("access_key_rotated", "local")


# the app icon, shown on a phone's Home Screen
ICON = base64.b64decode(
    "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"
    "AABJRU5ErkJggg==")


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Display Remote">
<meta name="apple-mobile-web-app-status-bar-style" content="black">
<meta name="theme-color" content="#14161a">
<link rel="apple-touch-icon" href="/icon.png"><link rel="icon" href="/icon.png">
<title>TanghalDeck Remote</title>
<style>
:root{color-scheme:dark;--bg:#0b1020;--panel:#141d31;--panel2:#1b2941;--line:#2b3a55;--text:#edf3ff;--muted:#91a2bd;--accent:#e5b84b;--accentText:#17130a;--danger:#ef7777;--good:#54c79a}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:radial-gradient(1000px 480px at 50% -220px,#263b60 0,transparent 70%),var(--bg);color:var(--text);font:15px "Segoe UI",system-ui,sans-serif;padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}
input,textarea,select{width:100%;padding:12px;background:#0c1425;color:var(--text);border:1px solid var(--line);border-radius:10px;font:inherit;min-height:44px}textarea{resize:vertical}button{min-height:44px;padding:10px 14px;background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:10px;font:600 14px inherit;cursor:pointer;touch-action:manipulation}button:active{transform:translateY(1px)}button.main{background:var(--accent);color:var(--accentText);border-color:var(--accent);font-weight:800}button:disabled{opacity:.4;cursor:not-allowed}.card{background:linear-gradient(145deg,#17233a,#121b2d);border:1px solid var(--line);border-radius:16px;margin:10px;padding:14px;box-shadow:0 10px 30px #0002}header{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}h1{font-size:21px;margin:0;letter-spacing:.2px}.muted{color:var(--muted)}.label{font-weight:750;margin:0 0 9px}.brand{display:flex;align-items:center;gap:10px}.brandmark{width:36px;height:36px;border-radius:11px;background:var(--accent);color:#17130a;display:grid;place-items:center;font-weight:900}#message{color:var(--accent);margin:0 14px;min-height:20px;font-size:13px}#login{max-width:440px;margin:10vh auto}.subhead{font-size:12px;color:var(--muted);letter-spacing:1.4px;text-transform:uppercase;font-weight:800}.tabs{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px;margin:10px}.tab{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;padding:10px 4px;min-height:66px;background:#121d30}.tab span:first-child{font-size:20px}.tab.active{background:var(--accent);color:var(--accentText);border-color:var(--accent)}.panel{margin:10px}.panelhead{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px}.panelhead h2{font-size:18px;margin:0}.grid2{display:grid;grid-template-columns:1fr 1fr;gap:8px}.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.wide{grid-column:1/-1}.controls{display:grid;grid-template-columns:1fr 1fr;gap:8px}#preview{position:relative;aspect-ratio:16/9;display:flex;align-items:center;justify-content:center;text-align:center;white-space:pre-wrap;overflow:hidden;padding:6%;font-weight:750;font-size:clamp(17px,4.5vw,32px);text-shadow:2px 2px 0 #000;background:linear-gradient(145deg,#172d4b,#321e32)}#status{font-size:13px;margin:8px 0}#picture{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:#000}#list{margin-top:8px;background:#0c1425;padding:6px;border-radius:12px;max-height:50vh;overflow:auto}.folder{display:flex;align-items:center;background:#1b2941;margin-top:5px;border-radius:8px}.folder b{flex:1;padding:12px 9px;cursor:pointer;overflow-wrap:anywhere}.folder button{background:none;border:0}.song{display:flex;justify-content:space-between;gap:8px;background:#131e31;padding:12px 10px;margin-top:4px;font-weight:700;cursor:pointer;border-radius:8px}.song.on{background:var(--accent);color:#17130a}.inside{margin-left:12px}.slide{margin:6px 4px;padding:11px;background:#17243a;border:1px solid #344764;border-radius:9px;white-space:pre-wrap;cursor:pointer;font-size:14px}.slide.on{border-color:var(--accent)}#actions{position:sticky;bottom:0;display:grid;grid-template-columns:repeat(3,1fr);gap:7px;background:#0b1020ed;padding:10px 10px calc(10px + env(safe-area-inset-bottom));border-top:1px solid var(--line)}.overlay{position:fixed;inset:0;background:#000b;display:flex;align-items:center;justify-content:center;padding:env(safe-area-inset-top) 8px env(safe-area-inset-bottom)}.overlay>div{background:#101a2c;width:100%;max-width:800px;height:94%;display:flex;flex-direction:column;border:1px solid var(--line);border-radius:16px;overflow:hidden}.bar{display:flex;justify-content:space-between;align-items:center;background:#1b2941;padding:8px 8px 8px 14px}.bar button{background:none;border:0;font-size:20px;width:48px}.body{flex:1;display:flex;flex-direction:column;padding:10px;min-height:0;gap:7px}.tools{display:grid;grid-template-columns:1fr 1fr;gap:7px;background:#121d30;padding:8px;border-radius:10px}#lyrics{flex:1;min-height:90px}#note{color:var(--accent);font-size:13px}.foot{display:flex;justify-content:flex-end;gap:8px;background:#121d30;padding:10px}.result{padding:12px;background:#1a2940;border:1px solid var(--line);border-radius:10px;margin:7px 0}.result button{margin-top:8px}.bigtime{font-size:clamp(38px,12vw,72px);font-weight:800;text-align:center;letter-spacing:2px;padding:20px 4px}.helper{font-size:12px;color:var(--muted);margin-top:7px}#fields{flex:1;overflow:auto;padding:10px}#fields label{display:block;margin:10px 0 3px}#fields input[type=range]{padding:0;accent-color:var(--accent)}#fields input[type=color]{height:44px;padding:4px}#fields input[type=checkbox]{width:auto;margin-right:8px}#fields h3{margin:18px 0 0;border-bottom:1px solid var(--line);font-size:15px}
.timerscreen{background:#000;border-radius:12px;min-height:200px;display:flex;align-items:center;justify-content:center;overflow:hidden}#timerFace{width:100%;display:block}
.timerbody{display:grid;grid-template-columns:minmax(0,1fr);gap:14px;margin-top:10px;align-items:start}.step{display:flex;gap:4px;margin-top:4px}.step button{padding:0;min-width:34px}.step input{min-width:0;text-align:center;padding:8px 2px}.presets{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}.presets button{flex:1}
@media(min-width:900px){.timerbody{grid-template-columns:minmax(0,1fr) 420px}}
@media(max-width:520px){#timerPanel .grid3{grid-template-columns:1fr}}
#pptStage{display:grid;grid-template-columns:minmax(0,1fr);grid-template-areas:"cur" "next" "gal"}#pptStage .card{min-width:0}#pptStage .cur{grid-area:cur}#pptStage .next{grid-area:next}#pptStage .gal{grid-area:gal}#pptStage .gal .slides{max-height:60vh;overflow:auto;padding:4px}#pptStage[data-layout=all_slides] .gal .slides{max-height:75vh}
#pptLayoutList label{display:flex;gap:10px;align-items:flex-start;padding:9px 2px}#pptLayoutList input{width:auto;min-height:0;margin-top:3px}
@media(min-width:700px){
#pptStage[data-layout=presenter]{grid-template-columns:minmax(0,1fr) 340px;grid-template-areas:"cur next" "cur gal";grid-template-rows:auto 1fr;align-items:start}
#pptStage[data-layout=current_next]{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-areas:"cur next";align-items:start}
#pptStage[data-layout=vertical]{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-areas:"cur cur" "next gal";align-items:start}
#pptStage[data-layout=current_next] .gal,#pptStage[data-layout=all_slides] .cur,#pptStage[data-layout=all_slides] .next,#pptStage[data-layout=top_grid] .next{display:none}
#pptStage[data-layout=all_slides]{grid-template-areas:"gal"}
#pptStage[data-layout=top_grid]{grid-template-areas:"cur" "gal"}
#pptStage[data-layout=top_grid] .slides{grid-template-columns:repeat(5,minmax(0,1fr))}
}
@media(min-width:900px){#app{max-width:1180px;margin:auto}.tabs{grid-template-columns:repeat(4,160px);justify-content:start}.panel{max-width:100%}#lyricsPanel .lyrics-layout{display:grid;grid-template-columns:minmax(280px,360px) 1fr;gap:12px;align-items:start}#list{max-height:62vh}.controls{grid-template-columns:repeat(4,1fr)}}
</style></head><body>
<div id="login" class="card"><div class="brand"><div class="brandmark">T</div><div><h1>TanghalDeck Remote</h1><div class="muted">Secure presentation control</div></div></div><p class="muted">Connect to your TanghalDeck computer over your secure network.</p><input id="key" type="password" placeholder="Remote access key" autocomplete="current-password"><p><label><input id="remember" type="checkbox" style="width:auto;min-height:0"> Remember key on this device</label></p><button class="main" id="connect" style="width:100%">Connect</button></div>
<div id="message"></div>
<div id="app" hidden>
<header class="card"><div class="brand"><div class="brandmark">T</div><div><h1>TanghalDeck Remote</h1><div class="muted" style="font-size:12px">Presentation control center</div></div></div><label class="muted" style="display:flex;align-items:center;gap:7px;font-size:13px">Output<select id="display" style="width:auto;max-width:180px"></select></label></header>
<nav class="tabs" aria-label="Remote sections"><button class="tab active" data-tab="lyrics"><span>♫</span><span>Lyrics</span></button><button class="tab" data-tab="bible"><span>✝</span><span>Bible</span></button><button class="tab" data-tab="timer"><span>◷</span><span>Timer</span></button><button class="tab" data-tab="ppt"><span>▣</span><span>PowerPoint</span></button></nav>
<section id="lyricsPanel" class="panel"><div class="card"><div class="panelhead"><div><div class="subhead">Song library</div><h2>Lyrics control</h2></div><button id="folder">＋ Folder</button></div><input id="search" placeholder="Search songs or lyrics"><div id="list"></div></div>
<div class="card"><div class="subhead">On-screen control</div><div id="preview"><span id="words">Select a song to preview</span><img id="picture" alt="" hidden></div><div id="status" class="muted">Ready</div><div class="controls"><button id="prev">◀ Previous</button><button class="main" id="next">Next ▶</button><button class="main" id="present">Present song</button><button id="close" class="red">Close lyrics</button><button id="effects" class="wide">Background &amp; Effects</button></div></div>
<div id="actions"><button id="add">＋ New song</button><button id="edit">Edit</button><button id="remove">Delete</button></div></section>
<section id="biblePanel" class="panel" hidden><div class="card"><div class="panelhead"><div><div class="subhead">Scripture library</div><h2>Bible control</h2></div></div><div class="grid2"><input id="bibleQuery" placeholder="e.g. John 3:16 or love"><select id="bibleVersion"><option>All versions</option></select></div><button class="main" id="bibleSearch" style="width:100%;margin-top:8px">Search Bible</button><div id="bibleResults" style="margin-top:10px"></div></div><div class="card"><div class="subhead">Now presenting</div><h2 id="bibleLiveRef" style="margin:8px 0">Nothing presented</h2><div id="bibleLiveText" class="result muted" style="white-space:pre-wrap">No Bible passage is on screen.</div><img id="bibleLiveView" class="view" alt="Screen being presented" hidden><div id="bibleLiveInfo" class="muted"></div></div><div class="card"><div class="subhead">Selected passage</div><h2 id="bibleRef" style="margin:8px 0">No passage selected</h2><div id="bibleText" class="result muted">Search and select a verse to preview it here.</div><div class="controls"><button id="biblePrev">◀ Previous</button><button id="bibleNext">Next ▶</button><button class="main" id="biblePresent">Present passage</button><button id="bibleClose">Close Bible</button></div></div></section>
<section id="timerPanel" class="panel" hidden><div class="card"><div class="subhead">Countdown control</div><h2>Timer</h2><div class="timerbody"><div class="timerscreen"><img id="timerFace" alt="Timer preview" hidden><div id="timerDisplay" class="bigtime">00:00</div></div><div>
<div class="grid2"><button class="main" id="timerToggle">Start</button><button id="timerReset">Reset</button></div>
<div class="grid3" style="margin-top:12px"><div class="muted">Hours<div class="step"><button data-step="-1" data-for="timerHours" aria-label="Less hours">−</button><input id="timerHours" type="number" inputmode="numeric" min="0" max="99" value="0"><button data-step="1" data-for="timerHours" aria-label="More hours">＋</button></div></div><div class="muted">Minutes<div class="step"><button data-step="-1" data-for="timerMinutes" aria-label="Less minutes">−</button><input id="timerMinutes" type="number" inputmode="numeric" min="0" max="59" value="0"><button data-step="1" data-for="timerMinutes" aria-label="More minutes">＋</button></div></div><div class="muted">Seconds<div class="step"><button data-step="-1" data-for="timerSeconds" aria-label="Less seconds">−</button><input id="timerSeconds" type="number" inputmode="numeric" min="0" max="59" value="0"><button data-step="1" data-for="timerSeconds" aria-label="More seconds">＋</button></div></div></div>
<div class="presets"><button data-preset="60">1 min</button><button data-preset="300">5 min</button><button data-preset="600">10 min</button><button data-preset="1500">25 min</button><button data-preset="3600">1 hour</button></div>
<div class="grid2"><label class="muted">Timer style<select id="timerStyle"></select></label><label class="muted">Timer color<select id="timerColor"></select></label><label class="muted wide">When time is up<select id="timerOvertime"></select></label><label class="muted wide">Timer background<select id="timerBg"></select></label></div>
<div class="grid2" style="margin-top:8px"><button id="timerUpload">Browse…</button><button id="timerClear">Clear</button></div><input id="timerFile" type="file" accept="image/*,video/*,.mkv,.wmv,.apng" hidden>
<p><label><input id="timerSound" type="checkbox" style="width:auto;min-height:0"> Alarm sound (plays on the main PC)</label></p>
<div class="grid2"><button class="main" id="timerShow">Show timer on output</button><button id="timerHide">Close timer</button></div></div></div></div></section>
<section id="pptPanel" class="panel" hidden><div class="card"><div class="panelhead"><div><div class="subhead">Slide show control</div><h2>PowerPoint</h2></div><button id="pptCustomize">▦ Customize Layout</button></div><div id="pptStatus" class="result muted">No PowerPoint presentation is currently running.</div><div class="grid3"><button id="pptPrev">◀ Previous</button><button class="main" id="pptNext">Next ▶</button><button id="pptEnd">End show</button></div><div class="grid2" style="margin-top:10px"><input id="pptGoTo" type="number" min="1" placeholder="Slide number"><button id="pptGo">Go to slide</button></div><div class="helper">Start a PowerPoint presentation on the main TanghalDeck computer first. This remote can then navigate it.</div></div><div id="pptStage" data-layout="presenter" hidden><div class="card cur"><div class="subhead">Current slide</div><img id="pptCur" class="view" alt="Current slide"></div><div class="card next"><div class="subhead">Next slide</div><img id="pptNextImg" class="view" alt="Next slide"><div id="pptLast" class="muted" hidden>Last slide</div></div><div class="card gal"><div class="subhead">All slides – tap to jump</div><div id="pptGrid" class="slides"></div></div></div></section>
<p style="text-align:center"><button id="logout">Disconnect</button></p>
</div>
<div id="pptLayoutBox" class="overlay" hidden style="z-index:20"><div style="height:auto;max-height:94%;max-width:520px">
<div class="bar"><b>Customize Layout</b><button id="pptLayoutX" aria-label="Close">✕</button></div>
<div id="pptLayoutList" style="overflow:auto;padding:12px"></div>
<div class="foot"><button id="pptLayoutCancel">Cancel</button><button class="main" id="pptLayoutApply">Apply layout</button></div></div></div>
<div id="editor" class="overlay" hidden><div>
<div class="bar"><b id="heading"></b><button id="x" aria-label="Close">✕</button></div>
<div class="body"><b>Folder</b><select id="where"></select><b>Song title</b><input id="title">
<b>Lyrics</b><div class="tools"><button id="upper">Uppercase Converter</button><button id="lower">Lowercase Converter</button>
<button class="main" id="auto">Auto Space Verse</button><button id="spaces">All Spaces</button></div>
<div id="note"></div><textarea id="lyrics" placeholder="Leave an empty line between slides"></textarea></div>
<div class="foot"><button class="main" id="save">Save Song</button><button id="cancel">Cancel</button></div></div></div>
<div id="look" class="overlay" hidden><div>
<div class="bar"><b id="looktitle"></b><button id="lookx" aria-label="Close">✕</button></div>
<div id="fields"></div><div id="looknote" style="color:#ffd400;padding:0 10px"></div>
<div class="foot" style="flex-wrap:wrap"><button id="applyall" style="width:100%">Apply to all songs</button><button id="usedefault">Use default</button><button id="setdefault">Set as default</button>
<button class="main" id="applysong">Apply to this song</button><button id="lookcancel">Cancel</button></div></div></div>
<script>
const $ = id => document.getElementById(id);
let key = localStorage.getItem("key") || sessionStorage.getItem("key") || "";
let data = {songs: [], folders: [], displays: [], live: {}}, shown = "", connected = false;
let selected = null, expanded = false, page = 0, editing = null, busy = 0, seen = "", queue = Promise.resolve();
const open = new Set();
let current = "";
const say = t => { $("message").textContent = t; };
const id = s => JSON.stringify([s.title, s.folder, s.lyrics]);
const pages = s => s.lyrics.trim().split(/\n\s*\n/).map(p => p.trim()).filter(p => p);
const song = () => data.songs.find(s => id(s) === selected);
const live = () => data.live[$("display").value];

async function call(path, body) {
  const r = await fetch(path, {method: body ? "POST" : "GET", headers: {"X-Key": key},
                               body: body ? JSON.stringify(body) : undefined});
  const j = await r.json();
  if (!r.ok) throw Object.assign(new Error(j.error), {status: r.status});
  return j;
}
function accept(j) {
  const text = JSON.stringify(j);
  if (text !== shown) { shown = text; data = j; draw(); }
}
function showLogin() { connected = false; $("app").hidden = true; $("editor").hidden = true; $("look").hidden = true; $("login").hidden = false; }
async function load() {
  try {
    accept(await call("/api/library"));
    sessionStorage.setItem("key", key);
    if ($("remember").checked) localStorage.setItem("key", key);
    if (!connected) say("");
    connected = true; $("login").hidden = true; $("app").hidden = false;
  } catch (e) {
    say(e.status ? e.message : "Cannot reach the main PC.");
    if (e.status === 401) showLogin();
  }
}
function change(body, done) {                  // one at a time and in order, so no tap is lost
  busy++;
  const result = queue.then(() => send(body, done)).finally(() => { busy--; });
  queue = result;
  return result;
}
async function send(body, done) {
  try { accept(await call("/api/change", body)); say(done || ""); return true; }
  catch (e) {
    say(e.status ? e.message : "Cannot reach the main PC. Your change may not be saved.");
    if (e.status === 409) await load();
    return false;
  }
}
function el(tag, cls, text, click) {
  const n = document.createElement(tag); n.className = cls; n.textContent = text;
  if (click) n.onclick = click; return n;
}
function draw() {
  const choice = $("display").value;
  $("display").textContent = "";
  for (const d of data.displays) {
    const o = el("option", "", d.name + (d.here ? " (control window)" : "")); o.value = d.idx; o.disabled = d.here;
    $("display").append(o);
  }
  const usable = data.displays.filter(d => !d.here);
  $("display").value = usable.some(d => String(d.idx) === choice) ? choice : usable.length ? usable[0].idx : "";
  drawList(); drawPreview();
}
function drawList() {
  const q = $("search").value.trim().toLowerCase(), list = $("list");
  list.textContent = "";
  for (const name of [...data.folders, ""]) {
    const songs = data.songs.filter(s => s.folder === name &&
      (s.title + " " + s.lyrics + " " + s.folder).toLowerCase().includes(q));
    if (!songs.length && (q || !name)) continue;
    const isOpen = !name || q || open.has(name);
    if (name) {
      const row = el("div", "folder", "");
      row.append(el("b", "", (isOpen ? "▼  " : "▶  ") + name + "  (" + songs.length + ")", () => {
        if (open.has(name)) { open.delete(name); current = ""; } else { open.add(name); current = name; }
        drawList();
      }), el("button", "", "Rename", async () => {
        const n = (prompt("Folder name", name) || "").trim();
        if (n && n !== name && await change({op: "rename_folder", folder: name, name: n}, "Folder renamed.")) {
          if (open.delete(name)) open.add(n);
          if (current === name) current = n;
          drawList();
        }
      }), el("button", "red", "Delete", () => {
        if (confirm("Delete the folder " + name + "? Its songs are kept."))
          change({op: "delete_folder", folder: name}, "Folder deleted.");
      }));
      list.append(row);
    } else if (data.folders.length) list.append(el("div", "muted", "Not in a folder"));
    if (!isOpen) continue;
    for (const s of songs) {
      const on = id(s) === selected, inside = name ? " inside" : "";
      const row = el("div", "song" + (on ? " on" : "") + inside, "", () => {
        expanded = !(on && expanded); selected = id(s); if (!on) page = 0; drawList(); drawPreview();
      });
      row.append(el("span", "", s.title), el("span", "", on && expanded ? "▼" : "▶"));
      list.append(row);
      if (on && expanded) pages(s).forEach((text, i) => list.append(
        el("div", "slide" + (i === page ? " on" : "") + inside, text, () => {
          page = i; drawList(); drawPreview();
          if (live()) present();          // already on screen: jump to this slide, as on the PC
        })));
    }
  }
  if (!list.children.length) list.append(el("div", "muted", "No saved songs found"));
}
function drawPreview() {
  const now = live();
  if (now && !song()) {
    const onAir = data.songs.find(x => x.title === now.title);
    if (onAir) { selected = id(onAir); page = now.page; drawList(); }
  }
  const s = song(), list = s ? pages(s) : [];
  // while the selected song is on screen, follow the screen
  const state = now ? [$("display").value, now.title, now.page].join("|") : "";
  if (state !== seen) {
    seen = state;
    if (now && s && now.title === s.title && now.text === (list[now.page] || "") && page !== now.page) {
      page = now.page; drawList();
    }
  }
  page = Math.max(0, Math.min(page, list.length - 1));
  const onScreen = now && (!s || now.title === s.title);
  $("words").textContent = onScreen ? now.text : s ? list[page] || "" : "Select a song or add a new song";
  $("status").textContent = now ? "LIVE: " + now.title + " (" + (now.page + 1) + " of " + now.total + ")"
                                : !$("display").value ? "No second screen is available on the main PC."
                                : "Not on screen (the preview shows the words only)";
  if (!now) $("picture").hidden = true;
  $("present").disabled = !s || !$("display").value;
  $("close").disabled = !now;
  $("edit").disabled = $("remove").disabled = !s;
  $("prev").disabled = $("next").disabled = !now && !s;
}
function present() {
  const s = song();
  if (!s) return;
  instant(pages(s)[page]);
  change({op: "present", old: s, page: page, display: Number($("display").value)}).then(settle);
}
function step(delta) {
  if (live()) {
    const s = song(), list = s && live().title === s.title ? pages(s) : [];
    if (list.length) {
      page = Math.max(0, Math.min(list.length - 1, page + delta)); drawList(); instant(list[page]);
    }
    return change({op: "step", delta: delta, display: Number($("display").value)}).then(settle);
  }
  page += delta; drawPreview(); drawList();
}
function edit(s) {
  editing = s;
  $("heading").textContent = s ? "Edit Song" : "New Song";
  $("where").textContent = "";
  for (const name of ["", ...data.folders]) {
    const o = el("option", "", name || "(No folder)"); o.value = name; $("where").append(o);
  }
  $("where").value = s ? s.folder : current;
  $("title").value = s ? s.title : "";
  $("lyrics").value = s ? s.lyrics : "";
  $("note").textContent = "";
  $("editor").hidden = false;
}
// the same text tools as the PC's song editor
const clean = () => $("lyrics").value.replace(/\r\n?/g, "\n");
$("upper").onclick = () => { $("lyrics").value = clean().toUpperCase(); };
$("lower").onclick = () => { $("lyrics").value = clean().toLowerCase(); };
$("spaces").onclick = () => {
  const lines = clean().split("\n").map(l => l.trim()).filter(l => l);
  if (lines.length) $("lyrics").value = lines.join("\n\n");
  $("note").textContent = lines.length ? "Done! " + lines.length + " lines, one per slide." : "Enter some lyrics first.";
};
$("auto").onclick = () => {
  const heading = /^\s*\[?\s*(?:verse\s*\d*|chorus|pre[- ]?chorus|bridge|intro|outro|tag|refrain|interlude)\s*\]?\s*:?\s*$/i;
  const slides = [];
  for (const block of clean().split(/\n\s*\n/)) {
    const lines = block.split("\n").map(l => l.replace(/[ \t]+/g, " ").trim()).filter(l => l);
    if (!lines.length) continue;
    const head = heading.test(lines[0]) ? lines.shift() : "";
    if (!lines.length) slides.push(head);
    for (let i = 0; i < lines.length; i += 2) {
      const part = lines.slice(i, i + 2);
      if (head && !i) part.unshift(head);
      slides.push(part.join("\n"));
    }
  }
  if (slides.length) $("lyrics").value = slides.join("\n\n");
  $("note").textContent = slides.length ? "Done! " + slides.length + " slides." : "Enter some lyrics first.";
};
$("save").onclick = async () => {
  const s = {title: $("title").value.trim(), lyrics: clean().trim(), folder: $("where").value};
  if (!s.title || !s.lyrics) { $("note").textContent = "Enter a song title and lyrics."; return; }
  const before = [selected, expanded];
  selected = id(s); expanded = true; page = 0;
  if (s.folder) open.add(s.folder);
  if (await change({op: "save_song", old: editing, ...s}, "Saved on the main PC.")) { $("editor").hidden = true; draw(); }
  else { [selected, expanded] = before; $("note").textContent = $("message").textContent; }
};
$("cancel").onclick = $("x").onclick = () => { $("editor").hidden = true; };
$("add").onclick = () => edit(null);
$("edit").onclick = () => { if (song()) edit(song()); };
$("remove").onclick = () => {
  const s = song();
  if (s && confirm("Delete " + s.title + "?")) change({op: "delete_song", old: s}, "Song deleted.");
};
$("folder").onclick = async () => {
  const n = (prompt("Folder name (example: Sunday Service 12/27/2026)") || "").trim();
  if (n && await change({op: "new_folder", name: n}, "Folder created.")) { open.add(n); current = n; drawList(); }
};
$("present").onclick = present;
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("close").onclick = () => change({op: "close", display: Number($("display").value)});
$("display").onchange = drawPreview;
$("search").oninput = drawList;
$("connect").onclick = () => { key = $("key").value.trim().toLowerCase(); say(""); load(); };
$("key").onkeydown = e => { if (e.key === "Enter") $("connect").click(); };
$("logout").onclick = () => { sessionStorage.removeItem("key"); localStorage.removeItem("key"); location.reload(); };
function instant(text) {
  holdUntil = Infinity; $("picture").hidden = true; $("words").textContent = text;
}
function settle() { holdUntil = Date.now() + (live() ? live().settle : 0) + 150; }
// while lyrics are live, show the real screen
let fetching = false, holdUntil = 0;
async function picture() {
  if (!connected || !live() || document.hidden || fetching || Date.now() < holdUntil) return;
  fetching = true;
  try {
    const r = await fetch("/api/frame?display=" + $("display").value, {headers: {"X-Key": key}});
    if (r.ok && live() && Date.now() >= holdUntil) {
      const old = $("picture").src;
      $("picture").src = URL.createObjectURL(await r.blob()); $("picture").hidden = false;
      if (old.startsWith("blob:")) URL.revokeObjectURL(old);
    }
  } catch (e) {} finally { fetching = false; }
}
setInterval(picture, 500);

// ---- Background & Effects ----
let look = null, lookSong = null;
function add(label, input) { $("fields").append(el("label", "", label), input); return input; }
function choice(name, label, values, names) {
  const s = el("select", "", "");
  values.forEach((v, i) => { const o = el("option", "", names ? names[i] : v); o.value = v; s.append(o); });
  s.value = look.values[name]; s.id = "f_" + name;
  return add(label, s);
}
function box(name, label, type, low, high) {
  const i = el("input", "", ""); i.type = type; i.id = "f_" + name;
  if (low !== undefined) { i.min = low; i.max = high; }
  i.value = look.values[name];
  return add(label, i);
}
function slider(name, label, low, high) {
  const i = box(name, label, "range", low, high), tag = i.previousSibling;
  i.oninput = () => { tag.textContent = label + ": " + i.value; }; i.oninput();
}
function fillEffects() {
  const s = $("f_effect"), mode = $("f_mode").value, q = $("effectsearch").value.trim().toLowerCase();
  const wanted = s.value || look.values.effect;
  s.textContent = "";
  for (const name of look.options.effects[mode]) if (name.toLowerCase().includes(q)) {
    const o = el("option", "", name); o.value = name; s.append(o);
  }
  s.value = wanted;
  if (s.selectedIndex < 0) s.value = look.options.effects[mode].includes(wanted) ? wanted : look.options.mode_defaults[mode];
  if (s.selectedIndex < 0) s.selectedIndex = 0;
}
function fileChoice(key, label, accept) {
  const o = look.options[key], s = el("select", "", ""); s.id = "f_" + key;
  const item = (v, t) => { const n = el("option", "", t); n.value = v; s.append(n); };
  item("", "(None)");
  if (o.current) item("keep", "Current: " + o.current);
  o.uploaded.forEach(n => item(n, n));
  s.value = look.values[key]; add(label, s);
  const pick = el("input", "", ""); pick.type = "file"; pick.accept = accept;
  pick.onchange = async () => {
    const file = pick.files[0]; if (!file) return;
    $("looknote").textContent = "Uploading " + file.name + "…"; $("applysong").disabled = $("setdefault").disabled = $("applyall").disabled = true;
    try {
      const r = await fetch("/api/upload?kind=" + key + "&name=" + encodeURIComponent(file.name),
                            {method: "POST", headers: {"X-Key": key_()}, body: file});
      const j = await r.json();
      if (!r.ok) throw new Error(j.error);
      item(j.name, j.name); s.value = j.name; $("looknote").textContent = "Uploaded. Now tap Apply or Set as default.";
    } catch (e) { $("looknote").textContent = "Upload failed: " + e.message; }
    $("applysong").disabled = $("setdefault").disabled = $("applyall").disabled = false;
  };
  $("fields").append(pick);
}
const key_ = () => key;
const ADJUST = [["brightness", "Brightness", 100, 0, 200], ["contrast", "Contrast", 100, 0, 200],
  ["saturation", "Saturation", 100, 0, 200], ["softness", "Softness / Blur", 0, 0, 100],
  ["effect_opacity", "Background opacity", 100, 0, 100], ["motion_speed", "Motion speed", 100, 25, 200]];
function buildForm() {
  $("fields").textContent = "";
  const v = look.values;
  choice("mode", "Presentation style", ["Praise", "Worship"], ["Praise – energetic", "Worship – atmospheric"]).onchange = fillEffects;
  box("background", "Background color", "color");
  const search = el("input", "", ""); search.id = "effectsearch"; search.oninput = fillEffects;
  add("Search effects (fire, gold, ocean…)", search);
  const effect = el("select", "", ""); effect.id = "f_effect"; add("Moving background effect", effect); fillEffects();
  effect.onchange = () => { $("f_bg_media").value = $("f_image").value = ""; };
  fileChoice("bg_media", "Or your own video / GIF (replaces the effect)", "video/*,image/gif,image/webp,.mkv,.wmv");
  fileChoice("image", "Custom background image", "image/*");
  box("text_color", "Lyrics text color", "color"); box("title_color", "Song title color", "color");
  box("font_size", "Font size (18 to 120)", "number", 18, 120);
  choice("font", "Font family", look.options.fonts.includes(v.font) ? look.options.fonts : [v.font, ...look.options.fonts]);
  $("fields").append(el("h3", "", "Background Visual Adjustments"));
  ADJUST.forEach(([n, l, , low, high]) => slider(n, l, low, high));
  $("fields").append(el("button", "", "Default Settings", () => ADJUST.forEach(([n, , d]) => {
    $("f_" + n).value = d; $("f_" + n).oninput(); })));
  $("fields").append(el("h3", "", "Lyrics Animation & Timing"));
  choice("lyrics_in_effect", "Entrance (In) effect", look.options.in_effects);
  choice("lyrics_out_effect", "Exit (Out) effect", look.options.out_effects);
  choice("lyrics_direction", "Movement direction", ["None", "Left", "Right", "Top", "Bottom"]);
  box("lyrics_in_duration", "Entrance duration (ms)", "number", 80, 10000);
  box("lyrics_out_duration", "Exit duration (ms)", "number", 80, 10000);
  box("lyrics_in_delay", "Delay before entrance (ms)", "number", 0, 10000);
  box("lyrics_out_delay", "Delay before exit (ms)", "number", 0, 10000);
  const auto = el("input", "", ""); auto.type = "checkbox"; auto.id = "f_auto_transition"; auto.checked = v.auto_transition;
  const line = el("label", "", "Auto Transition"); line.prepend(auto); $("fields").append(line);
  $("fields").append(el("button", "", "Default animation", () => {
    for (const [n, d] of [["lyrics_in_effect", "Fade In"], ["lyrics_out_effect", "Fade Out"], ["lyrics_direction", "Left"],
      ["lyrics_in_duration", 650], ["lyrics_out_duration", 350], ["lyrics_in_delay", 0], ["lyrics_out_delay", 0]]) $("f_" + n).value = d;
    auto.checked = false;
  }));
}
$("effects").onclick = async () => {
  lookSong = song() || (live() && data.songs.find(s => s.title === live().title)) || null; say("Loading settings…");
  try { look = await call("/api/change", {op: "style_info", old: lookSong}); }
  catch (e) { say(e.status ? e.message : "Cannot reach the main PC."); return; }
  say("");
  $("looktitle").textContent = lookSong ? "Background for: " + lookSong.title : "Default Background & Effects";
  $("looknote").textContent = "";
  $("applysong").hidden = $("usedefault").hidden = !lookSong;
  $("setdefault").textContent = lookSong ? "Set as default" : "Apply background & effects";
  buildForm(); $("look").hidden = false; $("fields").scrollTop = 0;
};
async function applyLook(target) {
  const values = {auto_transition: $("f_auto_transition").checked};
  for (const name of Object.keys(look.values))
    if (name !== "auto_transition") values[name] = $("f_" + name).value;
  if (await change({op: "style", old: lookSong, target: target, values: values}, "Settings saved on the main PC.")) $("look").hidden = true;
  else $("looknote").textContent = $("message").textContent;
}
$("applysong").onclick = () => applyLook("song");
$("applyall").onclick = () => {
  if (confirm("Use this background and these effects for ALL songs? Songs lose their own backgrounds.")) applyLook("all");
};
$("setdefault").onclick = () => applyLook("default");
$("usedefault").onclick = () => applyLook("clear");
$("lookx").onclick = $("lookcancel").onclick = () => { $("look").hidden = true; };

// ---- Remote workspace navigation ----
let activeTab = "lyrics", biblePicked = null, remoteState = {};
function setTab(name) {
  activeTab = name;
  for (const tab of document.querySelectorAll(".tab")) tab.classList.toggle("active", tab.dataset.tab === name);
  for (const section of ["lyrics", "bible", "timer", "ppt"]) $(section + "Panel").hidden = section !== name;
}
document.querySelectorAll(".tab").forEach(tab => tab.onclick = () => setTab(tab.dataset.tab));
async function refreshRemoteState() {
  if (!connected) return;
  try {
    remoteState = await call("/api/state");
    const t = remoteState.timer || {};
    drawTimer(t);
    const p = remoteState.ppt;
    $("pptStatus").textContent = p ? `${p.name || "PowerPoint"} · Slide ${p.slide} of ${p.count}` : "No PowerPoint presentation is currently running.";
    $("pptPrev").disabled = $("pptNext").disabled = $("pptEnd").disabled = !p;
    $("pptGo").disabled = !p;
    drawBibleLive();
    drawPptLayout();
  } catch (e) { /* library polling displays connection errors */ }
}
// The screen that has a Bible passage: the chosen output if it has one, else whichever does.
function bibleScreen() {
  const live = remoteState.bible || {}, chosen = $("display").value;
  return live[chosen] ? chosen : Object.keys(live)[0] || chosen;
}
function drawBibleLive() {
  const idx = bibleScreen(), v = (remoteState.bible || {})[idx];
  const screen = (remoteState.screens || []).find(s => String(s.idx) === idx);
  $("bibleLiveRef").textContent = v ? v.reference : "Nothing presented";
  $("bibleLiveText").textContent = v ? v.text : "No Bible passage is on screen.";
  $("bibleLiveInfo").textContent = v ? `${screen ? screen.name : "Screen " + idx} · ${v.index + 1} of ${v.total}` : "";
  $("biblePrev").disabled = $("bibleNext").disabled = $("bibleClose").disabled = !v;
}
$("display").addEventListener("change", drawBibleLive);

const pptLayouts = [
  ["presenter", "Presenter View — Current slide left, Next slide and All Slides right"],
  ["current_next", "Current + Next — Two large side-by-side previews"],
  ["all_slides", "Slide Overview — All Slides gallery fills the workspace"],
  ["vertical", "Vertical Presenter — Current slide above Next and All Slides"],
  ["top_grid", "Main + Slide Cards — Main slide on top, card grid below (5 per row)"]];
// Kept on this device; until one is chosen it follows the layout set on the main PC.
function pptLayout() {
  const known = name => pptLayouts.some(l => l[0] === name);
  const mine = localStorage.getItem("pptLayout");
  return known(mine) ? mine : known(remoteState.ppt_layout) ? remoteState.ppt_layout : "presenter";
}
function drawPptLayout() {
  $("pptStage").dataset.layout = pptLayout();
  $("pptStage").hidden = !remoteState.ppt;
}
$("pptCustomize").onclick = () => {
  $("pptLayoutList").textContent = "";
  for (const [value, text] of pptLayouts) {
    const label = el("label", "", ""), radio = document.createElement("input");
    radio.type = "radio"; radio.name = "pptLayout"; radio.value = value; radio.checked = value === pptLayout();
    label.append(radio, el("span", "", text)); $("pptLayoutList").append(label);
  }
  $("pptLayoutBox").hidden = false;
};
$("pptLayoutX").onclick = $("pptLayoutCancel").onclick = () => { $("pptLayoutBox").hidden = true; };
$("pptLayoutApply").onclick = () => {
  const picked = document.querySelector('input[name="pptLayout"]:checked');
  if (picked) localStorage.setItem("pptLayout", picked.value);
  $("pptLayoutBox").hidden = true; drawPptLayout();
};
async function remoteAction(body, success) {
  try { await change(body, success); await refreshRemoteState(); }
  catch (e) { say(e.message || "Remote command failed."); }
}
$("bibleSearch").onclick = async () => {
  const q = $("bibleQuery").value.trim(); if (!q) { say("Enter a Bible reference or search term."); return; }
  $("bibleResults").textContent = "Searching…";
  try {
    const found = await call("/api/change", {op:"bible_search", query:q, version:$ ("bibleVersion").value});
    const versions = $("bibleVersion"), selectedVersion = versions.value;
    versions.textContent = ""; found.versions.forEach(v => { const o=el("option","",v);o.value=v;versions.append(o); });
    versions.value = found.versions.includes(selectedVersion) ? selectedVersion : "All versions";
    const host = $("bibleResults"); host.textContent = "";
    if (!found.results.length) { host.textContent = "No verses found. Try a reference such as John 3:16."; return; }
    found.results.forEach((r) => {
      const card=el("div","result",""); const title=el("b","",`${r.reference} · ${r.version}`);
      const verse=el("div","",r.text); const pick=el("button","","Select verse");
      pick.onclick=()=>{biblePicked=r;$("bibleRef").textContent=`${r.reference} (${r.version})`;$ ("bibleText").textContent=r.text;document.querySelectorAll("#bibleResults .result").forEach(x=>x.style.borderColor="var(--line)");card.style.borderColor="var(--accent)";};
      card.append(title,verse,pick);host.append(card);
    });
    say(`${found.results.length} verse(s) found.`);
  } catch(e) { $("bibleResults").textContent=e.message; }
};
$("bibleQuery").onkeydown=e=>{if(e.key==="Enter")$("bibleSearch").click();};
$("biblePresent").onclick=()=>{if(!biblePicked){say("Select a Bible verse first.");return;}remoteAction({op:"bible",action:"present",display:Number($("display").value),version:biblePicked.version,reference:biblePicked.reference,text:biblePicked.text},"Bible passage presented.");};
$("biblePrev").onclick=()=>remoteAction({op:"bible",action:"previous",display:Number(bibleScreen())},"Previous Bible slide.");
$("bibleNext").onclick=()=>remoteAction({op:"bible",action:"next",display:Number(bibleScreen())},"Next Bible slide.");
$("bibleClose").onclick=()=>remoteAction({op:"bible",action:"close",display:Number(bibleScreen())},"Bible display closed.");
const timerIds = ["timerHours", "timerMinutes", "timerSeconds"];
let timerTotal = null, timerFiles = "";
function fillSelect(node, names, chosen) {
  if (document.activeElement === node) return;
  if (node.dataset.names !== JSON.stringify(names)) {
    node.dataset.names = JSON.stringify(names); node.textContent = "";
    for (const name of names) { const o = el("option", "", name || "No background selected"); o.value = name; node.append(o); }
  }
  node.value = chosen;
}
function drawTimer(t) {
  $("timerDisplay").textContent = t.text || "00:00";
  $("timerToggle").textContent = t.button || "Start";
  if (!t.styles) return;
  if (t.total !== timerTotal && !timerIds.includes(document.activeElement.id)) {
    timerTotal = t.total;
    [Math.floor(t.total / 3600), Math.floor(t.total % 3600 / 60), t.total % 60].forEach((n, i) => $(timerIds[i]).value = n);
  }
  fillSelect($("timerStyle"), t.styles, t.style);
  fillSelect($("timerColor"), t.colors, t.color);
  fillSelect($("timerOvertime"), t.effects, t.overtime);
  const files = ["", ...new Set([...(t.background ? [t.background] : []), ...t.files])];
  fillSelect($("timerBg"), files, t.background);
  $("timerSound").checked = t.sound;
}
const timerAct = (body, done) => remoteAction({op: "timer", ...body}, done);
const timerLook = (name, value) => timerAct({action: "look", key: name, value}, "Timer updated.");
function sendTime() {
  const [h, m, s] = timerIds.map((n, i) => Math.max(0, Math.min(i ? 59 : 99, parseInt($(n).value, 10) || 0)));
  if (h * 3600 + m * 60 + s > 0) timerAct({action: "set", seconds: h * 3600 + m * 60 + s}, "Timer set.");
}
timerIds.forEach(n => $(n).onchange = sendTime);
document.querySelectorAll("[data-step]").forEach(b => b.onclick = () => {
  const input = $(b.dataset.for), top = Number(input.max);
  input.value = ((parseInt(input.value, 10) || 0) + Number(b.dataset.step) + top + 1) % (top + 1);
  sendTime();
});
document.querySelectorAll("[data-preset]").forEach(b => b.onclick = () => timerAct({action: "set", seconds: Number(b.dataset.preset)}, "Timer set."));
$("timerToggle").onclick = () => timerAct({action: "toggle"}, "Timer updated.");
$("timerReset").onclick = () => timerAct({action: "reset"}, "Timer reset.");
$("timerStyle").onchange = e => timerLook("timer_style", e.target.value);
$("timerColor").onchange = e => timerLook("timer_color", e.target.value);
$("timerOvertime").onchange = e => timerLook("timer_overtime", e.target.value);
$("timerBg").onchange = e => timerLook("timer_bg_media", e.target.value);
$("timerClear").onclick = () => timerLook("timer_bg_media", "");
$("timerSound").onchange = e => timerLook("sound", e.target.checked);
$("timerUpload").onclick = () => $("timerFile").click();
$("timerFile").onchange = async () => {
  const file = $("timerFile").files[0]; if (!file) return;
  say("Uploading " + file.name + "…");
  try {
    const r = await fetch("/api/upload?kind=timer_bg&name=" + encodeURIComponent(file.name), {method: "POST", headers: {"X-Key": key}, body: file});
    const j = await r.json();
    if (!r.ok) throw new Error(j.error);
    await timerLook("timer_bg_media", j.name);
  } catch (e) { say("Upload failed: " + e.message); }
  $("timerFile").value = "";
};
$("timerShow").onclick = () => remoteAction({op: "screen", action: "timer", display: Number($("display").value)}, "Timer shown on output.");
$("timerHide").onclick = () => {
  const on = (remoteState.screens || []).find(s => String(s.idx) === $("display").value);
  if (!on || on.showing !== "Timer") { say("The timer is not showing on the selected output."); return; }
  remoteAction({op: "screen", action: "close", display: on.idx}, "Timer closed.");
};
// while the Timer tab is open: digits and picture twice a second
async function timerTick() {
  if (connected && !document.hidden && !$("timerPanel").hidden) {
    try {
      await refreshRemoteState();
      const r = await fetch("/api/timer_face", {headers: {"X-Key": key}});
      $("timerFace").hidden = !r.ok; $("timerDisplay").hidden = r.ok;
      if (r.ok) {
        const old = $("timerFace").src;
        $("timerFace").src = URL.createObjectURL(await r.blob());
        if (old.startsWith("blob:")) URL.revokeObjectURL(old);
      }
    } catch (e) {}
  }
  setTimeout(timerTick, 500);
}
timerTick();
$("pptPrev").onclick=()=>remoteAction({op:"ppt",action:"previous"},"Previous slide.");
$("pptNext").onclick=()=>remoteAction({op:"ppt",action:"next"},"Next slide.");
$("pptEnd").onclick=()=>remoteAction({op:"ppt",action:"end"},"PowerPoint show ended.");
$("pptGo").onclick=()=>remoteAction({op:"ppt",action:"goto",slide:Number($("pptGoTo").value)},"PowerPoint slide selected.");
setInterval(refreshRemoteState, 1500);

setInterval(() => { if (connected && !busy && !document.hidden) load(); }, 3000);   // follow the main PC
if (key) load();
</script>
<script>
(() => {
  const css = document.createElement("style");
  css.textContent = ".view{width:100%;margin-top:8px;border-radius:8px;background:#000}.slides{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:8px;margin-top:8px}.slides button{padding:4px;min-width:0}.slides img{width:100%;display:block}.slides .on{outline:3px solid #ffd400}";
  document.head.append(css);
  const views = [];
  for (const [panel, label] of [["lyrics", "Lyrics"]]) {
    const card = document.createElement("div"), button = document.createElement("button"),
          img = document.createElement("img"), note = document.createElement("div");
    card.className = "card"; button.textContent = "View " + label; img.className = "view"; img.hidden = true; note.className = "muted";
    card.append(button, img, note); $(panel + "Panel").prepend(card);
    const v = {panel, img, note, on: false}; views.push(v);
    button.onclick = () => { v.on = !v.on; button.textContent = (v.on ? "Hide " : "View ") + label; if (!v.on) { img.hidden = true; note.textContent = ""; } };
  }
  const grid = $("pptGrid");
  let big = "";                 // which current/next pictures are already loaded
  const get = url => fetch(url, {headers: {"X-Key": key}});
  async function show(img, url) {
    const r = await get(url);
    if (!r.ok) return false;
    const old = img.src; img.src = URL.createObjectURL(await r.blob()); img.hidden = false;
    if (old) URL.revokeObjectURL(old);
    return true;
  }
  let deck = "";
  async function slides() {
    const ppt = (await (await get("/api/state")).json()).ppt;
    const id = ppt ? ppt.name + ppt.count : "";
    if (id !== deck) {
      deck = id; grid.textContent = "";
      for (let n = 1; ppt && n <= ppt.count; n++) {
        const b = document.createElement("button"), img = document.createElement("img");
        img.alt = "Slide " + n; b.append(img, String(n));
        b.onclick = () => remoteAction({op: "ppt", action: "goto", slide: n}, "Slide " + n);
        grid.append(b);
      }
    }
    for (const [i, b] of [...grid.children].entries()) {
      b.classList.toggle("on", i + 1 === ppt.slide);
      const img = b.firstChild;
      if (!img.src) await show(img, "/api/slide?n=" + (i + 1));
    }
    if (!ppt) { big = ""; return; }
    const want = id + "|" + ppt.slide, last = ppt.slide >= ppt.count;
    if (want !== big) {
      if (last) $("pptNextImg").hidden = true;
      $("pptLast").hidden = !last;
      const cur = await show($("pptCur"), "/api/slide?big=1&n=" + ppt.slide);
      const next = last || await show($("pptNextImg"), "/api/slide?big=1&n=" + (ppt.slide + 1));
      if (cur && next) big = want;
      else {                                // sharp pictures not ready: show the small ones meanwhile
        if (!cur) await show($("pptCur"), "/api/slide?n=" + ppt.slide);
        if (!next) await show($("pptNextImg"), "/api/slide?n=" + (ppt.slide + 1));
      }
    }
  }
  async function tick() {
    try {
      if (connected && !document.hidden) {
        for (const v of views) if (v.on && !$(v.panel + "Panel").hidden) {
          const ok = await show(v.img, "/api/frame?any=1&display=" + $("display").value);
          v.note.textContent = ok ? "" : "Nothing is being presented on the selected screen.";
          if (!ok) v.img.hidden = true;
        }
        if (!$("biblePanel").hidden) {
          const on = !!(remoteState.bible || {})[bibleScreen()];
          if (!on || !await show($("bibleLiveView"), "/api/frame?any=1&display=" + bibleScreen()))
            $("bibleLiveView").hidden = true;
        }
        if (!$("pptPanel").hidden) await slides();
      }
    } catch (e) {}
    setTimeout(tick, 1000);
  }
  tick();
})();
</script></body></html>
"""
