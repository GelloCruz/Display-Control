"""Live-event tools: emergency black, pre-event check and an auto-recorded cue list."""
import importlib.util
import json
import shutil
import subprocess
import sys
import time
import tkinter as tk
from pathlib import Path

import safe_store

ICONS = {"black": "■ Black", "message": "✉ Message", "timer": "⏱ Timer", "media": "♫ Media",
         "lyrics": "♪ Lyrics", "scripture": "✝ Bible", "ppt": "▣ PowerPoint", "close": "✕ Clear", "camera": "◉ Camera scene"}


def words(x):
    """All the readable text inside a slide, for its label."""
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        x = x.values()
    return " ".join(filter(None, map(words, x))) if hasattr(x, "__iter__") else ""


class EventTools:
    def __init__(self, app, data_dir):
        self.app, self.root = app, app.root
        self.ui = sys.modules[type(app).__module__]      # the active theme colours live there
        self.file = Path(data_dir) / "cues.json"
        self.covers, self.paused, self.window, self.at = [], [], None, -1
        self.recording, self.seen, self.theme, self.quiet = True, {}, None, {}
        self.popups = {}
        self.dock = self.list = self.active = None
        self.held = []                          # cues set aside by Emergency black
        self.cues = []                          # each time the app opens, the cue list starts empty
        self.save()
        self.data = Path(data_dir)
        try:                                    # what each screen showed last, and the user's default
            self.scenes = safe_store.read_json(self.data / "scenes.json")
        except Exception:
            self.scenes = {}
        self.scenes = {"last": self.scenes.get("last", {}), "default": self.scenes.get("default", {})}
        self.camera(mute=False)                 # in case the app closed during an emergency black
        for key in ("<Control-Shift-B>", "<Control-Shift-b>"):
            self.root.bind_all(key, lambda e: self.emergency())
        self.root.after(1500, self.tick)

    def buttons(self, parent):
        a = self.app
        return [a.btn(parent, "▶  Cue list", self.open_cues, small=True),
                a.btn(parent, "✓  Pre-event check", self.check, small=True),
                a.btn(parent, "↺  Restore scenes", lambda: self.restore("last"), small=True),
                a.btn(parent, "■  Emergency black", self.emergency, small=True, danger=True)]

    # ---------- cue list docked at the left of the console ----------
    def build_dock(self, root, before=None):
        ui, a = self.ui, self.app
        side = self.side = tk.Frame(root, bg=ui.PANEL, width=270)
        side.pack(side="left", fill="y", **({"before": before} if before else {}))
        side.pack_propagate(False)
        head = tk.Frame(side, bg=ui.PANEL)
        head.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(head, text="CUE LIST", font=(ui.UI_FONT, 11, "bold"), bg=ui.PANEL, fg=ui.FG).pack(side="left")
        self.dock_status = self.label(head, "", ui.MUTED)
        self.dock_status.config(bg=ui.PANEL)
        self.dock_status.pack(side="right")
        a.btn(side, "NEXT  ▶", self.next, big=True, primary=True).pack(side="bottom", fill="x", padx=10, pady=10)
        row = tk.Frame(side, bg=ui.PANEL)
        row.pack(side="bottom", fill="x", padx=10)
        for text, cmd in (("Run", self.run_selected), ("↑", lambda: self.move(-1)), ("↓", lambda: self.move(1)),
                          ("Remove", self.remove), ("Clear", self.clear)):
            b = a.btn(row, text, cmd, small=True)
            b.config(padx=4)
            b.pack(side="left", expand=True, fill="x", padx=1)
        box = self.dock = self.listbox(side)
        box.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        box.bind("<MouseWheel>", lambda e: (box.yview_scroll(-int(e.delta / 120) * 3, "units"), "break")[1])
        self.refresh(len(self.cues) - 1)

    def listbox(self, parent):
        ui = self.ui
        box = tk.Listbox(parent, font=(ui.UI_FONT, 11), activestyle="none", bg=ui.CARD, fg=ui.FG,
                         selectbackground=ui.ACCENT, selectforeground=ui.ON_ACCENT, bd=0, exportselection=False,
                         highlightthickness=1, highlightbackground=ui.BORDER, highlightcolor=ui.ACCENT)
        box.bind("<ButtonPress-1>", lambda e: setattr(self, "active", box), add="+")
        box.bind("<space>", lambda e: (self.next(), "break")[1])
        box.bind("<Double-Button-1>", lambda e: self.run_selected())
        return box

    def boxes(self):
        return [b for b in (self.dock, self.list) if b is not None and b.winfo_exists()]

    # ---------- automatic recording ----------
    def snapshot(self):
        """What every screen is showing now: {screen: (kind, data)}."""
        app, now = self.app, {}
        for idx, w in app.windows.items():
            mode, arg = w.mode, w.arg
            if mode == "black":
                now[idx] = (mode, {})
            elif mode == "message":
                now[idx] = (mode, {"text": arg})
            elif mode == "timer":
                now[idx] = (mode, {"seconds": int(app.total)})
            elif mode == "media":
                now[idx] = (mode, {"path": str(arg[0]), "type": arg[1]})
            elif mode == "lyrics":
                now[idx] = (mode, {"arg": arg, "page": w.lyrics_page})
            elif mode == "scripture":
                now[idx] = (mode, {"arg": arg})
        if app.ppt_ctl is not None and app.ppt_mon is not None and getattr(app, "ppt_last_idx", 0) > 0:
            now[app.ppt_mon.idx] = ("ppt", {"path": app.ppt_path, "slide": app.ppt_last_idx})
        return now

    def tick(self):
        try:
            if not self.blacked():
                now = {i: json.loads(json.dumps(v, default=str)) for i, v in self.snapshot().items()}
                camera = self.camera_scene()
                if camera:
                    now[0] = camera
                shown = {str(i): v for i, v in now.items()}
                # "last" is what is showing now, so a screen you stopped using is not reopened.
                # When nothing is showing, the previous one is kept for Restore.
                last = self.scenes["last"]
                if any(k != "0" for k in shown):
                    new_last = {k: v for k, v in last.items() if k == "0"}
                    new_last.update(shown)
                else:
                    new_last = {**last, **shown}
                if new_last != last:
                    self.scenes["last"] = new_last
                    self.save_scenes()
                if 0 in self.seen and 0 not in now:     # one missed camera reading is not a change
                    now[0] = self.seen[0]
                if self.recording:
                    starting = self.app.ppt_mon.idx if self.app.ppt_ctl is not None else None
                    new = [(i, v) for i, v in now.items() if self.seen.get(i) != v]
                    new += [(i, ["close", {}]) for i in self.seen if i and i not in now and i != starting]
                    # changes made by playing a cue are not recorded a second time
                    new = [(i, v) for i, v in new if time.time() > self.quiet.get(i, 0)]
                    for screen, (kind, data) in new:
                        self.cues.append({"kind": kind, "screen": screen, "data": data})
                    if new:
                        self.save()
                        self.refresh(len(self.cues) - 1)
                self.seen = now
            if self.window and self.window.winfo_exists() and self.theme != (self.ui.BG, self.ui.ACCENT):
                self.window.destroy()
                self.open_cues()
        except Exception as e:                  # recording must never stop the show
            print("cue recorder:", e)
        self.root.after(400, self.tick)

    # ---------- camera and saved scenes ----------
    def camera_scene(self):
        try:
            s = safe_store.read_json(self.data / "camera_state.json")
            if time.time() - s["time"] < 6:          # older means Camera & Live is closed
                return ["camera", {k: s.get(k) for k in ("program", "camera", "output")}]
        except Exception:
            pass

    def camera(self, **command):
        try:
            safe_store.write_text(self.data / "camera_command.json",
                                  json.dumps(dict(command, id=time.time())), False)
        except OSError as e:
            print("camera command not sent:", e)

    def save_scenes(self):
        try:
            safe_store.write_text(self.data / "scenes.json", json.dumps(self.scenes))
        except OSError as e:
            print("scenes not saved:", e)

    def set_default(self):
        shown = {str(i): v for i, v in self.snapshot().items()}
        camera = self.camera_scene()
        if camera:
            shown["0"] = camera
        if not shown:
            self.dialog("Default scene", [(False, "Nothing is showing, so nothing was saved.")])
            return
        self.scenes["default"] = json.loads(json.dumps(shown, default=str))
        self.save_scenes()
        self.dialog("Default scene", [(True, "Saved what is showing now as the default.")])

    def restore(self, which):
        if self.blacked():
            self.emergency()
        saved = self.scenes[which]
        if not saved:
            self.dialog("Restore", [(False, "No scene has been saved yet.")])
        self.bring_back()
        missed = []
        for screen, (kind, data) in list(saved.items()):
            cue = {"kind": kind, "screen": int(screen), "data": data}
            if not self.play(cue, quiet=True):
                missed.append(screen)
            elif cue not in self.cues:          # what comes back is listed too
                self.cues.append(cue)
        self.at = -1
        self.save()
        self.refresh(len(self.cues) - 1)
        if missed:                              # one window for all of them
            self.dialog("Restore", [(False, f"Display {', '.join(missed)} could not be restored: "
                                            "the screen or file is not available.")])

    # ---------- emergency black ----------
    def blacked(self):
        return bool(self.covers) or getattr(self.app, "blackout", False)

    def bring_back(self):
        """Puts the cues set aside by Emergency black back in the list."""
        if self.held:
            self.cues, self.held, self.at = self.held + [c for c in self.cues if c not in self.held], [], -1
            self.save()
            self.refresh(len(self.cues) - 1)

    def emergency(self):
        app = self.app
        if self.blacked():
            app.blackout = False
            for w in self.covers:
                w.destroy()
            self.covers = []
            for resume in self.paused:
                resume()
            self.paused = []
            self.camera(mute=False)
            app.ppt_cmd("unhush")
            self.bring_back()
            return
        here = app.controller_monitor()
        for m in app.mons:
            if m.virtual or (here and m.idx == here.idx):
                continue
            w = tk.Toplevel(self.root, bg="black", cursor="none")
            w.overrideredirect(True)
            w.geometry(f"{m.w}x{m.h}+{m.left}+{m.top}")    # "+-1920" for a screen on the left
            w.attributes("-topmost", True)
            self.covers.append(w)
        if not self.covers and not any(m.virtual for m in app.mons):
            self.dialog("Emergency black", [(False, "No other screen is connected.")])
            return
        app.blackout = True                     # test screens are only pictures: they are drawn black
        self.held, self.cues, self.at = self.held + self.cues, [], -1     # the list is emptied too
        self.save()
        self.refresh()
        self.camera(mute=True)
        app.ppt_cmd("hush")
        if app.running:
            app.toggle()
            self.paused.append(lambda: app.running or app.toggle())
        for w in list(app.windows.values()):
            p = w.player
            if p is not None and getattr(p, "started", True) and not getattr(p, "paused", False):
                p.pause()
                self.paused.append(p.play)
        self.keep_on_top()

    def keep_on_top(self):
        if self.covers:
            for w in self.covers:
                w.lift()
            self.root.after(400, self.keep_on_top)

    # ---------- themed windows ----------
    def panel(self, title, size):
        w = tk.Toplevel(self.root, bg=self.ui.BG)
        w.title(title)
        w.geometry(size)
        tk.Label(w, text=title, font=(self.ui.UI_FONT, 16, "bold"), bg=self.ui.BG,
                 fg=self.ui.FG).pack(anchor="w", padx=16, pady=(14, 2))
        tk.Frame(w, bg=self.ui.ACCENT, height=2).pack(fill="x", padx=16)
        return w

    def label(self, parent, text, color):
        return tk.Label(parent, text=text, bg=self.ui.BG, fg=color, font=(self.ui.UI_FONT, 10),
                        anchor="w", justify="left", wraplength=480)

    def dialog(self, title, rows):
        old = self.popups.get(title)            # pressing again replaces the window, never stacks it
        if old is not None and old.winfo_exists():
            old.destroy()
        w = self.popups[title] = self.panel(title, "540x380")
        for ok, text in rows:
            mark = "✓" if ok else "!"
            self.label(w, f"{mark}   {text}", self.ui.GOOD if ok else self.ui.BAD).pack(fill="x", padx=20, pady=3)
        self.app.btn(w, "Close", w.destroy, primary=True).pack(side="bottom", pady=12)

    # ---------- pre-event check ----------
    def camera_check(self):
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()

            def run(*args):
                return subprocess.run([exe, "-hide_banner", *args], capture_output=True, text=True,
                                      errors="replace", timeout=10,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            found = run("-list_devices", "true", "-f", "dshow", "-i", "dummy").stderr
            names = [line.split('"')[1] for line in found.splitlines() if line.rstrip().endswith("(video)")]
            if not names:
                return [(False, "No camera found")]
            rows = []
            for name in names:
                ok = run("-f", "dshow", "-i", f"video={name}", "-frames:v", "1", "-f", "null", "-").returncode == 0
                rows.append((ok, f"Camera: {name}" + ("" if ok else " (no picture, or in use)")))
            return rows
        except Exception as e:
            return [(False, f"Camera could not be tested: {type(e).__name__}")]

    def check(self):
        screens = sum(not m.virtual for m in self.app.mons)
        free = shutil.disk_usage(Path.home()).free / 1e9
        rows = [(screens > 1, f"Screens connected: {screens}"), (free >= 10, f"Free space: {free:.0f} GB")]
        try:
            import winreg
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "PowerPoint.Application"))
            rows.append((True, "PowerPoint is installed"))
        except Exception:
            rows.append((False, "PowerPoint was not found"))
        try:
            import soundcard
            rows.append((True, f"Speaker: {soundcard.default_speaker().name}"))
            rows.append((True, f"Microphone: {soundcard.default_microphone().name}"))
        except Exception:
            rows.append((False, "Could not read the default speaker and microphone"))
        rows.append((importlib.util.find_spec("imageio_ffmpeg") is not None, "Recording component (FFmpeg)"))
        rows += self.camera_check()
        missing = sum(1 for c in self.cues if "path" in c["data"] and not Path(c["data"]["path"]).is_file())
        rows.append((not missing, f"Missing cue files: {missing}"))
        self.dialog("Pre-event check", rows)

    # ---------- cue list ----------
    def open_cues(self):
        if self.window and self.window.winfo_exists():
            self.window.lift()
            return
        ui, a = self.ui, self.app
        self.theme = (ui.BG, ui.ACCENT)
        w = self.window = self.panel("Cue list", "680x520")
        top = tk.Frame(w, bg=ui.BG)
        top.pack(fill="x", padx=16, pady=8)
        self.status = self.label(top, "", ui.MUTED)
        self.status.pack(side="left")
        a.btn(top, "Record on / off", self.toggle_record, small=True).pack(side="right")
        extra = tk.Frame(w, bg=ui.BG)
        extra.pack(side="bottom", fill="x", padx=16, pady=(0, 12))
        for text, cmd in (("Save as default", self.set_default), ("Restore default", lambda: self.restore("default")),
                          ("Restore last scenes", lambda: self.restore("last"))):
            a.btn(extra, text, cmd, small=True).pack(side="left", padx=(0, 6))
        foot = tk.Frame(w, bg=ui.BG)
        foot.pack(side="bottom", fill="x", padx=16, pady=12)
        for text, cmd in (("↑", lambda: self.move(-1)), ("↓", lambda: self.move(1)), ("Remove", self.remove),
                          ("Clear all", self.clear), ("Run selected", self.run_selected)):
            a.btn(foot, text, cmd, small=True).pack(side="left", padx=(0, 6))
        a.btn(foot, "NEXT  ▶", self.next, big=True, primary=True).pack(side="right")
        self.list = self.listbox(w)
        self.list.pack(fill="both", expand=True, padx=16)
        self.refresh(len(self.cues) - 1)
        self.list.focus_set()

    def describe(self, c):
        d, kind = c["data"], c["kind"]
        if kind == "message":
            return d["text"]
        if kind == "timer":
            return f"{d['seconds'] // 60}:{d['seconds'] % 60:02d}"
        if kind == "media":
            return Path(d["path"]).name
        if kind == "ppt":
            return f"{Path(d['path']).name}, slide {d['slide']}"
        if kind == "lyrics":
            return f"{d['arg'].get('title', '')}, part {d['page'] + 1}"
        if kind == "scripture":
            return words(d["arg"]["slides"][d["arg"]["index"]])[:60]
        if kind == "camera":
            p = d.get("program") or {}
            parts = [d.get("camera") or p.get("main", "")]
            parts += [n for n in ("pip", "lower", "graphic") if p.get(n)]
            parts += [{"REC": "recording", "LIVE": "LIVE"}.get(d.get("output"), "")]
            return " • ".join(filter(None, parts))[:70]
        return ""

    def refresh(self, select=None):
        state = dict(text="● Recording" if self.recording else "Recording OFF",
                     fg=self.ui.BAD if self.recording else self.ui.MUTED)
        if self.dock is not None and self.dock.winfo_exists():
            self.dock_status.config(**state)
        if self.window and self.window.winfo_exists():
            self.status.config(**state)
        for box in self.boxes():
            box.delete(0, "end")
            for i, c in enumerate(self.cues):
                mark = "▶" if i == self.at else "   "
                box.insert("end", f"{mark} {i + 1}.  [{c['screen']}]  {ICONS[c['kind']]}   {self.describe(c)}")
            if select is not None and 0 <= select < len(self.cues):
                box.selection_set(select)
                box.see(select)

    def save(self):
        try:
            safe_store.write_text(self.file, json.dumps(self.cues, indent=2))
        except OSError as e:
            print("cue list not saved:", e)

    def toggle_record(self):
        self.recording, self.at = not self.recording, -1
        self.refresh()

    def selected(self):
        for box in sorted(self.boxes(), key=lambda b: b is not self.active):   # the one clicked last first
            chosen = box.curselection()
            if chosen:
                return chosen[0]

    def move(self, step):
        i = self.selected()
        if i is None or not 0 <= i + step < len(self.cues):
            return
        self.cues[i], self.cues[i + step] = self.cues[i + step], self.cues[i]
        self.at = -1
        self.save()
        self.refresh(i + step)

    def remove(self):
        i = self.selected()
        if i is not None:
            del self.cues[i]
            self.at = -1
            self.save()
            self.refresh(min(i, len(self.cues) - 1))

    def clear(self):
        if self.ui.messagebox.askyesno("Cue list", "Remove all cues?", parent=self.root):
            self.cues, self.held, self.at, self.recording = [], [], -1, True
            self.seen = {}                      # what is on screen now gets recorded again at once
            self.save()
            self.refresh()

    def run_selected(self):
        i = self.selected()
        if i is not None:
            self.run(i)

    def next(self):
        if self.at + 1 < len(self.cues):
            self.run(self.at + 1)

    def run(self, i):
        if self.play(self.cues[i]):
            self.at = i
        self.refresh(i)

    def play(self, c, quiet=False):
        app = self.app
        self.quiet[c["screen"]] = time.time() + 2
        kind, d = c["kind"], c["data"]
        if kind == "camera":
            # switches the camera only: a cue never starts or stops recording or Facebook Live
            self.camera(program=d.get("program"), camera=d.get("camera"))
            return True
        mon = next((m for m in app.mons if m.idx == c["screen"]), None)
        here = app.controller_monitor()
        if mon is None or (here and here.idx == mon.idx) or ("path" in d and not Path(d["path"]).is_file()):
            if not quiet:
                self.dialog("Cue not run", [(False, "The screen or file for this cue is not available.")])
            return False
        same_show = (app.ppt_ctl is not None and app.ppt_mon.idx == mon.idx and app.ppt_path == d.get("path"))
        if kind == "ppt":
            if not same_show:
                app.show_powerpoint(mon, d["path"])
            app.ppt_cmd("goto", d["slide"])
        elif kind == "close":
            if app.ppt_ctl is not None and app.ppt_mon.idx == mon.idx:
                app.stop_ppt()
            app.close_display(mon.idx)
        elif kind == "media":
            app.play_media(mon, d["path"], d["type"])
        elif kind == "timer":
            app.set_time(d["seconds"])
            app.show(mon, "timer")
            app.toggle()
        elif kind == "lyrics":
            app.show(mon, "lyrics", d["arg"])
            app.lyrics_page = app.windows[mon.idx].lyrics_page = d["page"]
        elif kind == "scripture":
            app.show(mon, "scripture", dict(d["arg"]))
        else:
            app.show(mon, kind, d.get("text"))
        return True
