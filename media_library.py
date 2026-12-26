"""Media Library: one place for pictures, videos and music, with categories, playlists,
search, favorites, thumbnails and recently used files.

The library only remembers where the files are. It never copies, moves or deletes them."""
import hashlib
import json
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageDraw, ImageOps, ImageTk

KINDS = ("video", "audio", "image")
TYPE_CHOICES = {"All types": None, "Video": "video", "Audio": "audio", "Images": "image"}
THUMB = (96, 54)
RECENT_LIMIT = 30
IMAGE_SECONDS = 10      # how long a picture stays up when a playlist auto-plays


def key_of(path):
    return os.path.normpath(os.path.abspath(str(path)))


class Library:
    """The saved data, without any window."""

    def __init__(self, path):
        self.path = Path(path)
        self.items, self.categories, self.playlists = {}, [], {}
        self.auto_next = False
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = dict(raw.get("items", {}))
            self.categories = list(raw.get("categories", []))
            self.playlists = dict(raw.get("playlists", {}))
            self.auto_next = bool(raw.get("auto_next", False))
        except FileNotFoundError:
            pass
        except Exception as e:          # keep the damaged file instead of saving over it
            print("media library:", e)
            try:
                os.replace(self.path, self.path.with_name(f"{self.path.stem}.damaged-{int(time.time())}.json"))
            except OSError:
                pass

    def save(self):
        data = dict(items=self.items, categories=self.categories, playlists=self.playlists,
                    auto_next=self.auto_next)
        try:
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError as e:
            print("media library save:", e)

    def add(self, path):
        """True if the file is new to the library."""
        path = key_of(path)
        if path in self.items:
            return False
        self.items[path] = {"category": "", "favorite": False, "used": 0}
        return True

    def mark_used(self, path):
        self.add(path)
        self.items[key_of(path)]["used"] = time.time()
        self.save()

    def remove(self, path):
        self.items.pop(path, None)
        for name, files in self.playlists.items():
            self.playlists[name] = [f for f in files if f != path]

    def rename_group(self, kind, old, new):
        if kind == "category":
            self.categories = [new if c == old else c for c in self.categories]
            for item in self.items.values():
                if item["category"] == old:
                    item["category"] = new
        else:
            self.playlists = {new if n == old else n: f for n, f in self.playlists.items()}

    def delete_group(self, kind, name):
        if kind == "category":
            self.categories.remove(name)
            for item in self.items.values():
                if item["category"] == name:
                    item["category"] = ""
        else:
            self.playlists.pop(name, None)

    def find(self, view, text="", kind=None, kind_of=None):
        """view is ("all", ""), ("favorites", ""), ("recent", ""), ("category", name) or ("playlist", name)."""
        where, name = view
        if where == "playlist":
            paths = [p for p in self.playlists.get(name, []) if p in self.items]   # in playlist order
        elif where == "recent":
            used = [p for p in self.items if self.items[p]["used"]]
            paths = sorted(used, key=lambda p: -self.items[p]["used"])[:RECENT_LIMIT]
        else:
            paths = sorted(self.items, key=lambda p: os.path.basename(p).lower())
            if where == "favorites":
                paths = [p for p in paths if self.items[p]["favorite"]]
            elif where == "category":
                paths = [p for p in paths if self.items[p]["category"] == name]
        words = text.lower().split()
        return [p for p in paths
                if (not kind or kind_of(p) == kind)
                and all(w in f"{os.path.basename(p)} {self.items[p]['category']}".lower() for w in words)]


def get_library(app, ui):
    if getattr(app, "media_lib", None) is None:
        app.media_lib = Library(ui.DATA_DIR / "media_library.json")
    return app.media_lib


# ---------- thumbnails ----------
def placeholder(kind):
    im = Image.new("RGB", THUMB, "#30343f")
    d = ImageDraw.Draw(im)
    if kind == "audio":                                         # a music note
        d.ellipse((35, 32, 47, 42), fill="#8fb0ff")
        d.line((46, 37, 46, 12, 60, 18), fill="#8fb0ff", width=3)
    elif kind == "video":                                       # a play triangle
        d.polygon((40, 16, 40, 38, 60, 27), fill="#8fb0ff")
    else:                                                       # a picture
        d.polygon((24, 42, 42, 20, 54, 34, 62, 26, 74, 42), fill="#8fb0ff")
    return im


def make_thumb(path, kind, folder):
    """Runs on a background thread. Returns a PIL image, saved on disk for next time."""
    try:
        info = os.stat(path)
        name = hashlib.sha1(f"{path}|{info.st_mtime_ns}|{info.st_size}".encode("utf-8")).hexdigest()
        cached = folder / f"{name}.png"
        if cached.exists():
            with Image.open(cached) as im:
                return im.convert("RGB")
        if kind == "image":
            with Image.open(path) as im:
                im.draft("RGB", (THUMB[0] * 2, THUMB[1] * 2))
                picture = ImageOps.exif_transpose(im).convert("RGB")
        elif kind == "video":
            import imageio_ffmpeg
            folder.mkdir(parents=True, exist_ok=True)
            for at in ("1", "0"):                               # very short clips have no frame at 1 s
                subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-ss", at, "-i", path, "-frames:v", "1",
                                "-vf", "scale=192:-2", str(cached)], capture_output=True, timeout=20,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if cached.exists():
                    break
            with Image.open(cached) as im:
                picture = im.convert("RGB")
        else:
            return placeholder(kind)
        picture = ImageOps.pad(picture, THUMB, color="black")
        folder.mkdir(parents=True, exist_ok=True)
        picture.save(cached)
        return picture
    except Exception as e:
        print("thumbnail:", os.path.basename(path), e)
        return placeholder(kind)


# ---------- playlist auto-play (called by App.media_loop) ----------
def advance(app, ui, w):
    """Show the next file of the running playlist. True if it did."""
    run = getattr(app, "media_queue", None)
    if not run:
        return False
    files, at, screen = run["files"], run["at"], run["screen"]
    if not w or w.mon.idx != screen or key_of(w.arg[0]) != files[at]:
        app.media_queue = None          # something else was sent to the screen
        return False
    for i in range(at + 1, len(files)):
        if os.path.isfile(files[i]):
            return play(app, ui, w.mon, files[i], dict(run, at=i))
    app.media_queue = None
    return False


def play(app, ui, mon, path, run=None):
    """Send a file to a screen and remember it as recently used."""
    kind = app.settings.kind_of(path)
    if kind not in KINDS:
        messagebox.showwarning("Media Library", "This file type is not in your supported formats (see Settings).")
        return False
    if not os.path.isfile(path):
        messagebox.showwarning("Media Library", f"The file was moved or deleted:\n{path}")
        return False
    app.media_queue = None
    if not app.play_media(mon, path, kind):
        return False
    if run:
        run["since"] = time.time()
        app.media_queue = run
    window = getattr(app, "library_window", None)
    if window and window.win.winfo_exists():
        window.refresh()
    return True


# ---------- the window ----------
class LibraryWindow:
    def __init__(self, app, ui):
        self.app, self.ui, self.lib = app, ui, get_library(app, ui)
        self.view = ("all", "")
        self.photos, self.rows, self.views = {}, {}, []
        self.wanted, self.done = queue.Queue(), queue.Queue()
        self.asked = set()
        self._search_job = None

        win = self.win = tk.Toplevel(app.root)
        win.title("Media Library – Tanghal Deck")
        win.configure(bg=ui.BG)
        width, height = min(1040, win.winfo_screenwidth() - 60), min(660, win.winfo_screenheight() - 100)
        win.geometry(f"{width}x{height}")
        win.minsize(min(720, width), min(420, height))
        self.build()
        self.refresh_sidebar()
        self.refresh()
        threading.Thread(target=self.thumb_worker, daemon=True).start()
        win.bind("<Destroy>", lambda e: e.widget is win and self.wanted.put(None))
        self.poll()

    def build(self):
        ui, app, win = self.ui, self.app, self.win
        style = ttk.Style(win)
        style.configure("Media.Treeview", background=ui.CARD, fieldbackground=ui.CARD, foreground=ui.FG,
                        rowheight=THUMB[1] + 8, borderwidth=0, font=(ui.UI_FONT, 10))
        style.configure("Media.Treeview.Heading", background=ui.PANEL, foreground=ui.MUTED, relief="flat")
        style.map("Media.Treeview", background=[("selected", ui.ROW_CUR)], foreground=[("selected", ui.FG)])

        top = tk.Frame(win, bg=ui.PANEL)
        top.pack(fill="x")
        tk.Label(top, text="Search", bg=ui.PANEL, fg=ui.MUTED).pack(side="left", padx=(12, 6), pady=10)
        self.search = tk.StringVar(win)
        entry = tk.Entry(top, textvariable=self.search, bg=ui.INPUT, fg=ui.FG, insertbackground=ui.FG,
                         relief="flat", font=(ui.UI_FONT, 11), width=18)
        entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.search.trace_add("write", lambda *_: self.search_changed())
        self.type_box = ttk.Combobox(top, values=list(TYPE_CHOICES), state="readonly", width=11)
        self.type_box.set("All types")
        self.type_box.pack(side="left", padx=8)
        self.type_box.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        app.btn(top, "＋ Add files", self.add_files, small=True, primary=True).pack(side="left")
        app.btn(top, "＋ Add folder", self.add_folder, small=True).pack(side="left", padx=(6, 12))

        # bottom bars are packed before the list, so a small window never hides them
        show = tk.Frame(win, bg=ui.PANEL)
        show.pack(side="bottom", fill="x")
        tk.Label(show, text="Show on", bg=ui.PANEL, fg=ui.MUTED).pack(side="left", padx=(12, 6), pady=10)
        self.screen_box = ttk.Combobox(show, state="readonly", width=24, postcommand=self.fill_screens)
        self.screen_box.pack(side="left")
        app.btn(show, "►  Show", self.show_selected, primary=True).pack(side="left", padx=8)
        self.auto = tk.BooleanVar(win, value=self.lib.auto_next)
        app.switch(show, "Auto-play next (playlists)", self.auto, self.auto_changed).pack(side="right", padx=12)
        self.fill_screens()

        acts = tk.Frame(win, bg=ui.BG)
        acts.pack(side="bottom", fill="x", padx=12, pady=6)
        app.btn(acts, "★ Favorite", self.toggle_favorite, small=True).pack(side="left")
        for text, kind in (("Category ▾", "category"), ("Add to playlist ▾", "playlist")):
            b = app.btn(acts, text, None, small=True)
            b.config(command=lambda b=b, k=kind: self.popup(self.group_menu(k), b))
            b.pack(side="left", padx=(6, 0))
        self.up_btn = app.btn(acts, "▲ Up", lambda: self.move(-1), small=True)
        self.down_btn = app.btn(acts, "▼ Down", lambda: self.move(1), small=True)
        app.btn(acts, "Remove", self.remove_selected, small=True, danger=True).pack(side="right")

        body = tk.Frame(win, bg=ui.BG)
        body.pack(fill="both", expand=True)
        side = tk.Frame(body, bg=ui.PANEL)
        side.pack(side="left", fill="y")
        add = tk.Frame(side, bg=ui.PANEL)
        add.pack(side="bottom", fill="x", padx=6, pady=6)
        app.btn(add, "＋ Category", lambda: self.new_group("category"), small=True).pack(fill="x")
        app.btn(add, "＋ Playlist", lambda: self.new_group("playlist"), small=True).pack(fill="x", pady=(4, 0))
        self.side = tk.Listbox(side, width=24, bg=ui.PANEL, fg=ui.FG, selectbackground=ui.ACCENT,
                               selectforeground=ui.ON_ACCENT, relief="flat", highlightthickness=0,
                               activestyle="none", exportselection=False, font=(ui.UI_FONT, 10))
        self.side.pack(fill="both", expand=True, padx=6, pady=6)
        self.side.bind("<<ListboxSelect>>", self.side_picked)
        self.side.bind("<Button-3>", self.side_menu)

        self.status = tk.Label(body, bg=ui.BG, fg=ui.MUTED, anchor="w", font=(ui.UI_FONT, 9))
        self.status.pack(side="bottom", fill="x", padx=12)
        bar = ttk.Scrollbar(body, orient="vertical")
        bar.pack(side="right", fill="y")
        tree = self.tree = ttk.Treeview(body, style="Media.Treeview", columns=("type", "category"),
                                        selectmode="extended", yscrollcommand=bar.set)
        bar.config(command=tree.yview)
        tree.heading("#0", text="Name", anchor="w")
        tree.heading("type", text="Type", anchor="w")
        tree.heading("category", text="Category", anchor="w")
        tree.column("#0", width=480, minwidth=240)
        tree.column("type", width=70, stretch=False)
        tree.column("category", width=130, stretch=False)
        tree.pack(fill="both", expand=True)
        tree.bind("<Double-1>", lambda e: tree.identify_row(e.y) and self.show_selected())
        tree.bind("<Return>", lambda e: self.show_selected())
        tree.bind("<Button-3>", self.row_menu)

    # ----- lists -----
    def refresh_sidebar(self):
        self.views = [("all", ""), ("favorites", ""), ("recent", ""), None]
        labels = ["All media", "★  Favorites", "Recently used", "CATEGORIES"]
        for name in self.lib.categories:
            self.views.append(("category", name))
            labels.append(f"   {name}")
        self.views.append(None)
        labels.append("PLAYLISTS")
        for name in self.lib.playlists:
            self.views.append(("playlist", name))
            labels.append(f"   {name}")
        self.side.delete(0, "end")
        for i, label in enumerate(labels):
            self.side.insert("end", label)
            if self.views[i] is None:
                self.side.itemconfig(i, fg=self.ui.MUTED, selectforeground=self.ui.MUTED,
                                     selectbackground=self.ui.PANEL)
        if self.view not in self.views:
            self.view = ("all", "")
        self.side.selection_set(self.views.index(self.view))

    def side_picked(self, _=None):
        pick = self.side.curselection()
        if pick and self.views[pick[0]]:
            self.view = self.views[pick[0]]
            self.refresh()

    def search_changed(self):
        if self._search_job:
            self.win.after_cancel(self._search_job)
        self._search_job = self.win.after(200, self.refresh)

    def refresh(self):
        self._search_job = None
        keep = set(self.selected())
        kind_of = self.app.settings.kind_of
        paths = self.lib.find(self.view, self.search.get(), TYPE_CHOICES[self.type_box.get()], kind_of)
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        for n, path in enumerate(paths):
            item, kind, row = self.lib.items[path], kind_of(path) or "image", str(n)
            name = ("★ " if item["favorite"] else "") + os.path.basename(path)
            if not os.path.isfile(path):
                name += "   (missing)"
            if path not in self.photos:
                self.photos[path] = ImageTk.PhotoImage(placeholder(kind), master=self.win)
                if path not in self.asked and os.path.isfile(path):
                    self.asked.add(path)
                    self.wanted.put((path, kind))
            self.tree.insert("", "end", iid=row, text=f"  {name}", image=self.photos[path],
                             values=(kind.title(), item["category"]))
            self.rows[row] = path
        self.tree.selection_set([r for r, p in self.rows.items() if p in keep])
        hint = "" if self.lib.items else "  –  start with “Add files” or “Add folder”"
        self.status.config(text=f"{len(paths)} file{'' if len(paths) == 1 else 's'}{hint}")
        for button in (self.up_btn, self.down_btn):
            if self.view[0] == "playlist":
                button.pack(side="left", padx=(6, 0))
            else:
                button.pack_forget()

    def selected(self):
        return [self.rows[r] for r in self.tree.selection() if r in self.rows]

    def thumb_worker(self):
        folder = self.ui.DATA_DIR / "media_thumbs"
        while True:
            job = self.wanted.get()
            if job is None:
                return
            self.done.put((job[0], make_thumb(job[0], job[1], folder)))

    def poll(self):
        """Tk pictures may only be made on this thread, so the finished thumbnails are collected here."""
        if not self.win.winfo_exists():
            return
        for _ in range(20):
            try:
                path, picture = self.done.get_nowait()
            except queue.Empty:
                break
            photo = self.photos[path] = ImageTk.PhotoImage(picture, master=self.win)
            for row, p in self.rows.items():
                if p == path:
                    self.tree.item(row, image=photo)
        self.win.after(150, self.poll)

    # ----- adding and removing -----
    def add_paths(self, paths):
        wanted = [p for p in paths if self.app.settings.kind_of(p) in KINDS]
        new = sum(self.lib.add(p) for p in wanted)
        where, name = self.view                     # new files join the list that is open
        for p in map(key_of, wanted):
            if where == "category":
                self.lib.items[p]["category"] = name
            elif where == "favorites":
                self.lib.items[p]["favorite"] = True
            elif where == "playlist" and p not in self.lib.playlists[name]:
                self.lib.playlists[name].append(p)
        if where == "recent":
            self.view = ("all", "")
            self.refresh_sidebar()
        self.lib.save()
        self.search.set("")
        self.refresh()
        self.status.config(text=f"Added {new} new file{'' if new == 1 else 's'}.")

    def start_folder(self):
        s = self.app.settings
        for folder in (s.get("last_media_dir"), s.get("media_folder")):
            if folder and os.path.isdir(folder):
                return {"initialdir": folder}
        return {}

    def add_files(self):
        s = self.app.settings
        paths = filedialog.askopenfilenames(
            parent=self.win, title="Add media",
            filetypes=[("All files", ("*.*",)), ("All supported files", s.pattern_list(*KINDS))],
            **self.start_folder())
        if paths:
            self.add_paths(self.win.tk.splitlist(paths))

    def add_folder(self):
        folder = filedialog.askdirectory(parent=self.win, title="Add all media in a folder", **self.start_folder())
        if not folder:
            return
        self.win.config(cursor="watch")
        self.win.update_idletasks()
        try:
            self.add_paths([os.path.join(root, f) for root, _, files in os.walk(folder) for f in sorted(files)])
        finally:
            self.win.config(cursor="")

    def remove_selected(self):
        paths = self.selected()
        if not paths:
            return
        where, name = self.view
        if where == "playlist":
            self.lib.playlists[name] = [p for p in self.lib.playlists[name] if p not in paths]
        elif messagebox.askyesno("Media Library", f"Remove {len(paths)} file(s) from the library?\n\n"
                                 "The files stay on your computer.", parent=self.win):
            for p in paths:
                self.lib.remove(p)
        else:
            return
        self.lib.save()
        self.refresh()

    # ----- favorites, categories, playlists -----
    def toggle_favorite(self):
        paths = self.selected()
        on = not all(self.lib.items[p]["favorite"] for p in paths)
        for p in paths:
            self.lib.items[p]["favorite"] = on
        self.lib.save()
        self.refresh()

    def move(self, step):
        paths = self.selected()
        if self.view[0] != "playlist" or len(paths) != 1:
            return
        files = self.lib.playlists[self.view[1]]
        shown = [self.rows[r] for r in self.tree.get_children()]   # a search may hide some entries
        i = shown.index(paths[0]) + step
        if 0 <= i < len(shown):
            a, b = files.index(paths[0]), files.index(shown[i])
            files[a], files[b] = files[b], files[a]
            self.lib.save()
            self.refresh()

    def ask_name(self, kind, old=""):
        name = simpledialog.askstring("Media Library", f"Name of the {kind}:", initialvalue=old, parent=self.win)
        name = (name or "").strip()
        taken = self.lib.categories if kind == "category" else self.lib.playlists
        if name and name != old and name in taken:
            messagebox.showinfo("Media Library", f"There is already a {kind} named “{name}”.", parent=self.win)
            return ""
        return name

    def new_group(self, kind):
        name = self.ask_name(kind)
        if not name:
            return ""
        if kind == "category":
            self.lib.categories.append(name)
        else:
            self.lib.playlists[name] = []
        self.lib.save()
        self.refresh_sidebar()
        return name

    def assign(self, kind, name, paths):
        if name is None:
            name = self.new_group(kind)
            if not name:
                return
        for p in paths:
            if kind == "category":
                self.lib.items[p]["category"] = name
            elif p not in self.lib.playlists[name]:
                self.lib.playlists[name].append(p)
        self.lib.save()
        self.refresh()

    def menu(self, parent=None):
        ui = self.ui
        return tk.Menu(parent or self.win, tearoff=0, bg=ui.CARD, fg=ui.FG, activebackground=ui.ACCENT,
                       activeforeground=ui.ON_ACCENT)

    def popup(self, menu, widget):
        menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def group_menu(self, kind, parent=None):
        menu, paths = self.menu(parent), self.selected()
        state = "normal" if paths else "disabled"
        for name in (self.lib.categories if kind == "category" else self.lib.playlists):
            menu.add_command(label=name, state=state, command=lambda n=name: self.assign(kind, n, paths))
        if kind == "category":
            menu.add_command(label="No category", state=state, command=lambda: self.assign(kind, "", paths))
        menu.add_separator()
        menu.add_command(label=f"New {kind}…", command=lambda: self.assign(kind, None, paths))
        return menu

    def row_menu(self, e):
        row = self.tree.identify_row(e.y)
        if not row:
            return
        if row not in self.tree.selection():
            self.tree.selection_set(row)
        menu = self.menu()
        menu.add_command(label="Show", command=self.show_selected)
        menu.add_command(label="Favorite on/off", command=self.toggle_favorite)
        menu.add_cascade(label="Category", menu=self.group_menu("category", menu))
        menu.add_cascade(label="Add to playlist", menu=self.group_menu("playlist", menu))
        menu.add_separator()
        menu.add_command(label="Remove", command=self.remove_selected)
        menu.tk_popup(e.x_root, e.y_root)

    def side_menu(self, e):
        i = self.side.nearest(e.y)
        view = self.views[i] if 0 <= i < len(self.views) else None
        if not view or view[0] not in ("category", "playlist"):
            return
        kind, old = view

        def rename():
            new = self.ask_name(kind, old)
            if new and new != old:
                self.lib.rename_group(kind, old, new)
                self.view = (kind, new)
                self.done_editing()

        def delete():
            if messagebox.askyesno("Media Library", f"Delete the {kind} “{old}”?\nThe files are kept.",
                                   parent=self.win):
                self.lib.delete_group(kind, old)
                self.done_editing()
        menu = self.menu()
        menu.add_command(label="Rename…", command=rename)
        menu.add_command(label="Delete", command=delete)
        menu.tk_popup(e.x_root, e.y_root)

    def done_editing(self):
        self.lib.save()
        self.refresh_sidebar()
        self.refresh()

    # ----- showing -----
    def screens(self):
        here = self.app.controller_monitor()
        return [m for m in self.app.mons if not here or m.idx != here.idx]

    def fill_screens(self, prefer=None):
        mons = self.screens()
        names = [f"{m.idx}: {self.app.display_name(m)}" for m in mons]
        old = self.screen_box.get()
        self.screen_box.config(values=names)
        if prefer is not None:
            old = next((n for n, m in zip(names, mons) if m.idx == prefer.idx), old)
        self.screen_box.set(old if old in names else names[0] if names else "")

    def auto_changed(self):
        self.lib.auto_next = bool(self.auto.get())
        self.lib.save()

    def show_selected(self):
        paths = self.selected()
        if not paths:
            self.status.config(text="Select a file first.")
            return
        picked = self.screen_box.get().split(":")[0]
        mon = next((m for m in self.screens() if str(m.idx) == picked), None)
        if not mon:
            messagebox.showinfo("Media Library", "No other display found. Connect a monitor or projector, "
                                "or use Test mode.", parent=self.win)
            return
        run = None
        if self.view[0] == "playlist":
            files = list(self.lib.playlists[self.view[1]])
            run = dict(files=files, at=files.index(paths[0]), screen=mon.idx)
        play(self.app, self.ui, mon, paths[0], run)


def open_library(app, ui, mon=None):
    window = getattr(app, "library_window", None)
    if window is None or not window.win.winfo_exists():
        window = app.library_window = LibraryWindow(app, ui)
    else:
        window.win.deiconify()
        window.refresh()
    window.fill_screens(mon)
    window.win.lift()
    window.win.focus_force()
    return window
