"""Display Control for Windows.

Send a timer, a black screen, a message, a PowerPoint show, a video / audio / image
file, or a copy of another display to a chosen monitor or projector, and watch every
display live from your main screen.

Run it with start.bat, or:  python display_control.py
"""
import copy
import json
import math
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import time
import tkinter as tk
from collections import OrderedDict
from pathlib import Path
from tkinter import font as tkfont
from tkinter import messagebox, simpledialog, filedialog

try:
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

try:
    import mss
    from PIL import Image, ImageDraw, ImageTk
except ImportError:
    print("Missing packages. Run:  python -m pip install mss pillow")
    input("Press Enter to close...")
    raise SystemExit(1)

RESAMPLE = getattr(Image, "Resampling", Image).BILINEAR

BG = "#111111"
CARD = "#1b1b1b"
FG = "#ffffff"
MUTED = "#aaaaaa"
ACCENT = "#ffd400"
GOOD = "#44dd66"
BAD = "#ff5555"
DIGITS_FONT = "Impact"
UI_FONT = "Segoe UI"

if getattr(sys, "frozen", False):  # running as the packaged DisplayControl.exe
    APP_DIR = Path(sys.executable).resolve().parent
    try:  # if the folder is read-only (e.g. Program Files), keep settings in AppData instead
        _probe = APP_DIR / ".write_test"
        _probe.write_text("x")
        _probe.unlink()
    except Exception:
        DATA_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "DisplayControl"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
    else:
        DATA_DIR = APP_DIR
else:
    APP_DIR = Path(__file__).resolve().parent
    DATA_DIR = APP_DIR
SETTINGS_FILE = DATA_DIR / "settings.json"
DEFAULT_SOUND = APP_DIR / "undertaker_entrance.mp3"
NAMES_FILE = DATA_DIR / "display_names.json"

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
DEFAULT_FORMATS = {
    "presentation": "pptx, ppt, pptm, ppsx, pps, ppsm, potx, odp",
    "video": "mp4, m4v, mov, wmv, avi, mpg, mpeg",
    "audio": "mp3, wav, wma, m4a, aac",
    "image": "jpg, jpeg, png, bmp, gif",
}
FORMAT_LABELS = {
    "presentation": "Presentations",
    "video": "Video",
    "audio": "Audio",
    "image": "Images",
}
DEFAULT_SETTINGS = {
    "presentation_folder": "",
    "media_folder": "",
    "remember_last_folder": True,
    "last_presentation_dir": "",
    "last_media_dir": "",
    "formats": dict(DEFAULT_FORMATS),
    "media_autoplay": True,
    "media_loop": False,
    "ppt_loop": False,
    "timer_sound": True,
    "timer_sound_file": "",
    "timer_volume": 80,
    "media_volume": 80,
    "media_muted": False,
}


def parse_exts(text):
    """'mp4, .MOV; *.avi' -> ['mp4', 'mov', 'avi']"""
    out = []
    for part in re.split(r"[,\s;]+", str(text).lower()):
        part = part.strip().lstrip("*").lstrip(".").strip()
        if part and re.fullmatch(r"[a-z0-9]+", part) and part not in out:
            out.append(part)
    return out


class Settings:
    def __init__(self, path):
        self.path = Path(path)
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    def load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        for key, value in raw.items():
            if key == "formats" and isinstance(value, dict):
                for fk, fv in value.items():
                    if fk in DEFAULT_FORMATS and isinstance(fv, str):
                        self.data["formats"][fk] = fv
            elif key in DEFAULT_SETTINGS and key != "formats" and type(value) is type(DEFAULT_SETTINGS[key]):
                self.data[key] = value

    def save(self):
        """Returns None on success, otherwise an error message."""
        try:
            self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            return None
        except Exception as e:
            return str(e)

    def get(self, key):
        return self.data[key]

    def set(self, key, value):
        self.data[key] = value

    def reset(self):
        keep = {k: self.data[k] for k in ("last_presentation_dir", "last_media_dir")}
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        self.data.update(keep)

    def exts(self, kind):
        return parse_exts(self.data["formats"].get(kind, "")) or parse_exts(DEFAULT_FORMATS[kind])

    def patterns(self, *kinds):
        return " ".join(f"*.{e}" for k in kinds for e in self.exts(k))

    def pattern_list(self, *kinds):
        return tuple(f"*.{e}" for k in kinds for e in self.exts(k))

    def kind_of(self, path):
        ext = os.path.splitext(str(path))[1].lower().lstrip(".")
        for kind in ("presentation", "video", "audio", "image"):
            if ext in self.exts(kind):
                return kind
        return None


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------
def fmt(sec):
    negative = sec < 0
    sec = abs(math.ceil(sec - 1e-9)) if negative else math.ceil(sec - 1e-9)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    value = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return f"-{value}" if negative else value


def fmt_ms(ms):
    sec = max(0, int(ms // 1000))
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def draw_cursor(img, x, y, size):
    d = ImageDraw.Draw(img)
    pts = [(0, 0), (0, 1.0), (0.25, 0.78), (0.42, 1.18), (0.56, 1.12), (0.4, 0.74), (0.72, 0.74)]
    pts = [(x + px * size, y + py * size) for px, py in pts]
    r = size * 0.95
    d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 212, 0), width=max(2, int(size / 8)))
    d.polygon(pts, fill=(255, 255, 255), outline=(0, 0, 0))


def mci(cmd):
    """Send a Windows MCI command. Returns (error_code, text)."""
    buf = ctypes.create_unicode_buffer(260)
    err = ctypes.windll.winmm.mciSendStringW(cmd, buf, 259, 0)
    return err, buf.value


def mci_error_text(err):
    try:
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.winmm.mciGetErrorStringW(err, buf, 259)
        return buf.value or f"MCI error {err}"
    except Exception:
        return f"MCI error {err}"


class ScrollFrame(tk.Frame):
    """A frame whose content scrolls vertically and always matches the window width."""

    def __init__(self, parent, bg=BG, on_width=None):
        super().__init__(parent, bg=bg)
        self.on_width = on_width
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, yscrollincrement=20, width=1, height=1)
        self.vbar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.vbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._canvas_configure)

    def _canvas_configure(self, e):
        self.canvas.itemconfigure(self.win, width=e.width)
        if self.on_width:
            self.on_width(e.width)

    def scroll(self, steps):
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(steps, "units")


class Mon:
    def __init__(self, idx, m):
        self.idx = idx
        self.left, self.top = m["left"], m["top"]
        self.w, self.h = m["width"], m["height"]

    @property
    def is_main(self):
        return self.left == 0 and self.top == 0

    def contains(self, x, y):
        return self.left <= x < self.left + self.w and self.top <= y < self.top + self.h


# ----------------------------------------------------------------------------
# Media playback (Windows MCI - no extra packages needed)
# ----------------------------------------------------------------------------
class MediaPlayer:
    _counter = 0

    def __init__(self, path, kind, hwnd=None, box=(0, 0)):
        MediaPlayer._counter += 1
        self.alias = f"dcmedia{MediaPlayer._counter}"
        self.path, self.kind, self.hwnd, self.box = str(path), kind, hwnd, box
        self.opened = self.started = self.paused = False
        self.t0 = 0.0
        self.volume, self.muted = 100, False
        self.error = ""

    def open(self):
        p = self.path.replace('"', "")
        ext = os.path.splitext(p)[1].lower()
        if self.kind == "video" and self.hwnd:
            cmd = f'open "{p}" type mpegvideo alias {self.alias} parent {self.hwnd} style child'
        elif ext in (".mp3", ".mp4", ".m4a", ".aac", ".wma"):
            cmd = f'open "{p}" type mpegvideo alias {self.alias}'
        else:
            cmd = f'open "{p}" alias {self.alias}'
        err, _ = mci(cmd)
        if err:
            self.error = mci_error_text(err)
            return False
        self.opened = True
        mci(f"set {self.alias} time format milliseconds")
        if self.kind == "video" and self.hwnd:
            self._fit_video()
        self.apply_audio()
        return True

    def _fit_video(self):
        bw, bh = self.box
        try:
            err, text = mci(f"where {self.alias} source")
            nums = [int(n) for n in text.split()]
            sw, sh = nums[2] - nums[0], nums[3] - nums[1]
            if err or sw <= 0 or sh <= 0 or bw <= 0 or bh <= 0:
                raise ValueError
            scale = min(bw / sw, bh / sh)
            fw, fh = int(sw * scale), int(sh * scale)
            x, y = (bw - fw) // 2, (bh - fh) // 2
        except Exception:
            x, y, fw, fh = 0, 0, bw, bh
        mci(f"put {self.alias} window at {x} {y} {fw} {fh}")

    def set_volume(self, percent, muted):
        self.volume, self.muted = int(percent), bool(muted)
        self.apply_audio()

    def apply_audio(self):
        if self.opened:
            mci(f"setaudio {self.alias} volume to {0 if self.muted else self.volume * 10}")

    def play(self):
        if not self.opened:
            return
        mci(f"play {self.alias}")
        self.started, self.paused, self.t0 = True, False, time.time()

    def pause(self):
        if self.opened and self.started and not self.paused:
            mci(f"pause {self.alias}")
            self.paused = True

    def resume(self):
        if self.opened and self.paused:
            err, _ = mci(f"resume {self.alias}")
            if err:
                mci(f"play {self.alias}")
            self.paused = False

    def restart(self):
        if self.opened:
            mci(f"seek {self.alias} to start")
            self.play()

    def rewind_and_stop(self):
        if self.opened:
            mci(f"stop {self.alias}")
            mci(f"seek {self.alias} to start")
            self.started = self.paused = False

    def seek_start(self):
        if self.opened:
            mci(f"seek {self.alias} to start")

    def mode(self):
        return mci(f"status {self.alias} mode")[1] if self.opened else ""

    def ended(self):
        return (self.opened and self.started and not self.paused
                and time.time() - self.t0 > 0.6 and self.mode() == "stopped")

    def _status(self, what):
        try:
            err, text = mci(f"status {self.alias} {what}")
            return 0 if err else int(text)
        except Exception:
            return 0

    def position(self):
        return self._status("position") if self.opened else 0

    def length(self):
        return self._status("length") if self.opened else 0

    def close(self):
        if self.opened:
            mci(f"stop {self.alias}")
            mci(f"close {self.alias}")
            self.opened = False


class FFMediaPlayer:
    """Fallback player (FFmpeg through the ffpyplayer package). Used when Windows' built-in
    MCI player cannot open a file, for example HEVC/H.265, AV1 or other unusual codecs.
    It has the same methods as MediaPlayer."""

    def __init__(self, path, kind, widget=None, box=(0, 0)):
        self.path, self.kind, self.widget, self.box = str(path), kind, widget, box
        self.alias = "ffplayer"
        self.opened = self.started = self.paused = False
        self.t0 = 0.0
        self.volume, self.muted = 100, False
        self.error = ""
        self.p = None
        self.label = None
        self._photo = None
        self._eof = False
        self._dur_ms = 0
        self._pts = 0.0
        self._job = None
        self._born = 0.0

    def _ready(self):
        """ffpyplayer can crash if its clock or metadata are read right after opening,
        so wait half a second before asking for position or length."""
        return self.opened and self.p is not None and time.time() - self._born > 0.5

    def open(self):
        try:
            from ffpyplayer.player import MediaPlayer as FFP
        except Exception as e:
            self.error = f"FFmpeg player is not installed ({e}). Run: python -m pip install ffpyplayer"
            return False
        try:
            opts = {"paused": True, "sync": "audio"}
            if self.kind == "video":
                opts["out_fmt"] = "rgb24"
            else:
                opts["vn"] = True
            self.p = FFP(self.path, ff_opts=opts)
        except Exception as e:
            self.error = f"FFmpeg could not open this file: {e}"
            return False
        # ffpyplayer opens files in the background and does not raise for bad files, so wait
        # until it reports a duration to be sure the file is really readable.
        time.sleep(0.5)  # reading metadata sooner than this can crash ffpyplayer
        meta, deadline = {}, time.time() + 2.5
        while time.time() < deadline:
            try:
                meta = self.p.get_metadata() or {}
            except Exception:
                meta = {}
            if meta.get("duration"):
                break
            time.sleep(0.1)
        if not meta.get("duration"):
            try:
                self.p.close_player()
            except Exception:
                pass
            self.p = None
            self.error = "FFmpeg could not read this file (it may be damaged or in an unsupported format)."
            return False
        self._dur_ms = int(float(meta["duration"]) * 1000)
        if self.kind == "video" and self.widget is not None:
            self.label = tk.Label(self.widget, bg="black", bd=0, highlightthickness=0, cursor="none")
            self.label.place(relx=0.5, rely=0.5, anchor="center")
        self.opened = True
        self._born = time.time() - 1.0  # already waited above
        self.apply_audio()
        self._tick()
        return True

    # ---- playback loop (runs on the Tk thread) ----
    def _tick(self):
        if not self.opened or self.p is None:
            return
        delay = 30
        try:
            frame, val = self.p.get_frame()
            if val == "eof":
                self._eof = True
            elif frame is not None and not isinstance(val, str):
                img, t = frame
                self._pts = float(t)
                wait = max(0.0, float(val))
                if self.label is not None:
                    self.widget.after(int(wait * 1000), self._draw, img)
                delay = int(wait * 1000) + 1
            elif self.kind != "video" and self._ready():
                self._pts = float(self.p.get_pts() or 0)
        except Exception as e:
            print("FFmpeg player:", e)
        # audio files never report end of file, so compare position with length
        if self.started and not self.paused and not self._eof:
            dur = self.length()
            if dur and self.kind != "video" and self._pts * 1000 >= dur - 100:
                self._eof = True
        if self.widget is not None:
            self._job = self.widget.after(max(1, delay), self._tick)

    def _draw(self, img):
        if not self.opened or self.label is None:
            return
        try:
            w, h = img.get_size()
            pic = Image.frombytes("RGB", (w, h), bytes(img.to_bytearray()[0]))
            bw, bh = self.box
            if bw > 0 and bh > 0:
                scale = min(bw / w, bh / h)
                if abs(scale - 1.0) > 0.01:
                    resample = getattr(Image, "Resampling", Image).BILINEAR
                    pic = pic.resize((max(1, int(w * scale)), max(1, int(h * scale))), resample)
            self._photo = ImageTk.PhotoImage(pic)
            self.label.config(image=self._photo)
        except Exception as e:
            print("FFmpeg draw:", e)

    # ---- same interface as MediaPlayer ----
    def set_volume(self, percent, muted):
        self.volume, self.muted = int(percent), bool(muted)
        self.apply_audio()

    def apply_audio(self):
        if self.opened and self.p is not None:
            try:
                self.p.set_volume(0.0 if self.muted else max(0, min(1, self.volume / 100.0)))
            except Exception:
                pass

    def play(self):
        if not self.opened:
            return
        self._eof = False
        self.p.set_pause(False)
        self.started, self.paused, self.t0 = True, False, time.time()

    def pause(self):
        if self.opened and self.started and not self.paused:
            self.p.set_pause(True)
            self.paused = True

    def resume(self):
        if self.opened and self.paused:
            self.p.set_pause(False)
            self.paused = False

    def seek_start(self):
        if self.opened:
            try:
                self.p.seek(0, relative=False)
            except Exception as e:
                print("FFmpeg seek:", e)
            self._pts, self._eof = 0.0, False

    def restart(self):
        if self.opened:
            self.seek_start()
            self.play()

    def rewind_and_stop(self):
        if self.opened:
            self.p.set_pause(True)
            self.seek_start()
            self.started = self.paused = False

    def mode(self):
        if not self.opened:
            return ""
        return "stopped" if self._eof else ("paused" if self.paused else "playing")

    def ended(self):
        return self.opened and self.started and not self.paused and self._eof

    def position(self):
        if not self._ready():
            return 0
        try:
            return int(float(self.p.get_pts() or 0) * 1000) if self.started else int(self._pts * 1000)
        except Exception:
            return 0

    def length(self):
        if not self._ready():
            return self._dur_ms
        if not self._dur_ms:
            try:
                d = (self.p.get_metadata() or {}).get("duration")
                self._dur_ms = int(float(d) * 1000) if d else 0
            except Exception:
                self._dur_ms = 0
        return self._dur_ms

    def close(self):
        if self.opened:
            self.opened = False
            try:
                if self._job and self.widget is not None:
                    self.widget.after_cancel(self._job)
            except Exception:
                pass
            try:
                self.p.close_player()
            except Exception:
                pass
            self.p = None


class DisplayWindow:
    """A borderless window that covers exactly one monitor."""

    def __init__(self, app, mon, mode, arg=None):
        self.app, self.mon, self.mode, self.arg = app, mon, mode, arg
        self.last = None
        self.photo = None
        self.player = None
        self.media_error = ""
        w = self.win = tk.Toplevel(app.root)
        w.configure(bg="black", cursor="none")
        w.overrideredirect(True)
        geo = f"{mon.w}x{mon.h}{mon.left:+d}{mon.top:+d}"
        w.geometry(geo)
        w.attributes("-topmost", True)
        w.update_idletasks()
        w.geometry(geo)
        self.label = tk.Label(w, bg="black", fg="white", bd=0)
        if mode in ("mirror", "media"):
            self.label.place(x=0, y=0, relwidth=1, relheight=1)
        else:
            self.label.place(relx=0.5, rely=0.5, anchor="center")
        self.measure = tkfont.Font(family=DIGITS_FONT, size=-100)
        w.bind("<Escape>", lambda e: app.close_display(mon.idx))
        w.focus_force()
        if mode == "media":
            self.setup_media()
        self.update()

    # ----- media -----
    def setup_media(self):
        path, kind = self.arg
        name = os.path.basename(path)
        if kind == "image":
            try:
                img = Image.open(path).convert("RGB")
                scale = min(self.mon.w / img.width, self.mon.h / img.height)
                img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), RESAMPLE)
                self.photo = ImageTk.PhotoImage(img)
                self.label.config(image=self.photo)
            except Exception as e:
                self.media_error = str(e)
            return
        video_hwnd = None
        frame = None
        if kind == "video":
            frame = tk.Frame(self.win, bg="black", cursor="none")
            frame.place(x=0, y=0, relwidth=1, relheight=1)
            self.win.update_idletasks()
            video_hwnd = frame.winfo_id()
        else:
            self.label.config(text=f"♪\n{name}", font=(UI_FONT, -max(30, self.mon.h // 14)), justify="center")
        self.player = MediaPlayer(path, kind, video_hwnd, (self.mon.w, self.mon.h))
        if not self.player.open():
            windows_error = self.player.error
            # Windows' built-in player could not open it: try FFmpeg (plays almost any codec)
            fallback = FFMediaPlayer(path, kind, frame if frame is not None else self.label, (self.mon.w, self.mon.h))
            if fallback.open():
                self.player = fallback
            else:
                self.media_error = f"Windows player: {windows_error}\n{fallback.error}"
                self.player = None

    @property
    def title(self):
        if self.mode == "media":
            return f"Media: {os.path.basename(self.arg[0])}"
        return {"timer": "Timer", "black": "Black screen", "message": "Message",
                "identify": "Display number", "mirror": f"Copy of display {self.arg}"}[self.mode]

    def exists(self):
        try:
            return bool(self.win.winfo_exists())
        except Exception:
            return False

    def is_fullscreen(self):
        try:
            self.win.update_idletasks()
            m = self.mon
            return (abs(self.win.winfo_rootx() - m.left) <= 2 and abs(self.win.winfo_rooty() - m.top) <= 2
                    and abs(self.win.winfo_width() - m.w) <= 2 and abs(self.win.winfo_height() - m.h) <= 2)
        except Exception:
            return False

    def fit_digits(self, text):
        self.measure.config(size=-100)
        tw = max(1, self.measure.measure(text))
        th = max(1, self.measure.metrics("linespace"))
        scale = min(self.mon.w * 0.95 / tw, self.mon.h * 0.85 / th)
        return max(10, int(100 * scale))

    def set_text(self, text, digits=True):
        color = BAD if self.mode == "timer" and self.app.done else "white"
        if text == self.last:
            self.label.config(fg=color)
            return
        self.last = text
        if not text:
            self.label.config(text="")
            return
        if digits:
            self.label.config(text=text, fg=color, font=(DIGITS_FONT, -self.fit_digits(text)), wraplength=0)
        else:
            size = int(max(40, min(self.mon.h * 0.25, self.mon.w * 0.92 / (0.55 * max(1, len(text))))))
            self.label.config(text=text, font=(UI_FONT, -size, "bold"), wraplength=int(self.mon.w * 0.92),
                              justify="center")

    def update(self):
        if self.mode == "timer":
            flash_off = self.app.done and int(time.time() * 2) % 2 == 1
            self.set_text("" if flash_off else self.app.timer_text())
        elif self.mode == "message":
            self.set_text(self.arg, digits=False)
        elif self.mode == "identify":
            self.set_text(str(self.mon.idx))
        elif self.mode == "media":
            if self.media_error:
                self.label.config(text=f"Could not play this file:\n{self.media_error}", fg="white",
                                  font=(UI_FONT, -max(24, self.mon.h // 24)), wraplength=int(self.mon.w * 0.9))
        else:
            self.set_text("")

    def set_image(self, img):
        self.photo = ImageTk.PhotoImage(img)
        self.label.config(image=self.photo)

    def close(self):
        if self.player:
            self.player.close()
            self.player = None
        try:
            self.win.destroy()
        except Exception:
            pass


class SlideExporter(threading.Thread):
    """Exports slide images in the background, using its own read-only PowerPoint
    instance, so the Display Control window never freezes while previews are built."""

    def __init__(self, path, folder, count):
        super().__init__(daemon=True)
        self.path, self.folder, self.count = path, folder, count
        self.results = queue.Queue()
        self.want = []
        self.lock = threading.Lock()
        self.stop_flag = threading.Event()
        self.wake = threading.Event()

    def hi_path(self, n):
        return os.path.join(self.folder, f"slide_{n}.jpg")

    def thumb_path(self, n):
        return os.path.join(self.folder, f"thumb_{n}.jpg")

    def set_want(self, numbers):
        with self.lock:
            self.want = list(numbers)
        self.wake.set()

    def stop(self):
        self.stop_flag.set()
        self.wake.set()

    @staticmethod
    def _export(slide, out, w, h):
        err = None
        for attempt in range(4):
            try:
                slide.Export(out, "JPG", w, h)
                return None
            except Exception as e:  # PowerPoint may be busy: wait and retry
                err = e
                time.sleep(0.25 * (attempt + 1))
        return str(err)

    def run(self):
        pythoncom = app = pres = None
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            app = win32com.client.DispatchEx("PowerPoint.Application")
            pres = app.Presentations.Open(FileName=self.path, ReadOnly=True, Untitled=False, WithWindow=False)
            next_thumb, failed = 1, set()
            while not self.stop_flag.is_set():
                with self.lock:
                    want = list(self.want)
                target = next((n for n in want if 1 <= n <= self.count and n not in failed
                               and not os.path.exists(self.hi_path(n))), None)
                if target:
                    err = self._export(pres.Slides(target), self.hi_path(target), 1024, 576)
                    if err:
                        failed.add(target)
                    self.results.put(("hi", target, err))
                    continue
                if next_thumb <= self.count:
                    n = next_thumb
                    next_thumb += 1
                    self.results.put(("thumb", n, self._export(pres.Slides(n), self.thumb_path(n), 320, 180)))
                    time.sleep(0.03)
                    continue
                self.wake.wait(0.25)
                self.wake.clear()
        except Exception as e:
            self.results.put(("error", 0, str(e)))
        finally:
            for fn in (lambda: pres.Close(), lambda: app.Quit(), lambda: pythoncom.CoUninitialize()):
                try:
                    fn()
                except Exception:
                    pass


class PptController(threading.Thread):
    """Owns the PowerPoint slide show. ALL PowerPoint calls happen on this thread, so the
    Display Control window never waits for PowerPoint (which is what caused the freezes)."""

    def __init__(self, path, mon, mon_name, loop):
        super().__init__(daemon=True)
        self.path, self.mon, self.mon_name, self.loop = path, mon, mon_name, loop  # mon = (idx, left, top, w, h)
        self.cmds = queue.Queue()
        self.events = queue.Queue()
        self.count = 0

    @staticmethod
    def _com(fn, tries=4):
        """Run a COM call, retrying briefly when PowerPoint says it is busy."""
        err = None
        for attempt in range(tries):
            try:
                return fn()
            except Exception as e:
                err = e
                time.sleep(0.15 * (attempt + 1))
        raise err

    def _index(self, show):
        try:
            view = show.View
            try:
                if int(view.State) == 5:  # ppSlideShowDone
                    return None
            except Exception:
                pass
            return int(view.Slide.SlideIndex)
        except Exception:
            return None

    def _position(self, show, pres, wait=5.0):
        """Place the slide show window exactly on the chosen display and keep it above the
        Display Control windows (which are topmost). Waits until PowerPoint has created it."""
        try:
            import win32gui
            import win32con
        except Exception as e:
            print("Could not import win32gui:", e)
            return
        _, left, top, w, h = self.mon
        target = os.path.splitext(os.path.basename(self.path))[0].lower()
        deadline = time.time() + wait
        hwnd = 0
        while time.time() < deadline and not hwnd:
            try:
                hwnd = int(show.HWND)
            except Exception:
                hwnd = 0
            if not hwnd:
                matches = []

                def visit(candidate, _):
                    try:
                        if win32gui.IsWindowVisible(candidate) and target and \
                                "slide show" in win32gui.GetWindowText(candidate).lower() and \
                                target in win32gui.GetWindowText(candidate).lower():
                            matches.append(candidate)
                    except Exception:
                        pass
                try:
                    win32gui.EnumWindows(visit, None)
                except Exception:
                    pass
                if matches:
                    hwnd = matches[0]
            if not hwnd:
                time.sleep(0.2)
        if not hwnd:
            print("Could not find the PowerPoint slide show window")
            return
        try:
            for _ in range(3):  # PowerPoint sometimes re-places the window right after it opens
                win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, int(left), int(top), int(w), int(h),
                                      win32con.SWP_SHOWWINDOW)
                time.sleep(0.25)
        except Exception as e:
            print("Could not move PowerPoint slideshow:", e)

    def _handle(self, cmd, show):
        try:
            kind = cmd[0]
            if kind == "next":
                idx = self._index(show)
                if idx is None:
                    return
                if idx >= self.count:
                    # Let remaining animation clicks run, but never step past the last slide:
                    # PowerPoint would close the show and show a black screen.
                    try:
                        more = int(show.View.GetClickIndex()) < int(show.View.GetClickCount())
                    except Exception:
                        more = False
                    if not more:
                        if self.loop:
                            self._com(lambda: show.View.GotoSlide(1))
                        else:
                            self.events.put(("note", "Last slide – press End show when you are finished"))
                        return
                self._com(lambda: show.View.Next())
            elif kind == "prev":
                self._com(lambda: show.View.Previous())
            elif kind == "goto":
                n = max(1, min(self.count, int(cmd[1])))
                self._com(lambda: show.View.GotoSlide(n))
        except Exception as e:
            self.events.put(("note", f"PowerPoint: {e}"[:110]))

    def run(self):
        stage = "connecting to Microsoft PowerPoint"
        pythoncom = app = pres = show = None
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            app = win32com.client.DispatchEx("PowerPoint.Application")
            app.Visible = True
            stage = "opening the presentation"
            pres = app.Presentations.Open(FileName=self.path, ReadOnly=True, Untitled=False, WithWindow=False)
            stage = f"starting the slide show on {self.mon_name}"
            st = pres.SlideShowSettings
            for attr, value in (("ShowPresenterView", False), ("ShowType", 1),
                                ("LoopUntilStopped", -1 if self.loop else 0)):
                try:
                    setattr(st, attr, value)
                except Exception as e:
                    print(f"Could not set {attr}:", e)
            show = st.Run()
            self._position(show, pres)
            self.count = int(pres.Slides.Count)
            self.events.put(("started", self.count))
            last, fail, ended = None, 0, False
            while True:
                try:
                    cmd = self.cmds.get(timeout=0.4)
                except queue.Empty:
                    cmd = None
                if cmd:
                    if cmd[0] == "end":
                        break
                    self._handle(cmd, show)
                idx = self._index(show)
                if idx is None:
                    fail += 1
                    if fail >= 3 and not ended:
                        ended = True
                        self.events.put(("state", 0, True))
                else:
                    fail, ended = 0, False
                    if idx != last:
                        last = idx
                        self.events.put(("state", idx, False))
        except ImportError:
            self.events.put(("start_error", "PowerPoint support missing",
                             "PowerPoint control needs Microsoft PowerPoint and pywin32. Run start.bat again, "
                             "or install pywin32 with: python -m pip install pywin32"))
        except Exception as e:
            self.events.put(("start_error", stage, str(e)))
        finally:
            for fn in (lambda: show.View.Exit(), lambda: pres.Close(), lambda: app.Quit(),
                       lambda: pythoncom.CoUninitialize()):
                try:
                    fn()
                except Exception:
                    pass
            self.events.put(("closed",))


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Display Control")
        self.root.configure(bg=BG)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{min(1100, sw - 80)}x{min(780, sh - 120)}+40+30")
        self.root.minsize(420, 320)
        self.settings = Settings(SETTINGS_FILE)
        self.sct = (getattr(mss, "MSS", None) or mss.mss)()
        self.mons = [Mon(i + 1, m) for i, m in enumerate(self.sct.monitors[1:])]
        self.names_file = NAMES_FILE
        try:
            self.display_names = json.loads(self.names_file.read_text(encoding="utf-8"))
        except Exception:
            self.display_names = {}
        self.windows = {}
        self.ppt_ctl = self.ppt_remote = None
        self._gal_region = None
        self._drawing = False
        self._gal_job = None
        self.ppt_mon = None
        self.ppt_token = 0
        self.exporter = None
        self.exporter_failed = False
        self.ppt_path = ""
        self.ppt_hi_ready = set()
        self.ppt_loaded = 0
        self.ppt_count = 0
        self.ppt_last_idx = 0
        self.ppt_fail = 0
        self.ppt_ended = False
        self.ppt_cur_src = self.ppt_next_src = None
        self.ppt_cur_photo = self.ppt_next_photo = None
        self.slide_cache = OrderedDict()
        self.ppt_thumbs = []
        self.thumb_photos = {}
        self.temp = []
        self.panels = {}
        self.dialog = None
        self.wheel_targets = {}
        self.cols, self.pw = 3, 280
        self.layout_key = None
        self.page_width = 1000
        self._relayout_job = None
        self.total = self.remaining = 300
        self.running = self.done = False
        self.end_at = 0.0
        self.sound = tk.BooleanVar(value=self.settings.get("timer_sound"))
        self.hv, self.mv, self.sv = tk.StringVar(value="0"), tk.StringVar(value="5"), tk.StringVar(value="0")
        self.media_loop_var = tk.BooleanVar(value=self.settings.get("media_loop"))
        self.media_mute_var = tk.BooleanVar(value=self.settings.get("media_muted"))
        self.media_vol_var = tk.IntVar(value=self.settings.get("media_volume"))
        self.build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.bind("<space>", lambda e: self.hotkey(self.toggle))
        self.root.bind("<Key-r>", lambda e: self.hotkey(self.reset))
        self.root.bind_all("<MouseWheel>", self.on_wheel)
        self.tick()
        self.timer_loop()
        self.media_loop()

    # ---------- shared helpers ----------
    def on_wheel(self, e):
        try:
            target = self.wheel_targets.get(str(e.widget.winfo_toplevel()))
        except Exception:
            return
        if target:
            steps = -int(e.delta / 120) * 3 if e.delta else 0
            target(steps)

    def btn(self, parent, text, cmd, big=False, primary=False, small=False):
        bg, fg = (FG, "#000000") if primary else ("#2a2a2a", FG)
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=ACCENT,
                         activeforeground="#000000", relief="flat", bd=0, cursor="hand2",
                         font=(UI_FONT, 20 if big else 10, "bold" if big else "normal"),
                         padx=8 if small else 14, pady=18 if big else 6)

    # ---------- main window ----------
    def build_ui(self):
        r = self.root
        self.page = ScrollFrame(r, on_width=self.on_page_width)
        self.page.pack(fill="both", expand=True)
        self.wheel_targets[str(r)] = self.page.scroll
        c = self.page.inner

        top = tk.Frame(c, bg=BG)
        top.pack(fill="x", padx=12, pady=(12, 4))
        tk.Label(top, text="Display Control", font=(UI_FONT, 18, "bold"), bg=BG, fg=FG).pack(side="left")
        self.mouse_lbl = tk.Label(top, text="", bg=BG, fg=ACCENT, font=(UI_FONT, 12))
        self.mouse_lbl.pack(side="left", padx=20)
        bar = tk.Frame(c, bg=BG)
        bar.pack(fill="x", padx=12, pady=(0, 4))
        self.btn(bar, "⚙ Settings", self.open_settings, small=True).pack(side="left")
        self.btn(bar, "Identify displays", self.identify, small=True).pack(side="left", padx=6)
        self.btn(bar, "Refresh displays", self.refresh, small=True).pack(side="left")
        self.btn(bar, "Close all", self.close_all, small=True).pack(side="left", padx=6)
        self.bar_status = tk.Label(bar, text="", bg=BG, fg=ACCENT, font=(UI_FONT, 10))
        self.bar_status.pack(side="left", padx=10)

        self.panels_frame = tk.Frame(c, bg=BG)
        self.panels_frame.pack(fill="x", padx=6)
        self.build_panels()

        box = tk.Frame(c, bg=CARD)
        box.pack(fill="x", padx=12, pady=12)
        tk.Label(box, text="Timer", bg=CARD, fg=FG, font=(UI_FONT, 12, "bold")).pack(anchor="w", padx=10, pady=(8, 0))
        self.digits = tk.Label(box, text=fmt(self.remaining), bg="black", fg="white", font=(DIGITS_FONT, 54))
        self.digits.pack(fill="x", padx=10, pady=8)
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", padx=10)
        self.play_btn = self.btn(row, "Start", self.toggle, big=True, primary=True)
        self.play_btn.pack(side="left", expand=True, fill="x", padx=(0, 6))
        self.btn(row, "Reset", self.reset, big=True).pack(side="left", expand=True, fill="x", padx=(6, 0))
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", padx=10, pady=(10, 4))
        for label, var, hi in (("Hours", self.hv, 99), ("Minutes", self.mv, 59), ("Seconds", self.sv, 59)):
            tk.Label(row, text=label, bg=CARD, fg=MUTED).pack(side="left", padx=(0, 4))
            sb = tk.Spinbox(row, from_=0, to=hi, width=3, textvariable=var, font=(UI_FONT, 16), bg="#000000",
                            fg="white", insertbackground="white", buttonbackground="#2a2a2a",
                            command=self.apply_inputs)
            sb.pack(side="left", padx=(0, 14))
            sb.bind("<KeyRelease>", lambda e: self.apply_inputs())
        tk.Checkbutton(row, text="Sound", variable=self.sound, bg=CARD, fg=FG, selectcolor="#000000",
                       activebackground=CARD, activeforeground=FG,
                       command=self.sound_toggled).pack(side="right")
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", padx=10, pady=(0, 10))
        for label, sec in (("1 min", 60), ("5 min", 300), ("10 min", 600), ("25 min", 1500), ("1 hour", 3600)):
            self.btn(row, label, lambda s=sec: self.set_time(s), small=True).pack(side="left", padx=(0, 6))

        self.build_media_card(c)
        tk.Label(c, text="Space starts or pauses, R resets. Press Esc inside a display window to close it.",
                 bg=BG, fg=MUTED, font=(UI_FONT, 10), wraplength=600).pack(pady=(0, 10))

    def on_page_width(self, width):
        self.page_width = width
        if self._relayout_job:
            self.root.after_cancel(self._relayout_job)
        self._relayout_job = self.root.after(100, self.relayout)

    def relayout(self):
        self._relayout_job = None
        width = max(300, self.page_width - 24)
        cols = max(1, min(max(1, len(self.mons)), width // 340))
        pw = max(180, min(460, width // cols - 44)) // 20 * 20
        size = max(36, min(130, int(self.page_width / 7)))
        self.digits.config(font=(DIGITS_FONT, -size))
        if (cols, pw) != self.layout_key:
            self.layout_key = (cols, pw)
            self.cols, self.pw = cols, pw
            self.build_panels()

    def build_panels(self):
        for w in self.panels_frame.winfo_children():
            w.destroy()
        for c in range(8):
            self.panels_frame.grid_columnconfigure(c, weight=0, uniform="")
        self.panels = {}
        if len(self.mons) < 2:
            tk.Label(self.panels_frame, bg=BG, fg=BAD, font=(UI_FONT, 11), wraplength=max(200, self.page_width - 60),
                     justify="left",
                     text="Only one display was found. In Windows, press Win+P and choose Extend, then click Refresh displays."
                     ).grid(row=0, column=0, columnspan=max(1, self.cols), padx=8, pady=4, sticky="w")
        cols = max(1, self.cols)
        for c in range(cols):
            self.panels_frame.grid_columnconfigure(c, weight=1, uniform="panel")
        pw = self.pw
        for n, m in enumerate(self.mons):
            f = tk.Frame(self.panels_frame, bg=CARD, highlightthickness=2, highlightbackground="#444444")
            f.grid(row=1 + n // cols, column=n % cols, padx=6, pady=6, sticky="nsew")
            head = f"{self.display_name(m)}   {m.w}×{m.h}" + ("   (main)" if m.is_main else "")
            tk.Label(f, text=head, bg=CARD, fg=FG, font=(UI_FONT, 11, "bold"), anchor="w").pack(fill="x", padx=8, pady=(8, 0))
            ph = max(60, int(pw * m.h / m.w))
            cv = tk.Canvas(f, width=pw, height=ph, bg="black", highlightthickness=0)
            cv.pack(padx=8, pady=6)
            item = cv.create_image(0, 0, anchor="nw")
            note = cv.create_text(pw // 2, ph // 2, fill="white", font=(UI_FONT, 10), text="", justify="center")
            status = tk.Label(f, text="Nothing shown", bg=CARD, fg=MUTED, font=(UI_FONT, 10), anchor="w",
                              wraplength=pw)
            status.pack(fill="x", padx=8)
            r1 = tk.Frame(f, bg=CARD)
            r1.pack(fill="x", padx=8, pady=(6, 2))
            for text, cmd in (("Timer", lambda m=m: self.show(m, "timer")),
                              ("Black", lambda m=m: self.show(m, "black")),
                              ("Message", lambda m=m: self.show(m, "message")),
                              ("PowerPoint", lambda m=m: self.show_powerpoint(m)),
                              ("Media", lambda m=m: self.show_media(m))):
                self.btn(r1, text, cmd, small=True).pack(side="left", padx=(0, 4), fill="x", expand=True)
            r2 = tk.Frame(f, bg=CARD)
            r2.pack(fill="x", padx=8, pady=(2, 8))
            mb = tk.Menubutton(r2, text="Copy of ▾", bg="#2a2a2a", fg=FG, activebackground=ACCENT,
                               activeforeground="#000000", relief="flat", font=(UI_FONT, 10), padx=8, pady=6)
            menu = tk.Menu(mb, tearoff=0)
            for s in self.mons:
                if s.idx != m.idx:
                    menu.add_command(label=self.display_name(s), command=lambda s=s, m=m: self.show(m, "mirror", s.idx))
            mb["menu"] = menu
            mb.pack(side="left", padx=(0, 4), fill="x", expand=True)
            for text, cmd in (("Duplicate to…", lambda m=m: self.duplicate_to_multiple(m)),
                              ("Rename", lambda m=m: self.rename_display(m)),
                              ("Close", lambda m=m: self.close_display(m.idx))):
                self.btn(r2, text, cmd, small=True).pack(side="left", padx=4, fill="x", expand=True)
            self.panels[m.idx] = dict(frame=f, canvas=cv, item=item, note=note, status=status, photo=None, pw=pw, ph=ph)

    # ---------- display labels ----------
    def display_name(self, mon):
        return self.display_names.get(str(mon.idx), f"Display {mon.idx}")

    def rename_display(self, mon):
        current = self.display_name(mon)
        new_name = simpledialog.askstring(
            "Rename display", f"Enter a label for Display {mon.idx}:",
            initialvalue=current, parent=self.root
        )
        if new_name is None:
            return
        new_name = new_name.strip()
        if not new_name:
            messagebox.showinfo("Rename display", "The display label cannot be empty.")
            return
        self.display_names[str(mon.idx)] = new_name
        try:
            self.names_file.write_text(json.dumps(self.display_names, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            messagebox.showwarning("Display label", f"Label changed for this session, but could not be saved:\n{e}")
        self.build_panels()

    # ---------- file pickers that follow the Settings ----------
    def pick_file(self, title, kinds, folder_key, last_key):
        s = self.settings
        folder = ""
        candidates = [s.get(last_key)] if s.get("remember_last_folder") else []
        candidates.append(s.get(folder_key))
        for c in candidates:
            if c and os.path.isdir(c):
                folder = c
                break
        # "All files" is listed first so it is the default view: the filtered views depend on the
        # Windows/Tk version and must never be able to hide a file the person is looking for.
        types = [("All files", ("*.*",)), ("All supported files", s.pattern_list(*kinds))]
        if len(kinds) > 1:
            types += [(FORMAT_LABELS[k], s.pattern_list(k)) for k in kinds]
        kwargs = dict(parent=self.root, title=title, filetypes=types)
        if folder:
            kwargs["initialdir"] = folder
        path = filedialog.askopenfilename(**kwargs)
        if not path:
            return None
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(path):
            messagebox.showerror("File not found", f"The selected file does not exist:\n{path}")
            return None
        kind = s.kind_of(path)
        if kind not in kinds:
            allowed = ", ".join(e for k in kinds for e in s.exts(k))
            if kinds == ("presentation",):
                if not messagebox.askyesno("Unsupported file type",
                                           f"This file type is not in your supported formats ({allowed}).\n\n"
                                           "Try to open it in PowerPoint anyway?", parent=self.root):
                    return None
            else:
                messagebox.showwarning("Unsupported file type",
                                       f"This file type is not in your supported formats.\n\nAllowed: {allowed}\n\n"
                                       "You can change the list in Settings.")
                return None
        if s.get("remember_last_folder"):
            s.set(last_key, os.path.dirname(path))
            s.save()
        return path

    # ---------- media ----------
    def show_media(self, mon):
        path = self.pick_file(f"Choose a file for {self.display_name(mon)}",
                              ("video", "audio", "image"), "media_folder", "last_media_dir")
        if not path:
            return
        kind = self.settings.kind_of(path)
        # One media item at a time: stop media on any other display first.
        for idx, w in list(self.windows.items()):
            if w.mode == "media" and idx != mon.idx:
                self.close_display(idx)
        self.show(mon, "media", (path, kind))
        w = self.windows.get(mon.idx)
        if not w or w.mode != "media":
            return
        if w.media_error:
            messagebox.showwarning(
                "Could not play file",
                f"{os.path.basename(path)}\n\n{w.media_error}\n\n"
                "Neither Windows' built-in player nor the FFmpeg player could open this file. "
                "Check that the file is not damaged, or convert it to .mp4 (H.264).")
            return
        if w.player:
            w.player.set_volume(self.media_vol_var.get(), self.media_mute_var.get())
            if self.settings.get("media_autoplay"):
                w.player.play()
            else:
                w.player.seek_start()

    def active_media(self):
        for w in self.windows.values():
            if w.mode == "media" and w.exists():
                return w
        return None

    def build_media_card(self, parent):
        box = tk.Frame(parent, bg=CARD)
        box.pack(fill="x", padx=12, pady=(0, 12))
        head = tk.Frame(box, bg=CARD)
        head.pack(fill="x", padx=10, pady=(8, 0))
        tk.Label(head, text="Media", bg=CARD, fg=FG, font=(UI_FONT, 12, "bold")).pack(side="left")
        self.media_status = tk.Label(head, text="Nothing playing – use the Media button on a display.",
                                     bg=CARD, fg=MUTED, anchor="w", justify="left", font=(UI_FONT, 10))
        self.media_status.pack(side="left", padx=12, fill="x", expand=True)
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", padx=10, pady=8)
        self.media_play_btn = self.btn(row, "Play", self.media_toggle, primary=True)
        self.media_play_btn.pack(side="left", padx=(0, 6))
        self.btn(row, "Restart", self.media_restart).pack(side="left", padx=6)
        self.btn(row, "Stop", self.media_stop).pack(side="left", padx=6)
        self.media_pos = tk.Label(row, text="", bg=CARD, fg=ACCENT, font=(UI_FONT, 11))
        self.media_pos.pack(side="left", padx=14)
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", padx=10, pady=(0, 10))
        for text, var in (("Loop", self.media_loop_var), ("Mute", self.media_mute_var)):
            tk.Checkbutton(row, text=text, variable=var, bg=CARD, fg=FG, selectcolor="#000000",
                           activebackground=CARD, activeforeground=FG,
                           command=self.media_options_changed).pack(side="left", padx=(0, 10))
        tk.Label(row, text="Volume", bg=CARD, fg=MUTED).pack(side="left", padx=(6, 4))
        scale = tk.Scale(row, from_=0, to=100, orient="horizontal", variable=self.media_vol_var, length=150,
                         showvalue=True, bg=CARD, fg=FG, troughcolor="#000000", highlightthickness=0,
                         activebackground=ACCENT, command=lambda v: self.media_volume_live())
        scale.pack(side="left")
        scale.bind("<ButtonRelease-1>", lambda e: self.media_options_changed())

    def media_volume_live(self):
        w = self.active_media()
        if w and w.player:
            w.player.set_volume(self.media_vol_var.get(), self.media_mute_var.get())

    def media_options_changed(self):
        self.settings.set("media_loop", bool(self.media_loop_var.get()))
        self.settings.set("media_muted", bool(self.media_mute_var.get()))
        self.settings.set("media_volume", int(self.media_vol_var.get()))
        self.settings.save()
        self.media_volume_live()

    def media_toggle(self):
        w = self.active_media()
        if not w or not w.player:
            return
        p = w.player
        if not p.started or p.ended():
            p.restart() if p.started else p.play()
        elif p.paused:
            p.resume()
        else:
            p.pause()

    def media_restart(self):
        w = self.active_media()
        if w and w.player:
            w.player.restart()

    def media_stop(self):
        w = self.active_media()
        if w and w.player:
            w.player.rewind_and_stop()

    def media_loop(self):
        try:
            w = self.active_media()
            if not w:
                self.media_status.config(text="Nothing playing – use the Media button on a display.", fg=MUTED)
                self.media_pos.config(text="")
                self.media_play_btn.config(text="Play")
            elif not w.player:
                what = "Showing image" if w.arg[1] == "image" else "Could not play"
                self.media_status.config(text=f"{what}: {os.path.basename(w.arg[0])} on {self.display_name(w.mon)}",
                                         fg=MUTED if w.arg[1] == "image" else BAD)
                self.media_pos.config(text="")
                self.media_play_btn.config(text="Play")
            else:
                p = w.player
                if p.ended():
                    if self.media_loop_var.get():
                        p.restart()
                    else:
                        p.rewind_and_stop()
                if not p.started:
                    state, label = "Ready", "Play"
                elif p.paused:
                    state, label = "Paused", "Resume"
                else:
                    state, label = "Playing", "Pause"
                self.media_status.config(
                    text=f"{state}: {os.path.basename(p.path)} on {self.display_name(w.mon)}", fg=GOOD if state == "Playing" else MUTED)
                self.media_play_btn.config(text=label)
                self.media_pos.config(text=f"{fmt_ms(p.position())} / {fmt_ms(p.length())}")
        except Exception as e:
            print("media loop:", e)
        finally:
            self.root.after(300, self.media_loop)

    # ---------- PowerPoint ----------
    def show_powerpoint(self, mon):
        path = self.pick_file(f"Choose PowerPoint for {self.display_name(mon)}",
                              ("presentation",), "presentation_folder", "last_presentation_dir")
        if not path:
            return
        self.stop_ppt()
        self.close_display(mon.idx)  # a black screen / timer / media window would sit on top of the slide show
        self.ppt_path = path
        self.ppt_mon = mon
        token = self.ppt_token
        self.ppt_ctl = PptController(path, (mon.idx, mon.left, mon.top, mon.w, mon.h), self.display_name(mon),
                                     self.settings.get("ppt_loop"))
        self.ppt_ctl.start()
        self.bar_status.config(text="Starting PowerPoint…")
        self.root.after(80, lambda: self.pump_ppt(token))

    def stop_ppt(self):
        """Ask the controller thread to end the show and close PowerPoint (in the background)."""
        self.ppt_token += 1
        self.stop_exporter()
        ctl, self.ppt_ctl = self.ppt_ctl, None
        if ctl is not None:
            ctl.cmds.put(("end",))
        self.bar_status.config(text="")
        if self.ppt_remote is not None:
            try:
                if self.ppt_remote.winfo_exists():
                    self.ppt_remote.withdraw()
            except tk.TclError:
                self.ppt_remote = None
        return ctl

    def ppt_cmd(self, *cmd):
        if self.ppt_ctl is not None:
            self.ppt_ctl.cmds.put(cmd)

    def pump_ppt(self, token):
        ctl = self.ppt_ctl
        if token != self.ppt_token or ctl is None:
            return
        try:
            for _ in range(20):
                try:
                    ev = ctl.events.get_nowait()
                except queue.Empty:
                    break
                kind = ev[0]
                if kind == "started":
                    self.bar_status.config(text="")
                    self.open_powerpoint_remote(ev[1])
                elif kind == "state":
                    self.apply_ppt_state(ev[1], ev[2])
                elif kind == "note":
                    self.ppt_flash(ev[1])
                elif kind == "start_error":
                    stage, err = ev[1], ev[2]
                    mon = self.ppt_mon
                    self.stop_ppt()
                    messagebox.showerror(
                        "Could not start PowerPoint",
                        f"Failed while {stage}.\n\nFile: {self.ppt_path}\n"
                        + (f"Display: {self.display_name(mon)} (Display {mon.idx})\n\n" if mon else "\n")
                        + f"Error: {err}\n\nCheck that Microsoft PowerPoint is installed and activated, "
                        "and that the presentation file can be opened normally.")
                    return
                elif kind == "closed":
                    return
        except Exception as e:
            print("pump_ppt:", e)
        if token == self.ppt_token and self.ppt_ctl is ctl:
            self.root.after(80, lambda: self.pump_ppt(token))

    def stop_exporter(self, wait=False):
        if self.exporter is not None:
            self.exporter.stop()
            if wait:
                self.exporter.join(3)
        self.exporter = None

    # ----- remote window -----
    def ppt_folder(self):
        return os.path.join(tempfile.gettempdir(), "DisplayControlPPT", str(self.ppt_token))

    def open_powerpoint_remote(self, count):
        token = self.ppt_token
        shutil.rmtree(os.path.join(tempfile.gettempdir(), "DisplayControlPPT"), ignore_errors=True)
        os.makedirs(self.ppt_folder(), exist_ok=True)
        if self.ppt_remote is not None:
            try:
                self.ppt_remote.destroy()
            except tk.TclError:
                pass
            self.ppt_remote = None
        self.slide_cache.clear()
        self.thumb_photos.clear()
        self.ppt_last_idx, self.ppt_fail, self.ppt_ended = 0, 0, False
        self.ppt_cur_src = self.ppt_next_src = None
        self.ppt_count = int(count)
        self.ppt_thumbs = [None] * self.ppt_count
        self.ppt_hi_ready, self.ppt_loaded, self.exporter_failed = set(), 0, False
        self.stop_exporter()
        self.exporter = SlideExporter(self.ppt_path, self.ppt_folder(), self.ppt_count)
        self.exporter.start()

        win = self.ppt_remote = tk.Toplevel(self.root)
        win.title("PowerPoint Remote – Display Control")
        win.configure(bg=BG)
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"{min(1180, int(sw * 0.85))}x{min(780, int(sh * 0.85))}+80+60")
        win.minsize(560, 380)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        self.wheel_targets[str(win)] = lambda steps: self.gallery_scroll(steps)

        top = tk.Frame(win, bg=CARD)
        top.pack(fill="x", padx=10, pady=10)
        tk.Label(top, text="POWERPOINT REMOTE", bg=CARD, fg=FG, font=(UI_FONT, 15, "bold")).pack(side="left", padx=8)
        self.ppt_position = tk.Label(top, text="Slide 1", bg=CARD, fg=ACCENT, font=(UI_FONT, 12, "bold"))
        self.ppt_position.pack(side="left", padx=12)
        self.ppt_note = tk.Label(top, text="", bg=CARD, fg=MUTED, font=(UI_FONT, 10))
        self.ppt_note.pack(side="left", padx=6)
        self.btn(top, "◀ Previous", self.ppt_previous).pack(side="right", padx=4)
        self.ppt_next_btn = self.btn(top, "Next ▶", self.ppt_next, primary=True)
        self.ppt_next_btn.pack(side="right", padx=4)
        self.btn(top, "End show", self.ppt_end).pack(side="right", padx=4)

        body = tk.PanedWindow(win, orient="horizontal", bg=BG, sashwidth=8, sashrelief="flat", opaqueresize=True)
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        left = tk.Frame(body, bg=CARD)
        tk.Label(left, text="CURRENT SLIDE", bg=CARD, fg=MUTED, font=(UI_FONT, 10, "bold")).pack(anchor="w", padx=10, pady=6)
        self.ppt_cur_canvas = tk.Canvas(left, bg="black", highlightthickness=0, width=1, height=1)
        self.ppt_cur_canvas.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        body.add(left, minsize=240, stretch="always")

        right = tk.Frame(body, bg=CARD)
        panes = tk.PanedWindow(right, orient="vertical", bg=CARD, sashwidth=8, sashrelief="flat", opaqueresize=True)
        panes.pack(fill="both", expand=True, padx=6, pady=6)
        next_frame = tk.Frame(panes, bg=CARD)
        tk.Label(next_frame, text="NEXT SLIDE", bg=CARD, fg=MUTED, font=(UI_FONT, 10, "bold")).pack(anchor="w", padx=8, pady=6)
        self.ppt_next_canvas = tk.Canvas(next_frame, bg="black", highlightthickness=0, width=1, height=1)
        self.ppt_next_canvas.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        panes.add(next_frame, minsize=100, height=190, stretch="never")

        gal = tk.Frame(panes, bg=CARD)
        head = tk.Frame(gal, bg=CARD)
        head.pack(fill="x", padx=8, pady=(8, 4))
        tk.Label(head, text="ALL SLIDES – CLICK TO JUMP", bg=CARD, fg=MUTED, font=(UI_FONT, 10, "bold")).pack(side="left")
        self.ppt_progress = tk.Label(head, text="", bg=CARD, fg=MUTED, font=(UI_FONT, 9))
        self.ppt_progress.pack(side="right")
        wrap = tk.Frame(gal, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.ppt_gallery = tk.Canvas(wrap, bg="#101010", highlightthickness=0, width=1, height=1,
                                     yscrollincrement=24, cursor="hand2")
        self.ppt_gal_bar = tk.Scrollbar(wrap, orient="vertical", command=self.gallery_yview)
        self.ppt_gallery.configure(yscrollcommand=self.gallery_scroll_set)
        self.ppt_gal_bar.pack(side="right", fill="y")
        self.ppt_gallery.pack(side="left", fill="both", expand=True)
        panes.add(gal, minsize=140, stretch="always")
        body.add(right, minsize=200, width=340, stretch="never")

        self._redraw_job = None
        self._gal_job = None
        self._gal_region = None
        for cv in (self.ppt_cur_canvas, self.ppt_next_canvas):
            cv.bind("<Configure>", lambda e: self.schedule_remote_redraw())
        self.ppt_gallery.bind("<Configure>", lambda e: self.schedule_gallery_draw())
        self.ppt_gallery.bind("<Button-1>", self.gallery_click)
        for key, fn in (("<Right>", self.ppt_next), ("<space>", self.ppt_next), ("<Next>", self.ppt_next),
                        ("<Left>", self.ppt_previous), ("<Prior>", self.ppt_previous),
                        ("<Home>", lambda: self.ppt_goto(1)), ("<End>", lambda: self.ppt_goto(self.ppt_count))):
            win.bind(key, lambda e, fn=fn: fn())
        win.bind("<Up>", lambda e: self.gallery_scroll(-3))
        win.bind("<Down>", lambda e: self.gallery_scroll(3))

        win.update_idletasks()
        self.root.after(50, lambda: self.pump_exporter(token))

    def remote_alive(self):
        try:
            return self.ppt_remote is not None and bool(self.ppt_remote.winfo_exists())
        except tk.TclError:
            return False

    # ----- slide images -----
    def load_image(self, path):
        im = Image.open(path)
        im.load()
        return im.convert("RGB")

    def get_slide(self, number):
        """Best image available right now for a slide; never blocks on PowerPoint."""
        if number in self.slide_cache:
            self.slide_cache.move_to_end(number)
            return self.slide_cache[number]
        if number in self.ppt_hi_ready:
            try:
                im = self.load_image(self.exporter_path(number))
                self.slide_cache[number] = im
                while len(self.slide_cache) > 16:
                    self.slide_cache.popitem(last=False)
                return im
            except Exception:
                pass
        thumb = self.ppt_thumbs[number - 1] if 0 < number <= len(self.ppt_thumbs) else None
        return thumb or None

    def exporter_path(self, number):
        return os.path.join(self.ppt_folder(), f"slide_{number}.jpg")

    def update_sources(self):
        idx, count = self.ppt_last_idx, self.ppt_count
        if self.exporter:
            self.exporter.set_want([idx, idx + 1])
        self.ppt_cur_src = self.get_slide(idx) if idx else None
        self.ppt_next_src = self.get_slide(idx + 1) if 0 < idx < count else None
        self.redraw_remote_images()

    def draw_fit(self, canvas, src, attr, empty_text=""):
        canvas.delete("all")
        cw, ch = canvas.winfo_width(), canvas.winfo_height()
        if cw < 4 or ch < 4:
            return
        if src is None:
            setattr(self, attr, None)
            canvas.create_text(cw // 2, ch // 2, text=empty_text or "Loading preview…", fill=MUTED,
                               font=(UI_FONT, 11))
            return
        scale = min(cw / src.width, ch / src.height)
        nw, nh = max(1, int(src.width * scale)), max(1, int(src.height * scale))
        photo = ImageTk.PhotoImage(src.resize((nw, nh), RESAMPLE))
        setattr(self, attr, photo)
        canvas.create_image(cw // 2, ch // 2, image=photo)

    def schedule_remote_redraw(self):
        if getattr(self, "_redraw_job", None):
            self.root.after_cancel(self._redraw_job)
        self._redraw_job = self.root.after(40, self.redraw_remote_images)

    def redraw_remote_images(self):
        self._redraw_job = None
        if not self.remote_alive():
            return
        self.draw_fit(self.ppt_cur_canvas, self.ppt_cur_src, "ppt_cur_photo")
        last = self.ppt_last_idx >= self.ppt_count > 0
        self.draw_fit(self.ppt_next_canvas, self.ppt_next_src, "ppt_next_photo",
                      "Last slide" if last else "")

    # ----- thumbnail gallery (one canvas, only visible rows are drawn) -----
    def gallery_metrics(self):
        w = max(1, self.ppt_gallery.winfo_width())
        tw = max(80, min(230, int(w * 0.5)))
        th = int(tw * 9 / 16)
        return w, tw, th, th + 12

    def pump_exporter(self, token):
        if token != self.ppt_token or not self.remote_alive() or self.exporter is None:
            return
        try:
            update = gal = False
            for _ in range(12):
                try:
                    kind, n, err = self.exporter.results.get_nowait()
                except queue.Empty:
                    break
                if kind == "error":
                    self.exporter_failed = True
                    self.ppt_note.config(text=f"Background previews unavailable: {err}"[:120], fg=BAD)
                    update = True
                elif kind == "thumb":
                    self.ppt_loaded += 1
                    gal = True
                    try:
                        if err:
                            raise RuntimeError(err)
                        self.ppt_thumbs[n - 1] = self.load_image(self.exporter.thumb_path(n))
                    except Exception:
                        self.ppt_thumbs[n - 1] = False
                    if n in (self.ppt_last_idx, self.ppt_last_idx + 1):
                        update = True
                elif kind == "hi" and not err:
                    self.ppt_hi_ready.add(n)
                    self.slide_cache.pop(n, None)
                    if n in (self.ppt_last_idx, self.ppt_last_idx + 1):
                        update = True
            if self.ppt_loaded < self.ppt_count and not self.exporter_failed:
                self.ppt_progress.config(text=f"Loading previews {self.ppt_loaded}/{self.ppt_count}")
            else:
                self.ppt_progress.config(text="")
            if update:
                self.update_sources()
            if gal:
                self.schedule_gallery_draw()
        except Exception as e:
            print("preview pump:", e)
        finally:
            self.root.after(60, lambda: self.pump_exporter(token))

    def schedule_gallery_draw(self):
        if getattr(self, "_gal_job", None) is None:
            self._gal_job = self.root.after_idle(self.draw_gallery)

    def set_gallery_region(self, w, total):
        region = (0, 0, int(w), int(total))
        if region != self._gal_region:
            self._gal_region = region
            self.ppt_gallery.configure(scrollregion=region)

    def draw_gallery(self):
        self._gal_job = None
        if not self.remote_alive():
            return
        self._drawing = True
        try:
            self._draw_gallery()
        finally:
            self._drawing = False

    def _draw_gallery(self):
        c = self.ppt_gallery
        w, tw, th, rh = self.gallery_metrics()
        count = self.ppt_count
        self.set_gallery_region(w, max(rh * count, 1))
        if len(self.thumb_photos) > 150:
            self.thumb_photos.clear()
        top = c.canvasy(0)
        bottom = top + c.winfo_height()
        first = max(1, int(top // rh) + 1)
        last = min(count, int(bottom // rh) + 1)
        c.delete("all")
        cur = self.ppt_last_idx
        for n in range(first, last + 1):
            y = (n - 1) * rh
            is_cur = n == cur
            c.create_rectangle(3, y + 2, w - 3, y + rh - 2, fill="#3b3020" if is_cur else "#202020",
                               outline=ACCENT if is_cur else "", width=2 if is_cur else 1)
            im = self.ppt_thumbs[n - 1] if n - 1 < len(self.ppt_thumbs) else None
            if im:
                key = (n, tw)
                photo = self.thumb_photos.get(key)
                if photo is None:
                    photo = ImageTk.PhotoImage(im.resize((tw, th), RESAMPLE))
                    self.thumb_photos[key] = photo
                c.create_image(10, y + 6, anchor="nw", image=photo)
            else:
                c.create_rectangle(10, y + 6, 10 + tw, y + 6 + th, fill="#000000", outline="#333333")
                c.create_text(10 + tw // 2, y + 6 + th // 2, text="…" if im is None else "no preview", fill=MUTED)
            c.create_text(10 + tw + 12, y + rh // 2, text=f"Slide {n}", anchor="w", fill=FG, font=(UI_FONT, 10))

    def gallery_scroll_set(self, first, last):
        self.ppt_gal_bar.set(first, last)
        if not self._drawing:
            self.schedule_gallery_draw()

    def gallery_yview(self, *args):
        self.ppt_gallery.yview(*args)
        self.schedule_gallery_draw()

    def gallery_scroll(self, steps):
        if self.remote_alive():
            self.ppt_gallery.yview_scroll(int(steps), "units")

    def gallery_see(self, n):
        c = self.ppt_gallery
        _, _, _, rh = self.gallery_metrics()
        total = rh * self.ppt_count
        if total <= 0:
            return
        self.set_gallery_region(max(1, c.winfo_width()), total)
        row_top, row_bottom = (n - 1) * rh, n * rh
        view_top = c.canvasy(0)
        view_bottom = view_top + c.winfo_height()
        if row_top < view_top or row_bottom > view_bottom:
            c.yview_moveto(max(0.0, (row_top - max(0, (c.winfo_height() - rh) // 2)) / total))

    def gallery_click(self, e):
        _, _, _, rh = self.gallery_metrics()
        n = int(self.ppt_gallery.canvasy(e.y) // rh) + 1
        if 1 <= n <= self.ppt_count:
            self.ppt_goto(n)

    # ----- slide show control -----
    def ppt_goto(self, number):
        self.ppt_cmd("goto", max(1, min(max(1, self.ppt_count), int(number))))

    def ppt_next(self):
        self.ppt_cmd("next")

    def ppt_previous(self):
        self.ppt_cmd("prev")

    def ppt_end(self):
        self.stop_ppt()

    def apply_ppt_state(self, idx, ended, force=False):
        if not self.remote_alive():
            return
        if ended:
            self.ppt_ended = True
            self.ppt_position.config(text="Show ended")
            self.ppt_next_btn.config(state="disabled")
            return
        self.ppt_ended = False
        if idx == self.ppt_last_idx and not force:
            return
        self.ppt_last_idx = idx
        count = self.ppt_count
        self.ppt_position.config(text=f"Slide {idx} of {count}")
        at_end = idx >= count and not self.settings.get("ppt_loop")
        self.ppt_next_btn.config(state="normal", text="Last slide" if at_end else "Next ▶")
        self.update_sources()
        self.gallery_see(idx)
        self.schedule_gallery_draw()

    def ppt_flash(self, text):
        if self.remote_alive():
            self.ppt_note.config(text=text, fg=ACCENT)
            self.root.after(3500, lambda: self.remote_alive() and self.ppt_note.config(text=""))

    # ---------- duplicate ----------
    def duplicate_to_multiple(self, source_mon):
        dialog = tk.Toplevel(self.root)
        dialog.title("Duplicate display")
        dialog.configure(bg=CARD)
        dialog.transient(self.root)
        dialog.grab_set()
        tk.Label(dialog, text=f"Copy {self.display_name(source_mon)} to:",
                 bg=CARD, fg=FG, font=(UI_FONT, 11, "bold")).pack(anchor="w", padx=14, pady=(14, 8))
        choices = {}
        for target in self.mons:
            if target.idx == source_mon.idx:
                continue
            var = tk.BooleanVar(value=False)
            choices[target.idx] = var
            tk.Checkbutton(dialog, text=f"{self.display_name(target)}  ({target.w}×{target.h})",
                           variable=var, bg=CARD, fg=FG, selectcolor="#000000",
                           activebackground=CARD, activeforeground=FG).pack(anchor="w", padx=14, pady=3)

        def apply():
            selected = [idx for idx, var in choices.items() if var.get()]
            if not selected:
                messagebox.showinfo("Duplicate display", "Select at least one destination display.", parent=dialog)
                return
            for idx in selected:
                target = next(m for m in self.mons if m.idx == idx)
                self.show(target, "mirror", source_mon.idx)
            dialog.destroy()

        row = tk.Frame(dialog, bg=CARD)
        row.pack(fill="x", padx=12, pady=12)
        self.btn(row, "Duplicate to selected", apply, primary=True).pack(side="left", padx=4)
        self.btn(row, "Cancel", dialog.destroy).pack(side="left", padx=4)

    # ---------- displays ----------
    def monitor_at(self, x, y):
        for m in self.mons:
            if m.contains(x, y):
                return m
        return None

    def controller_monitor(self):
        r = self.root
        return self.monitor_at(r.winfo_rootx() + r.winfo_width() // 2, r.winfo_rooty() + r.winfo_height() // 2)

    def show(self, m, mode, arg=None):
        here = self.controller_monitor()
        if here and here.idx == m.idx:
            messagebox.showinfo("Display Control", f"Display {m.idx} is the display this control window is on. "
                                "Pick another display, or move this window to a different display first.")
            return
        if mode == "message":
            arg = simpledialog.askstring("Message", f"Text to show on display {m.idx}:", parent=self.root)
            if not arg:
                return
        if self.ppt_ctl is not None and self.ppt_mon is not None and self.ppt_mon.idx == m.idx:
            self.stop_ppt()  # the slide show owns this display; replace it
        self.close_display(m.idx)
        self.windows[m.idx] = DisplayWindow(self, m, mode, arg)

    def close_display(self, idx):
        w = self.windows.pop(idx, None)
        if w:
            w.close()

    def close_all(self):
        for idx in list(self.windows):
            self.close_display(idx)

    def identify(self):
        here = self.controller_monitor()
        for m in self.mons:
            if here and here.idx == m.idx:
                continue
            w = DisplayWindow(self, m, "identify")
            self.temp.append(w)
            self.root.after(3000, w.close)

    def refresh(self):
        self.close_all()
        try:
            self.sct.close()
        except Exception:
            pass
        self.sct = (getattr(mss, "MSS", None) or mss.mss)()
        self.mons = [Mon(i + 1, m) for i, m in enumerate(self.sct.monitors[1:])]
        self.layout_key = None
        self.relayout()

    # ---------- live preview ----------
    def grab(self, m):
        shot = self.sct.grab({"left": m.left, "top": m.top, "width": m.w, "height": m.h})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def mirror_frame(self, src_img, src, tw, th, pointer):
        scale = min(tw / src.w, th / src.h)
        nw, nh = max(1, int(src.w * scale)), max(1, int(src.h * scale))
        img = src_img.resize((nw, nh), RESAMPLE, reducing_gap=2.0) if (nw, nh) != src_img.size else src_img.copy()
        if pointer and src.contains(*pointer):
            draw_cursor(img, (pointer[0] - src.left) * scale, (pointer[1] - src.top) * scale, max(18, tw // 70))
        out = Image.new("RGB", (tw, th), "black")
        out.paste(img, ((tw - nw) // 2, (th - nh) // 2))
        return out

    def tick(self):
        started = time.time()
        delay = 250
        try:
            if self.root.state() == "iconic":
                delay = 500
                return
            px, py = self.root.winfo_pointerxy()
            pointer = (px, py)
            at = self.monitor_at(px, py)
            self.mouse_lbl.config(text=f"Mouse: display {at.idx}  ({px - at.left}, {py - at.top})" if at
                                  else "Mouse: outside the displays")
            here = self.controller_monitor()
            self.windows = {i: w for i, w in self.windows.items() if w.exists()}
            sources = {w.arg for w in self.windows.values() if w.mode == "mirror"}
            frames = {}
            for m in self.mons:
                p = self.panels.get(m.idx)
                if not p:
                    continue
                is_here = bool(here and here.idx == m.idx)
                if not is_here or m.idx in sources:
                    frames[m.idx] = self.grab(m)
                pw, ph = p["pw"], p["ph"]
                if is_here:
                    img = Image.new("RGB", (pw, ph), "black")
                    p["canvas"].itemconfig(p["note"], text="Your control window\nis on this display")
                else:
                    img = frames[m.idx].resize((pw, ph), RESAMPLE, reducing_gap=2.0)
                    p["canvas"].itemconfig(p["note"], text="")
                if at and at.idx == m.idx:
                    draw_cursor(img, (px - m.left) * pw / m.w, (py - m.top) * ph / m.h, 16)
                p["photo"] = ImageTk.PhotoImage(img)
                p["canvas"].itemconfig(p["item"], image=p["photo"])
                p["frame"].config(highlightbackground=ACCENT if (at and at.idx == m.idx) else "#444444")
                w = self.windows.get(m.idx)
                if w:
                    ok = w.is_fullscreen()
                    p["status"].config(text=f"{w.title}  •  Fullscreen: {'YES ✔' if ok else 'NO ✖'}",
                                       fg=GOOD if ok else BAD)
                else:
                    p["status"].config(text="Nothing shown", fg=MUTED)
            for w in self.windows.values():
                if w.mode == "mirror" and w.arg in frames:
                    src = next(s for s in self.mons if s.idx == w.arg)
                    w.set_image(self.mirror_frame(frames[w.arg], src, w.mon.w, w.mon.h, pointer))
        except Exception as e:
            print("tick error:", e)
            # back off automatically when the previews are slow, so clicks stay responsive
            delay = int(max(250, min(1200, (time.time() - started) * 5000)))
        finally:
            self.root.after(delay, self.tick)

    # ---------- timer ----------
    def timer_text(self):
        return fmt(self.end_at - time.time() if self.running else self.remaining)

    def timer_loop(self):
        if self.running:
            self.remaining = self.end_at - time.time()
            if self.remaining <= 0 and not self.done:
                self.done = True
                self.beep()
        self.digits.config(text=self.timer_text(), fg=BAD if self.done else "white")
        for w in list(self.windows.values()):
            if w.mode == "timer" and w.exists():
                w.update()
        self.root.after(100, self.timer_loop)

    def toggle(self):
        if self.running:
            self.remaining = self.end_at - time.time()
            self.running = False
            self.play_btn.config(text="Resume")
            return
        if self.total <= 0:
            return
        self.done, self.running = False, True
        self.end_at = time.time() + self.remaining
        self.play_btn.config(text="Pause")

    def set_time(self, sec, write=True):
        self.running = self.done = False
        self.total = self.remaining = sec
        self.play_btn.config(text="Start")
        if write:
            self.hv.set(str(sec // 3600))
            self.mv.set(str(sec % 3600 // 60))
            self.sv.set(str(sec % 60))

    def reset(self):
        self.set_time(self.total, write=False)

    def apply_inputs(self):
        try:
            h = min(99, max(0, int(self.hv.get() or 0)))
            m = min(59, max(0, int(self.mv.get() or 0)))
            s = min(59, max(0, int(self.sv.get() or 0)))
        except ValueError:
            return
        self.set_time(h * 3600 + m * 60 + s, write=False)

    def hotkey(self, fn):
        if isinstance(self.root.focus_get(), (tk.Spinbox, tk.Entry)):
            return
        fn()

    # ---------- timer sound ----------
    def sound_file(self):
        custom = self.settings.get("timer_sound_file")
        if custom and os.path.isfile(custom):
            return Path(custom)
        return DEFAULT_SOUND

    def sound_toggled(self):
        self.settings.set("timer_sound", bool(self.sound.get()))
        self.settings.save()
        self.stop_sound()

    def beep(self, force=False):
        if not force and not self.sound.get():
            return
        try:
            audio_file = self.sound_file()
            if not audio_file.exists():
                if audio_file == DEFAULT_SOUND:  # no sound file shipped: use a plain Windows beep
                    try:
                        import winsound
                        for _ in range(3):
                            winsound.Beep(1000, 300)
                            time.sleep(0.1)
                    except Exception as e:
                        print("Could not beep:", e)
                    return
                messagebox.showwarning("Sound file missing", f"The timer sound file was not found:\n{audio_file}")
                return
            mci("close dc_alarm")
            if mci(f'open "{audio_file}" type mpegvideo alias dc_alarm')[0] == 0:
                mci(f"setaudio dc_alarm volume to {int(self.settings.get('timer_volume')) * 10}")
                mci("play dc_alarm")
        except Exception as e:
            print("Could not play timer sound:", e)

    def stop_sound(self):
        if not self.sound.get():
            self.stop_alarm()

    def stop_alarm(self):
        try:
            mci("stop dc_alarm")
            mci("close dc_alarm")
        except Exception:
            pass

    # ---------- settings dialog ----------
    def open_settings(self):
        if self.dialog is not None:
            try:
                if self.dialog.winfo_exists():
                    self.dialog.lift()
                    self.dialog.focus_force()
                    return
            except tk.TclError:
                pass
        s = self.settings
        dlg = self.dialog = tk.Toplevel(self.root)
        dlg.title("Settings – Display Control")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        dlg.geometry(f"640x{min(760, sh - 120)}+{max(0, (sw - 640) // 2)}+40")
        dlg.minsize(480, 380)

        bottom = tk.Frame(dlg, bg=BG)
        bottom.pack(side="bottom", fill="x", padx=12, pady=10)
        page = ScrollFrame(dlg)
        page.pack(fill="both", expand=True)
        self.wheel_targets[str(dlg)] = page.scroll
        c = page.inner

        v = dict(
            presentation_folder=tk.StringVar(value=s.get("presentation_folder")),
            media_folder=tk.StringVar(value=s.get("media_folder")),
            remember=tk.BooleanVar(value=s.get("remember_last_folder")),
            autoplay=tk.BooleanVar(value=s.get("media_autoplay")),
            media_loop=tk.BooleanVar(value=s.get("media_loop")),
            ppt_loop=tk.BooleanVar(value=s.get("ppt_loop")),
            timer_sound=tk.BooleanVar(value=s.get("timer_sound")),
            timer_file=tk.StringVar(value=s.get("timer_sound_file")),
            timer_vol=tk.IntVar(value=s.get("timer_volume")),
            media_vol=tk.IntVar(value=s.get("media_volume")),
            muted=tk.BooleanVar(value=s.get("media_muted")),
        )
        fmts = {k: tk.StringVar(value=s.get("formats")[k]) for k in DEFAULT_FORMATS}

        def section(title):
            f = tk.Frame(c, bg=CARD)
            f.pack(fill="x", padx=12, pady=(12, 0))
            tk.Label(f, text=title, bg=CARD, fg=ACCENT, font=(UI_FONT, 12, "bold")).pack(anchor="w", padx=10, pady=(8, 4))
            return f

        def check(parent, text, var, hint=None):
            tk.Checkbutton(parent, text=text, variable=var, bg=CARD, fg=FG, selectcolor="#000000",
                           activebackground=CARD, activeforeground=FG, anchor="w").pack(fill="x", padx=10)
            if hint:
                tk.Label(parent, text=hint, bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w", justify="left",
                         wraplength=540).pack(fill="x", padx=34, pady=(0, 4))

        def path_row(parent, label, var, browse):
            tk.Label(parent, text=label, bg=CARD, fg=MUTED, anchor="w").pack(fill="x", padx=10)
            row = tk.Frame(parent, bg=CARD)
            row.pack(fill="x", padx=10, pady=(0, 6))
            tk.Entry(row, textvariable=var, bg="#000000", fg="white", insertbackground="white",
                     relief="flat", font=(UI_FONT, 10)).pack(side="left", fill="x", expand=True, ipady=4)
            self.btn(row, "Browse…", browse, small=True).pack(side="left", padx=(6, 0))
            return row

        def browse_dir(var):
            d = filedialog.askdirectory(parent=dlg, initialdir=var.get() or None)
            if d:
                var.set(os.path.abspath(d))

        def browse_sound():
            p = filedialog.askopenfilename(parent=dlg, title="Choose a timer sound",
                                           filetypes=[("Audio", s.pattern_list("audio")), ("All files", ("*.*",))])
            if p:
                v["timer_file"].set(os.path.abspath(p))

        f = section("Files & folders")
        path_row(f, "Default folder for presentations", v["presentation_folder"], lambda: browse_dir(v["presentation_folder"]))
        path_row(f, "Default folder for video, audio and images", v["media_folder"], lambda: browse_dir(v["media_folder"]))
        check(f, "Reopen the last folder I used", v["remember"],
              "When on, the file picker opens where you last picked a file. The default folders above are used "
              "when there is no last folder.")
        tk.Frame(f, bg=CARD, height=6).pack()

        f = section("Supported formats")
        tk.Label(f, text="Separate extensions with commas. These control what the file pickers show and accept.",
                 bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w", wraplength=540, justify="left").pack(fill="x", padx=10)
        for kind in DEFAULT_FORMATS:
            row = tk.Frame(f, bg=CARD)
            row.pack(fill="x", padx=10, pady=3)
            tk.Label(row, text=FORMAT_LABELS[kind], width=13, anchor="w", bg=CARD, fg=FG).pack(side="left")
            tk.Entry(row, textvariable=fmts[kind], bg="#000000", fg="white", insertbackground="white",
                     relief="flat", font=(UI_FONT, 10)).pack(side="left", fill="x", expand=True, ipady=4)
            self.btn(row, "Default", lambda k=kind: fmts[k].set(DEFAULT_FORMATS[k]), small=True).pack(side="left", padx=(6, 0))
        tk.Label(f, text="Video and audio play through Windows' built-in player, so formats Windows can't decode "
                         "(for example .mkv or .flac without a codec) won't play even if listed.",
                 bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w", wraplength=540, justify="left").pack(fill="x", padx=10, pady=(4, 10))

        f = section("Playback")
        check(f, "Start video and audio automatically when opened", v["autoplay"],
              "When off, the file opens ready and you press Play in the Media section.")
        check(f, "Loop video and audio", v["media_loop"])
        check(f, "Loop PowerPoint presentations (go back to slide 1 after the last slide)", v["ppt_loop"],
              "Applies to the next presentation you open; the Next button also wraps around right away.")
        tk.Frame(f, bg=CARD, height=6).pack()

        f = section("Audio")
        check(f, "Play a sound when the timer ends", v["timer_sound"])
        row = path_row(f, "Timer sound file (leave empty to use the built-in sound)", v["timer_file"], browse_sound)
        self.btn(row, "Test", lambda: (self.settings.set("timer_volume", int(v["timer_vol"].get())),
                                       self.settings.set("timer_sound_file", v["timer_file"].get().strip()),
                                       self.beep(force=True)), small=True).pack(side="left", padx=(6, 0))
        self.btn(row, "Stop", self.stop_alarm, small=True).pack(side="left", padx=(6, 0))
        for label, key in (("Timer sound volume", "timer_vol"), ("Media volume", "media_vol")):
            row = tk.Frame(f, bg=CARD)
            row.pack(fill="x", padx=10, pady=2)
            tk.Label(row, text=label, width=18, anchor="w", bg=CARD, fg=FG).pack(side="left")
            tk.Scale(row, from_=0, to=100, orient="horizontal", variable=v[key], showvalue=True, bg=CARD, fg=FG,
                     troughcolor="#000000", highlightthickness=0, activebackground=ACCENT
                     ).pack(side="left", fill="x", expand=True)
        check(f, "Start media muted", v["muted"])
        tk.Frame(f, bg=CARD, height=6).pack()
        tk.Frame(c, bg=BG, height=12).pack()

        def save():
            new_formats = {}
            for kind, var in fmts.items():
                exts = parse_exts(var.get())
                if not exts:
                    messagebox.showwarning("Supported formats",
                                           f"Enter at least one extension for {FORMAT_LABELS[kind]}.", parent=dlg)
                    return
                new_formats[kind] = ", ".join(exts)
            for label, key in (("presentations", "presentation_folder"), ("media", "media_folder")):
                p = v[key].get().strip()
                if p and not os.path.isdir(p):
                    if not messagebox.askyesno("Folder not found",
                                               f"The default folder for {label} does not exist:\n{p}\n\nSave anyway?",
                                               parent=dlg):
                        return
            sound_path = v["timer_file"].get().strip()
            if sound_path and not os.path.isfile(sound_path):
                if not messagebox.askyesno("Sound file not found",
                                           f"The timer sound file does not exist:\n{sound_path}\n\n"
                                           "The built-in sound will be used instead. Save anyway?", parent=dlg):
                    return
            s.set("formats", new_formats)
            s.set("presentation_folder", v["presentation_folder"].get().strip())
            s.set("media_folder", v["media_folder"].get().strip())
            s.set("remember_last_folder", bool(v["remember"].get()))
            s.set("media_autoplay", bool(v["autoplay"].get()))
            s.set("media_loop", bool(v["media_loop"].get()))
            s.set("ppt_loop", bool(v["ppt_loop"].get()))
            s.set("timer_sound", bool(v["timer_sound"].get()))
            s.set("timer_sound_file", sound_path)
            s.set("timer_volume", int(v["timer_vol"].get()))
            s.set("media_volume", int(v["media_vol"].get()))
            s.set("media_muted", bool(v["muted"].get()))
            err = s.save()
            self.apply_settings()
            if err:
                messagebox.showwarning("Settings", f"Applied for this session, but could not be saved:\n{err}", parent=dlg)
            self.close_settings()

        def reset_all():
            if messagebox.askyesno("Reset settings", "Restore every setting to its default value?", parent=dlg):
                s.reset()
                s.save()
                self.apply_settings()
                self.close_settings()
                self.open_settings()

        self.btn(bottom, "Save", save, primary=True).pack(side="right", padx=(6, 0))
        self.btn(bottom, "Cancel", self.close_settings).pack(side="right")
        self.btn(bottom, "Reset to defaults", reset_all).pack(side="left")
        dlg.protocol("WM_DELETE_WINDOW", self.close_settings)
        dlg.bind("<Escape>", lambda e: self.close_settings())

    def close_settings(self):
        self.stop_alarm()
        if self.dialog is not None:
            self.wheel_targets.pop(str(self.dialog), None)
            try:
                self.dialog.destroy()
            except tk.TclError:
                pass
        self.dialog = None

    def apply_settings(self):
        s = self.settings
        self.sound.set(s.get("timer_sound"))
        self.media_loop_var.set(s.get("media_loop"))
        self.media_mute_var.set(s.get("media_muted"))
        self.media_vol_var.set(s.get("media_volume"))
        self.media_volume_live()
        if self.ppt_ctl is not None:
            self.ppt_ctl.loop = s.get("ppt_loop")
            self.apply_ppt_state(self.ppt_last_idx, False, force=True)

    def quit(self):
        self.stop_alarm()
        self.close_all()
        ctl = self.stop_ppt()
        if ctl is not None:
            ctl.join(4)
        self.root.destroy()


if __name__ == "__main__":
    try:
        App().root.mainloop()
    except BaseException:
        import traceback
        text = traceback.format_exc()
        print(text)
        try:
            (DATA_DIR / "error_log.txt").write_text(text, encoding="utf-8")
        except Exception:
            pass
        raise SystemExit(1)
