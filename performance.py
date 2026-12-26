"""Performance modes for moving (video) backgrounds: PC specs, a recommended mode, a speed test,
and an automatic step down when the video cannot keep up."""
import ctypes
import os
import platform
import sys
import time
import tkinter as tk
from tkinter import messagebox

# fps: most pictures per second from a video background.
# grab: seconds between copies of a presenting screen for the small preview.
# manager: milliseconds between Saved Lyrics preview pictures while something is on a display.
LEVELS = {
    "high": dict(label="High (30 FPS)", fps=30, grab=0.1, manager=100, blend=True),
    "balanced": dict(label="Balanced (24 FPS)", fps=24, grab=0.5, manager=200, blend=True),
    "light": dict(label="Light (15 FPS)", fps=15, grab=2.0, manager=500, blend=False),
}
ORDER = ["high", "balanced", "light"]
WINDOW = 4.0        # seconds per automatic check


class _State:
    mode = "auto"
    level = "high"
    note = ""           # why the automatic mode last stepped down
    test_ms = 0.0       # result of the last speed test
    stats = {}          # last finished check window
    gpu = ""            # what the graphics card path (gpu_lyrics.py) is doing

    def __init__(self):
        self.reset_window()

    def reset_window(self):
        self.began = time.monotonic()
        self.shown, self.published, self.draw = 0, 0, []
        self.video_time = 0.0
        self.source_fps = 0.0
        self.bad = 0 if not hasattr(self, "bad") else self.bad


state = _State()


def get(key):
    return LEVELS[state.level][key]


def set_mode(mode, recommended=""):
    state.mode = mode if mode in LEVELS or mode == "auto" else "auto"
    if state.mode == "auto":
        state.level = recommended if recommended in LEVELS else recommend(pc_specs())
    else:
        state.level = state.mode
    state.note, state.bad = "", 0
    state.reset_window()


def pc_specs():
    specs = {"cpu": platform.processor() or "Unknown", "threads": os.cpu_count() or 1,
             "ram_gb": 0.0, "gpu": "Unknown", "os": f"{platform.system()} {platform.release()}"}
    if sys.platform != "win32":
        return specs
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            specs["cpu"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except Exception:
        pass
    try:
        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in ("total", "free", "page", "page_free", "virt", "virt_free", "ext")]
        memory = Memory()
        memory.length = ctypes.sizeof(memory)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory))
        specs["ram_gb"] = round(memory.total / 1024 ** 3, 1)
    except Exception:
        pass
    try:
        from ctypes import wintypes

        class Device(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("name", wintypes.WCHAR * 32), ("string", wintypes.WCHAR * 128),
                        ("flags", wintypes.DWORD), ("id", wintypes.WCHAR * 128), ("key", wintypes.WCHAR * 128)]
        names, i = [], 0
        while True:
            device = Device()
            device.cb = ctypes.sizeof(device)
            if not ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(device), 0):
                break
            if not device.flags & 0x8 and device.string not in names:      # skip mirroring drivers
                names.append(device.string)
            i += 1
        specs["gpu"] = ", ".join(names) or "Unknown"
    except Exception:
        pass
    return specs


def recommend(specs, draw_ms=0.0):
    """Specs give a ceiling; a measured drawing time (the real limit) can lower it further."""
    level = 0
    if specs["threads"] <= 4 or 0 < specs["ram_gb"] < 7.5:
        level = 1
    if specs["threads"] <= 2 or 0 < specs["ram_gb"] < 3.5:
        level = 2
    if draw_ms:
        level = max(level, 2 if draw_ms > 22 else 1 if draw_ms > 13 else 0)
    return ORDER[level]


# ---------- what the video is really doing ----------
def published(video_seconds, source_fps):
    """Called by the background thread for every picture it finishes."""
    state.published += 1
    state.video_time += video_seconds
    state.source_fps = source_fps


def shown(draw_ms):
    """Called on the app's thread after a new picture reached the big screen."""
    now = time.monotonic()
    if now - state.began > WINDOW * 2:          # nothing was playing: start a fresh window
        state.reset_window()
        state.bad = 0
    state.shown += 1
    state.draw.append(draw_ms)
    if now - state.began < WINDOW:
        return
    length = now - state.began
    if not state.published:                     # an animated picture, not a video: nothing to judge
        state.reset_window()
        return
    expected = min(get("fps"), state.source_fps or get("fps"))
    stats = dict(shown=state.shown / length, made=state.published / length, expected=expected,
                 draw=sum(state.draw) / len(state.draw), worst=max(state.draw),
                 speed=state.video_time / length)
    state.stats = stats
    slow = (stats["shown"] < expected * 0.85 or stats["speed"] < 0.9
            or stats["draw"] * stats["shown"] > 500)       # drawing takes over half of the app's time
    state.bad = state.bad + 1 if slow else 0
    if state.mode == "auto" and state.bad >= 2 and state.level != ORDER[-1]:
        state.level = ORDER[ORDER.index(state.level) + 1]
        state.note = (f"Lowered to {get('label')} because only {stats['shown']:.0f} of {expected:.0f} "
                      f"pictures per second were shown (drawing: {stats['draw']:.0f} ms).")
        state.bad = 0
    state.reset_window()


def report():
    specs, s = pc_specs(), state.stats
    lines = [f"CPU: {specs['cpu']} ({specs['threads']} threads)", f"RAM: {specs['ram_gb'] or '?'} GB",
             f"Graphics: {specs['gpu']}", f"System: {specs['os']}",
             f"Mode: {state.mode} (now: {get('label')})"]
    if state.test_ms:
        lines.append(f"Speed test: {state.test_ms:.1f} ms to draw one full screen picture")
    if state.gpu.startswith("active"):
        pass                                    # the line below tells how the video is doing
    elif s:
        lines.append(f"Video: {s['shown']:.1f} shown / {s['made']:.1f} prepared / {s['expected']:.0f} wanted per second")
        lines.append(f"Drawing: {s['draw']:.1f} ms average, {s['worst']:.1f} ms worst; playback speed {s['speed']:.2f}x")
    else:
        lines.append("Video: no measurement yet (present lyrics with a video background for 10 seconds)")
    if state.gpu:
        lines.append(f"Graphics card video: {state.gpu}")
    if state.note:
        lines.append(state.note)
    return "\n".join(lines)


def speed_test(app, mon):
    """Time how long this PC needs to put a full screen picture on a monitor (about 2 seconds)."""
    from PIL import Image, ImageTk
    win = tk.Toplevel(app.root)
    try:
        win.overrideredirect(True)
        win.geometry(f"{mon.w}x{mon.h}{mon.left:+d}{mon.top:+d}")
        win.attributes("-topmost", True)
        canvas = tk.Canvas(win, bg="black", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        noise = Image.effect_noise((mon.w, mon.h), 80)
        pictures = [noise.convert("RGB"), noise.transpose(Image.Transpose.FLIP_LEFT_RIGHT).convert("RGB")]
        photo = ImageTk.PhotoImage(pictures[0])
        canvas.create_image(0, 0, image=photo, anchor="nw")
        win.update()
        times = []
        for i in range(30):
            began = time.perf_counter()
            photo.paste(pictures[(i + 1) % 2])
            win.update()
            times.append((time.perf_counter() - began) * 1000)
        times.sort()
        state.test_ms = times[len(times) // 2]
    finally:
        win.destroy()
    return state.test_ms


def open_window(app, colors):
    old = getattr(app, "performance_window", None)
    if old is not None and old.winfo_exists():
        old.lift()
        return
    bg, card, fg, muted = (colors[k] for k in ("BG", "CARD", "FG", "MUTED"))
    win = app.performance_window = tk.Toplevel(app.root)
    win.title("Performance – Tanghal Deck")
    win.configure(bg=bg)

    def text(parent, value="", color=fg, **kw):
        label = tk.Label(parent, text=value, bg=parent["bg"], fg=color, justify="left", anchor="w",
                         wraplength=520, **kw)
        label.pack(fill="x", padx=12, pady=3)
        return label

    def box():
        frame = tk.Frame(win, bg=card)
        frame.pack(fill="x", padx=12, pady=(12, 0))
        return frame

    specs = pc_specs()
    top = box()
    text(top, f"CPU: {specs['cpu']} ({specs['threads']} threads)\nRAM: {specs['ram_gb'] or '?'} GB\n"
              f"Graphics: {specs['gpu']}")
    advice = text(top)

    def advise():
        level = recommend(specs, state.test_ms)
        extra = f" (one picture: {state.test_ms:.0f} ms)" if state.test_ms else " (run the test for a better answer)"
        advice.config(text=f"Recommended: {LEVELS[level]['label']}{extra}")

    def save_mode(*_):
        app.settings.set("performance_mode", choice.get())
        set_mode(choice.get(), app.settings.get("performance_recommended"))
        app.settings.save()

    def test():
        if app.windows and not messagebox.askyesno(
                "Speed test", "Something is on a display now. The test covers that screen for about 2 seconds. "
                "Continue?", parent=win):
            return
        mon = app.lyrics_target or app.controller_monitor() or app.mons[0]
        if mon.virtual:
            mon = app.controller_monitor() or app.mons[0]
        ms = speed_test(app, mon)
        app.settings.set("performance_recommended", recommend(specs, ms))
        save_mode()
        advise()
        win.lift()

    app.btn(top, "Test this PC", test, small=True, primary=True).pack(anchor="w", padx=12, pady=(3, 10))
    modes = box()
    test_window = tk.BooleanVar(win, value=app.settings.get("test_window"))

    def save_test_window():
        app.settings.set("test_window", test_window.get())
        app.settings.save()
    use_gpu = tk.BooleanVar(win, value=app.settings.get("gpu_video"))

    def save_gpu():
        app.settings.set("gpu_video", use_gpu.get())
        app.settings.save()
    tk.Checkbutton(modes, text="Play video backgrounds with the graphics card (recommended)", variable=use_gpu,
                   command=save_gpu, bg=card, fg=fg, selectcolor=colors["INPUT"], activebackground=card,
                   activeforeground=fg, highlightthickness=0, anchor="w").pack(fill="x", padx=8, pady=(6, 0))
    tk.Checkbutton(modes, text="Test mode: show the smooth view window", variable=test_window,
                   command=save_test_window, bg=card, fg=fg, selectcolor=colors["INPUT"], activebackground=card,
                   activeforeground=fg, highlightthickness=0, anchor="w").pack(fill="x", padx=8)
    choice = tk.StringVar(win, value=state.mode)
    for value, label in [("auto", "Automatic: lower the quality by itself when the video stutters")] + [
            (key, LEVELS[key]["label"]) for key in ORDER]:
        tk.Radiobutton(modes, text=label, value=value, variable=choice, command=save_mode, bg=card, fg=fg,
                       selectcolor=colors["INPUT"], activebackground=card, activeforeground=fg, highlightthickness=0,
                       anchor="w").pack(fill="x", padx=8)
    text(modes, "Lower modes show fewer video pictures per second and update the small previews less often.", muted)
    live = box()
    status = text(live)

    def refresh():
        if not win.winfo_exists():
            return
        status.config(text=report().split("Mode: ", 1)[1])
        test_window.set(app.settings.get("test_window"))      # the window's X turns it off
        win.after(1000, refresh)

    def copy():
        win.clipboard_clear()
        win.clipboard_append(report())

    app.btn(win, "Copy report", copy, small=True).pack(anchor="e", padx=12, pady=12)
    advise()
    refresh()
