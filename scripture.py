"""Scripture library: search Bible versions and present verses on a display."""
import csv, json, re, sys, xml.etree.ElementTree as ET
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, font as tkfont, messagebox, simpledialog, ttk

BOOKS = ("Genesis,Exodus,Leviticus,Numbers,Deuteronomy,Joshua,Judges,Ruth,1 Samuel,2 Samuel,1 Kings,2 Kings,"
 "1 Chronicles,2 Chronicles,Ezra,Nehemiah,Esther,Job,Psalms,Proverbs,Ecclesiastes,Song of Solomon,Isaiah,Jeremiah,"
 "Lamentations,Ezekiel,Daniel,Hosea,Joel,Amos,Obadiah,Jonah,Micah,Nahum,Habakkuk,Zephaniah,Haggai,Zechariah,Malachi,"
 "Matthew,Mark,Luke,John,Acts,Romans,1 Corinthians,2 Corinthians,Galatians,Ephesians,Philippians,Colossians,"
 "1 Thessalonians,2 Thessalonians,1 Timothy,2 Timothy,Titus,Philemon,Hebrews,James,1 Peter,2 Peter,1 John,2 John,"
 "3 John,Jude,Revelation").split(",")
ALIASES = {"gn": 0, "ex": 1, "ps": 18, "awit": 18, "mga awit": 18, "kawikaan": 19, "mt": 39, "mateo": 39, "mk": 40,
 "marcos": 40, "lk": 41, "lucas": 41, "jn": 42, "juan": 42, "gawa": 43, "roma": 44, "php": 49, "jas": 58,
 "santiago": 58, "pahayag": 65, "isaias": 22, "1 juan": 61, "1 corinto": 45, "2 corinto": 46}
DEFAULT_STYLE = {"font": "Segoe UI", "font_size": 48, "text_color": "#ffffff", "background": "#0b1026",
                 "width": 85, "height": 75, "align": "center", "bg_media": "",
                 "brightness": 100, "contrast": 100, "saturation": 100,
                 "softness": 0, "effect_opacity": 100, "motion_speed": 100}
ALIGNMENTS = ("left", "center", "right", "justify")

def find_book(name):
    name = " ".join(name.casefold().replace(".", "").split())
    if name in ALIASES:
        return ALIASES[name]
    flat = name.replace(" ", "")
    return next((i for i, b in enumerate(BOOKS) if flat and b.casefold().replace(" ", "").startswith(flat)), None)

def search(bibles, query, limit=300):
    """bibles: {version: books}. Returns [(version, book, chapter, verse, text)], numbers 0-based."""
    query = query.strip()
    m = re.fullmatch(r"(.+?)\s*(\d+)(?:(?:\s*:\s*|\s+)(\d+)(?:\s*[-–]\s*(\d+))?)?", query)
    book = find_book(m.group(1)) if m else find_book(query) if len(query) > 3 else None
    out = []
    if m and book is not None:
        ch = int(m.group(2)) - 1
        first = int(m.group(3) or 1)
        last = int(m.group(4) or m.group(3) or 999)
        if book in (30, 56, 62, 63, 64) and not m.group(3):     # one-chapter books: "Jude 3" is a verse
            ch, first, last = 0, ch + 1, ch + 1
        for name, books in bibles.items():
            if book < len(books) and 0 <= ch < len(books[book]):
                out += [(name, book, ch, v, t) for v, t in enumerate(books[book][ch]) if first <= v + 1 <= last and t]
        return out[:limit]
    words = query.casefold().strip('"')
    words = [words] if query.startswith('"') else words.split()
    if not words:
        return out
    for name, books in bibles.items():
        found = 0
        for b, chapters in enumerate(books):
            for c, verses in enumerate(chapters):
                for v, t in enumerate(verses):
                    if found < limit and all(w in t.casefold() for w in words):
                        out.append((name, b, c, v, t))
                        found += 1
    return out

def _from_rows(rows):
    books = [[] for _ in BOOKS]
    for b, c, v, text in rows:
        if b is None or not (0 <= b < 66 and c > 0 and v > 0):
            continue
        while len(books[b]) < c:
            books[b].append([])
        verses = books[b][c - 1]
        verses += [""] * (v - len(verses))
        verses[v - 1] = " ".join(text.split())
    if not any(books):
        raise ValueError("No verses were recognised in this file.")
    return books

def read_bible(path):
    """Zefania XML, CSV/TSV (book,chapter,verse,text) or JSON (66 books, each with a list of chapters)."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".xml":
        rows = []
        for book in ET.parse(path).getroot().iter("BIBLEBOOK"):
            for ch in book.iter("CHAPTER"):
                for vs in ch.iter("VERS"):
                    text = (vs.text or "") + "".join(
                        ("" if x.tag == "NOTE" else "".join(x.itertext())) + (x.tail or "") for x in vs)
                    rows.append((int(book.get("bnumber")) - 1, int(ch.get("cnumber")), int(vs.get("vnumber")), text))
        return _from_rows(rows)
    raw = path.read_text(encoding="utf-8-sig")
    if ext == ".json":
        data = json.loads(raw)
        data = data["books"] if isinstance(data, dict) else data
        if len(data) != 66:
            raise ValueError("The JSON file must list all 66 books.")
        return [b["chapters"] if isinstance(b, dict) else b for b in data]
    rows = []
    for r in csv.reader(raw.splitlines(), delimiter="\t" if ext == ".tsv" else ","):
        if len(r) >= 4 and r[1].strip().isdigit() and r[2].strip().isdigit():
            b = int(r[0]) - 1 if r[0].strip().isdigit() else find_book(r[0])
            rows.append((b, int(r[1]), int(r[2]), ",".join(r[3:])))
    return _from_rows(rows)

def _block(cv, text, font, color, left, width, align, tag):
    """Draw wrapped text with its top at y=0."""
    if align != "justify":      # Tk handles these three itself
        x, anchor = {"left": (left, "nw"), "right": (left + width, "ne")}.get(align, (left + width / 2, "n"))
        cv.create_text(x, 0, text=text, width=width, justify=align, anchor=anchor, fill=color, font=font, tags=tag)
        return
    f = tkfont.Font(root=cv, font=font)     # full justification: place the words one by one
    space, y = f.measure(" "), 0
    for paragraph in text.split("\n"):
        lines = [[]]
        for word in paragraph.split():
            if lines[-1] and f.measure(" ".join(lines[-1] + [word])) > width:
                lines.append([])
            lines[-1].append(word)
        for i, words in enumerate(lines):
            gap = space
            if i < len(lines) - 1 and len(words) > 1:      # the last line stays left-aligned
                gap = (width - sum(f.measure(w) for w in words)) / (len(words) - 1)
            x = left
            for word in words:
                cv.create_text(x, y, text=word, anchor="nw", fill=color, font=font, tags=tag)
                x += f.measure(word) + gap
            y += f.metrics("linespace")

def remember(file, **changes):
    """Save the last used verse so the library can show it again."""
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.update(changes)
    try:
        file.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass

def parse_ref(ref):
    """'John 3:16 (KJV)' -> (version, book, chapter, verse); None for a slide with several verses."""
    m = re.fullmatch(r"(.+) (\d+):(\d+) \((.+)\)", ref)
    if m and m[1] in BOOKS:
        return m[4], BOOKS.index(m[1]), int(m[2]) - 1, int(m[3]) - 1

def backdrop(style):
    """Black behind a picture or video, so the old color never flashes while it loads."""
    return "#000000" if style.get("bg_media") else style["background"]

def animate(app, cv, owner, style, live=lambda: None):
    """Keep the picture or moving background playing behind the verse."""
    ui = sys.modules[type(app).__module__]
    job = [None]

    def tick():
        cfg = dict(style())
        w, h = cv.winfo_width(), cv.winfo_height()
        shown = w > 1 and ui.draw_moving_background(owner, cv, cfg, w, h, backdrop(cfg), "verse_bg_photo",
                    shade=True, borrow=getattr(live(), "_moving_bg", None))
        if shown:
            cv.tag_lower("movingbg")
        else:
            cv.delete("movingbg")
        job[0] = cv.after(33 if cfg.get("bg_media") else 300, tick)

    def stop(_):
        if job[0]:
            cv.after_cancel(job[0])
        if getattr(owner, "_moving_bg", None):
            owner._moving_bg.stop()
    cv.bind("<Destroy>", stop)
    tick()

def draw(cv, slide, style, w, h):
    cv.delete("body", "ref")        # the background picture stays
    cv.configure(bg=backdrop(style))
    text, ref = slide
    bw, bh = w * style["width"] / 100, h * style["height"] / 100
    left, align = (w - bw) / 2, style.get("align", "center")
    size = max(6, int(style["font_size"] * h / 720))
    while True:     # the chosen size, made smaller only if a long passage would not fit
        _block(cv, text, (style["font"], -size, "bold"), style["text_color"], left, bw, align, "body")
        _block(cv, ref, (style["font"], -max(6, int(size * .6))), style["text_color"], left, bw,
               "left" if align == "justify" else align, "ref")
        a, b = cv.bbox("body") or (0, 0, 0, 0), cv.bbox("ref") or (0, 0, 0, 0)
        th, rh = a[3] - a[1], b[3] - b[1]
        total = th + rh + size // 2
        if (total <= bh and a[2] - a[0] <= bw + 8) or size <= 6:
            break
        cv.delete("body", "ref")
        size = max(6, int(size * .92))
    top = (h - total) / 2
    cv.move("body", 0, top - a[1])
    cv.move("ref", 0, top + th + size // 2 - b[1])

def attach(display):
    """Build the projector view inside a DisplayWindow."""
    cv = tk.Canvas(display.win, bg="black", highlightthickness=0, bd=0)
    cv.place(x=0, y=0, relwidth=1, relheight=1)

    def redraw(*_):
        a = display.arg
        draw(cv, a["slides"][a["index"]], a["style"], max(1, cv.winfo_width()), max(1, cv.winfo_height()))

    def step(d):
        a = display.arg
        a["index"] = max(0, min(len(a["slides"]) - 1, a["index"] + d))
        redraw()
        pick = parse_ref(a["slides"][a["index"]][1])
        if pick:
            ui = sys.modules[type(display.app).__module__]
            remember(ui.DATA_DIR / "scripture_last.json", picked=[pick])
            lib = getattr(display.app, "scripture_libs", {}).get(display.mon.idx)
            if lib and lib.win.winfo_exists():
                lib.follow(pick)        # the library window moves with the display
    display.redraw_scripture, display.step_scripture = redraw, step
    cv.bind("<Configure>", redraw)
    for key, d in (("<Right>", 1), ("<space>", 1), ("<Left>", -1)):
        display.win.bind(key, lambda e, d=d: step(d))
    animate(display.app, cv, display, lambda: display.arg["style"])

class Library:
    def __init__(self, app, mon):
        self.app, self.mon = app, mon
        ui = sys.modules[type(app).__module__]      # the main program: theme colours and folders
        self.user_dir = ui.DATA_DIR / "my_bibles"
        self.style_file = ui.DATA_DIR / "scripture_style.json"
        self.last_file = ui.DATA_DIR / "scripture_last.json"
        self.custom_file = ui.DATA_DIR / "custom_scriptures.json"
        self.custom_verses = []
        try:
            loaded = json.loads(self.custom_file.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                self.custom_verses = [x for x in loaded if isinstance(x, dict) and x.get("text", "").strip()]
        except (OSError, ValueError):
            pass
        self.style = dict(DEFAULT_STYLE)
        try:
            self.style.update(json.loads(self.style_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.bibles, self.results = {}, []
        for folder in (Path(__file__).parent / "bibles", self.user_dir):
            for f in sorted(folder.glob("*.json")):
                try:
                    self.bibles[f.stem] = read_bible(f)
                except Exception as e:
                    print("Could not load", f, e)
        win = self.win = tk.Toplevel(app.root)
        win.title(f"Scripture Library – {app.display_name(mon)}")
        win.configure(bg=ui.BG)
        top = tk.Frame(win, bg=ui.BG)
        top.pack(fill="x", padx=10, pady=8)
        self.query = tk.StringVar()
        entry = tk.Entry(top, textvariable=self.query, bg=ui.INPUT, fg=ui.FG, insertbackground=ui.FG,
                         font=(ui.UI_FONT, 13), relief="flat", highlightthickness=2,
                         highlightbackground=ui.MUTED, highlightcolor=ui.ACCENT)
        entry.pack(side="left", fill="x", expand=True, ipady=4)
        entry.bind("<Return>", lambda e: self.run())
        placeholder = tk.Label(entry, text="Search Bible Verse", bg=ui.INPUT, fg=ui.MUTED, font=(ui.UI_FONT, 12),
                        cursor="xterm", bd=0)
        placeholder.bind("<Button-1>", lambda e: entry.focus_set())

        def show_hint(*_):      # an overlay, so the hint is never part of what gets searched
            if self.query.get():
                placeholder.place_forget()
            else:
                placeholder.place(x=8, rely=0.5, anchor="w")
        self.query.trace_add("write", show_hint)
        show_hint()
        self.version = ttk.Combobox(top, state="readonly", width=16)
        self.version.pack(side="left", padx=6)
        self.version.bind("<<ComboboxSelected>>", lambda e: self.change_version())
        app.btn(top, "Search", self.run, small=True, primary=True).pack(side="left")
        app.btn(top, "Import version…", self.import_version, small=True).pack(side="left", padx=(6, 0))
        app.btn(top, "Add Bible Verse…", self.add_custom_verse, small=True).pack(side="left", padx=(6, 0))
        self.fill_versions()
        tk.Label(win, text="Import version needs a Bible file saved on this computer: Zefania XML, CSV/TSV "
                 "(book, chapter, verse, text) or JSON (all 66 books). PDF and Word files will not work.",
                 bg=ui.BG, fg=ui.MUTED, font=(ui.UI_FONT, 9), anchor="e", justify="right",
                 wraplength=900).pack(fill="x", padx=10, pady=(0, 6))

        foot = tk.Frame(win, bg=ui.BG)
        foot.pack(fill="x", padx=10, pady=8, side="bottom")
        app.btn(foot, "Present", self.present, primary=True).pack(side="left")
        app.btn(foot, "◀ Previous", lambda: self.step(-1), small=True).pack(side="left", padx=6)
        app.btn(foot, "Next ▶", lambda: self.step(1), small=True).pack(side="left")
        self.edit_btn = app.btn(foot, "Edit Verse", self.edit_custom_verse, small=True)
        self.edit_btn.pack(side="left", padx=(8, 0))
        self.delete_btn = app.btn(foot, "Delete Verse", self.delete_custom_verse, small=True)
        self.delete_btn.pack(side="left", padx=(5, 0))
        self.edit_btn.config(state="disabled")
        self.delete_btn.config(state="disabled")
        app.btn(foot, "Default", self.reset_style, small=True).pack(side="right")
        self.status = tk.Label(foot, text="Try: John 3:16-18, Juan 3:16, Psalm 23, or words such as: faith hope love",
                               bg=ui.BG, fg=ui.MUTED, anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=10)
        stage_row = tk.Frame(win, bg=ui.BG)     # same stage screen as in Saved Lyrics, just above Present
        stage_row.pack(fill="x", padx=10, side="bottom")
        tk.Label(stage_row, text="Stage screen", bg=ui.BG, fg=ui.FG).pack(side="left")
        pick = self.stage_pick = ttk.Combobox(stage_row, state="readonly", width=26,
                                              postcommand=lambda: app.fill_stage_picker(pick, "scripture"))
        pick.bind("<<ComboboxSelected>>", lambda e: app.choose_stage_monitor(pick, win, "scripture"))
        pick.pack(side="left", padx=6)
        self.stage_start = app.btn(stage_row, "Start", lambda: app.start_stage(win, "scripture"), small=True, primary=True)
        self.stage_start.pack(side="left")
        self.stage_stop = app.btn(stage_row, "Stop", lambda: app.stop_stage("scripture"), small=True)
        self.stage_stop.pack(side="left", padx=(6, 0))
        app.fill_stage_picker(pick, "scripture")
        if not hasattr(app, "scripture_stage_rows"):     # every open library keeps its buttons in step
            app.scripture_stage_rows = []
        app.scripture_stage_rows.append((self.stage_start, self.stage_stop))
        main = tk.Frame(win, bg=ui.BG)
        main.pack(fill="both", expand=True, padx=10)
        # Stable horizontal splitter. The right settings panel tracks its actual
        # viewport width; its contents no longer force the pane wider than the window.
        panes = ttk.Panedwindow(main, orient="horizontal")
        panes.pack(fill="both", expand=True)
        left_panel = tk.Frame(panes, bg=ui.BG)
        side = tk.Frame(panes, bg=ui.BG, width=410)
        panes.add(left_panel, weight=4)
        panes.add(side, weight=1)

        view = tk.Canvas(side, bg=ui.BG, highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(side, orient="vertical", command=view.yview)
        view.configure(yscrollcommand=scroll.set)
        view.pack(side="left", fill="both", expand=True)
        right = tk.Frame(view, bg=ui.BG)
        right_window = view.create_window((0, 0), window=right, anchor="nw")

        def fit(_=None):
            viewport_w = max(1, view.winfo_width())
            requested_h = right.winfo_reqheight()
            view.itemconfigure(right_window, width=viewport_w)
            view.configure(scrollregion=(0, 0, viewport_w, requested_h))
            if requested_h > view.winfo_height() > 1:
                if not scroll.winfo_ismapped():
                    scroll.pack(side="right", fill="y")
            elif scroll.winfo_ismapped():
                scroll.pack_forget()
                view.yview_moveto(0)

        right.bind("<Configure>", fit)
        view.bind("<Configure>", fit)
        view.configure(yscrollincrement=24)

        def wheel(e):
            # bind_all outlives the window, so check that the scrollbar is still there
            if scroll.winfo_exists() and scroll.winfo_ismapped():
                view.yview_scroll(-1 if e.delta > 0 else 1, "units")
                return "break"
        view.bind_all("<MouseWheel>", wheel, add="+")
        self.list = tk.Listbox(left_panel, selectmode="extended", bg=ui.INPUT, fg=ui.FG,
                               activestyle="none", font=(ui.UI_FONT, 10),
                               exportselection=False, relief="flat")
        bar = ttk.Scrollbar(left_panel, command=self.list.yview)
        self.list.config(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.list.pack(side="left", fill="both", expand=True)
        self.list.bind("<<ListboxSelect>>", self.on_list_selection)
        self.list.bind("<Double-Button-1>", lambda e: self.present())

        self.cv = tk.Canvas(right, height=216, highlightthickness=1, cursor="sizing")
        self.cv.pack(fill="x", padx=6)
        self.cv.bind("<B1-Motion>", self.drag)
        self.cv.bind("<Configure>", lambda e: self.preview())
        tk.Label(right, text="Drag on the preview to resize the text area", bg=ui.BG, fg=ui.MUTED).pack()
        form = tk.Frame(right, bg=ui.BG)
        form.pack(fill="x", padx=8, pady=6)
        form.columnconfigure(1, weight=1)
        form.columnconfigure(0, weight=0)

        def label(row, text):
            tk.Label(form, text=text, bg=ui.BG, fg=ui.FG).grid(row=row, column=0, sticky="w", padx=(0, 8))
        label(0, "Font")
        family = self.family = ttk.Combobox(form, state="readonly", values=sorted(set(tkfont.families())))
        family.set(self.style["font"])
        family.grid(row=0, column=1, sticky="ew")
        family.bind("<<ComboboxSelected>>", lambda e: self.set_style("font", family.get()))
        self.scales = {}
        for row, (key, text, low, high) in enumerate((("font_size", "Font size", 20, 140),
                ("width", "Text width %", 30, 98), ("height", "Text height %", 20, 98)), 1):
            label(row, text)
            s = self.scales[key] = tk.Scale(form, from_=low, to=high, orient="horizontal", bg=ui.BG, fg=ui.FG,
                                            highlightthickness=0)
            s.set(self.style[key])
            s.config(command=lambda v, k=key: self.set_style(k, int(float(v))))
            s.grid(row=row, column=1, sticky="ew")
        for row, (key, text) in enumerate((("text_color", "Text color"), ("background", "Background")), 4):
            label(row, text)
            app.btn(form, "Choose…", lambda k=key: self.pick_color(k), small=True).grid(row=row, column=1, sticky="ew", pady=2)
        app.btn(form, "Browse…", self.pick_media, small=True).grid(row=6, column=1, sticky="ew", pady=2)
        self.media_name = tk.Label(form, bg=ui.BG, fg=ui.MUTED, width=1, anchor="w")
        self.media_name.grid(row=7, column=1, sticky="ew")
        self.show_media_name()

        label(8, "Alignment")
        align = self.align = ttk.Combobox(form, state="readonly", values=[x.title() for x in ALIGNMENTS])
        align.set(self.style["align"].title())
        align.grid(row=8, column=1, sticky="ew", pady=2)
        align.bind("<<ComboboxSelected>>", lambda e: self.set_style("align", align.get().lower()))

        # Background image/video tuning uses the same processing pipeline as the
        # app's other presentation backgrounds (Pillow/FFmpeg worker thread).
        bg_adjustments = tk.LabelFrame(right, text="Background Visual Adjustments",
                                       bg=ui.BG, fg=ui.FG, padx=8, pady=6)
        bg_adjustments.pack(fill="x", padx=2, pady=(10, 8))
        self.bg_scales = {}
        bg_specs = (
            ("Brightness", "brightness", 0, 200, "100 = normal"),
            ("Contrast", "contrast", 0, 200, "100 = normal"),
            ("Saturation", "saturation", 0, 200, "100 = normal"),
            ("Softness / Blur", "softness", 0, 100, "0 = sharp"),
            ("Background opacity", "effect_opacity", 0, 100, "100 = full"),
            ("Motion speed", "motion_speed", 25, 200, "100 = normal"),
        )
        for row, (caption, key, low, high, hint) in enumerate(bg_specs):
            line = tk.Frame(bg_adjustments, bg=ui.BG)
            line.grid(row=row, column=0, sticky="ew", pady=2)
            line.columnconfigure(1, weight=1)
            tk.Label(line, text=caption, bg=ui.BG, fg=ui.FG, width=19, anchor="w").grid(
                row=0, column=0, sticky="w", padx=(0, 8))
            scale = self.bg_scales[key] = tk.Scale(
                line, from_=low, to=high, orient="horizontal", bg=ui.BG, fg=ui.FG,
                highlightthickness=0, showvalue=True, resolution=1,
                command=lambda value, k=key: self.set_style(k, int(float(value))))
            scale.set(self.style.get(key, 100 if key != "softness" else 0))
            scale.grid(row=0, column=1, sticky="ew")
            tk.Label(line, text=hint, bg=ui.BG, fg=ui.MUTED, width=13, anchor="e").grid(
                row=0, column=2, sticky="e")
        bg_adjustments.columnconfigure(0, weight=1)

        win.update_idletasks()      # open big enough for everything, within the screen
        width = min(1180, win.winfo_screenwidth() - 40)
        height = min(760, win.winfo_screenheight() - 100)
        width, height = max(820, width), max(520, height)
        win.geometry(f"{width}x{height}+20+20")
        win.minsize(760, 460)
        entry.focus_set()
        self.preview()
        self.restore()
        win.after_idle(fit)
        if not hasattr(app, "scripture_libs"):
            app.scripture_libs = {}
        app.scripture_libs[mon.idx] = self
        app.sync_stage_buttons()
        animate(app, self.cv, self, lambda: self.style, self.live)

    def fill_versions(self):
        self.version.config(values=["All versions"] + list(self.bibles))
        if self.version.get() not in self.bibles:
            self.version.set("All versions")

    def run(self, save=True):
        v = self.version.get()
        self.results = search(self.bibles if v == "All versions" else {v: self.bibles[v]}, self.query.get())
        self.fill_list()
        self.status.config(text=f"{len(self.results)} verses" + (" (300 per version at most)" if len(self.results) >= 300 else ""))
        if self.results:
            self.list.selection_set(0)
        self.preview()
        if save:
            self.remember_pick()

    def change_version(self):
        """Keep the same verse in the newly chosen version, and update the display at once."""
        current = [self.results[i][:4] for i in self.list.curselection()]
        if not current:
            return self.run()
        name = self.version.get()
        if name != "All versions":
            current = [(name, b, c, v) for _, b, c, v in current]
        self.run(save=False)
        self.select(current)
        if self.live():
            self.present()

    def select(self, picked):
        """Highlight these verses; if the list does not have them, show their chapter."""
        picked = [(n, b, c, v) for n, b, c, v in picked
                  if n in self.bibles and c < len(self.bibles[n][b])
                  and v < len(self.bibles[n][b][c]) and self.bibles[n][b][c][v]]
        if not picked:
            return
        rows = [i for i, r in enumerate(self.results) if r[:4] in picked]
        if len(rows) != len(picked):
            n, b, c, v = picked[0]
            self.results = [(n, b, c, i, t) for i, t in enumerate(self.bibles[n][b][c]) if t]
            self.query.set(f"{BOOKS[b]} {c + 1}:{v + 1}")
            self.fill_list()
            self.status.config(text=f"{BOOKS[b]} {c + 1} ({n})")
            rows = [i for i, r in enumerate(self.results) if r[:4] in picked]
        self.list.selection_clear(0, "end")
        for i in rows:
            self.list.selection_set(i)
        self.list.see(rows[0])
        self.preview()
        self.remember_pick()

    def follow(self, pick):
        self.select([pick])

    def fill_list(self):
        self.list.delete(0, "end")
        for name, b, c, n, text in self.results:
            if name == "Custom":
                item = self.custom_verses[n] if 0 <= n < len(self.custom_verses) else {}
                ref = item.get("reference", "").strip() or "Custom verse"
                self.list.insert("end", f"{ref} (Custom)  {text}")
            else:
                self.list.insert("end", f"{BOOKS[b]} {c + 1}:{n + 1} ({name})  {text}")

    def remember_pick(self):
        picked = [self.results[i][:4] for i in self.list.curselection()]
        if picked:
            remember(self.last_file, query=self.query.get(), version=self.version.get(), picked=picked)

    def restore(self):
        """Show the last used verse again, including one reached with Next or Previous."""
        try:
            last = json.loads(self.last_file.read_text(encoding="utf-8"))
            picked = [tuple(p) for p in last["picked"]]
            self.query.set(last.get("query", ""))
            version = last.get("version")
            self.version.set(version if version in self.bibles else "All versions")
            if picked and picked[0][0] == "Custom":
                self.results = [("Custom", -1, -1, i, x["text"])
                                for i, x in enumerate(self.custom_verses)]
                self.fill_list()
                rows = [i for i, r in enumerate(self.results) if r[:4] in picked]
                if not rows:
                    return
                self.status.config(text=f"{len(self.custom_verses)} saved custom verses")
            else:
                self.run(save=False)
                rows = [i for i, r in enumerate(self.results) if r[:4] in picked]
            if len(rows) != len(picked):
                self.results = [(n, b, c, v, self.bibles[n][b][c][v]) for n, b, c, v in picked]
                n, b, c, v = picked[0]
                self.query.set(f"{BOOKS[b]} {c + 1}:{v + 1}")
                self.fill_list()
                rows = range(len(picked))
                self.status.config(text=f"{len(picked)} verses")
            self.list.selection_clear(0, "end")
            for i in rows:
                self.list.selection_set(i)
            self.list.see(rows[0])
            self.preview()
            self.on_list_selection()
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            pass        # nothing saved yet, or that version was removed

    def slides(self):
        """One verse: the whole chapter, so Next/Previous keep reading. Several: together on one slide."""
        picked = [self.results[i] for i in self.list.curselection()]
        if not picked:
            return None
        name, b, c, v, text = picked[0]
        if name == "Custom":
            if len(picked) == 1:
                item = self.custom_verses[v]
                ref = item.get("reference", "").strip() or "Custom verse"
                return [(text, ref)], 0
            refs = [(self.custom_verses[p[3]].get("reference", "").strip() or "Custom verse")
                    for p in picked]
            return [("\n".join(p[4] for p in picked), f"{refs[0]} – {refs[-1]}")], 0
        if len(picked) == 1:
            verses = [(n, t) for n, t in enumerate(self.bibles[name][b][c]) if t]
            return ([(t, f"{BOOKS[b]} {c + 1}:{n + 1} ({name})") for n, t in verses],
                    [n for n, _ in verses].index(v))
        refs = [f"{BOOKS[p[1]]} {p[2] + 1}:{p[3] + 1} ({p[0]})" for p in picked]
        return [("\n".join(p[4] for p in picked), f"{refs[0]} – {refs[-1]}")], 0

    def live(self):
        d = self.app.windows.get(self.mon.idx)
        return d if d is not None and d.mode == "scripture" and d.exists() else None

    def preview(self):
        chosen = self.slides()
        slide = chosen[0][chosen[1]] if chosen else ("Search for a verse", "")
        w = max(1, self.cv.winfo_width())
        h = max(1, int(w * 9 / 16))
        if self.cv.winfo_height() > 1:
            h = self.cv.winfo_height()
        draw(self.cv, slide, self.style, w, h)

    def set_style(self, key, value):
        self.style[key] = value
        try:
            self.style_file.write_text(json.dumps(self.style), encoding="utf-8")
        except OSError:
            pass
        self.preview()
        if self.live():
            self.live().arg["style"] = self.style
            self.live().redraw_scripture()

    def reset_style(self):
        self.style.update(DEFAULT_STYLE)        # same dict the projector uses
        self.family.set(self.style["font"])
        self.align.set(self.style["align"].title())
        self.show_media_name()
        for key, scale in self.scales.items():
            scale.set(self.style[key])
        for key, scale in getattr(self, "bg_scales", {}).items():
            scale.set(self.style.get(key, DEFAULT_STYLE.get(key, 100)))
        self.set_style("align", self.style["align"])     # saves and redraws

    def drag(self, e):      # the text area is centred, so the distance from the centre is half its size
        total_w = max(1, self.cv.winfo_width())
        total_h = max(1, self.cv.winfo_height())
        for key, pos, total in (("width", e.x, total_w), ("height", e.y, total_h)):
            self.scales[key].set(round(abs(pos - total / 2) * 200 / total))

    def pick_color(self, key):
        color = colorchooser.askcolor(self.style[key], parent=self.win)[1]
        if color:
            if key == "background":
                self.style["bg_media"] = ""     # a color replaces the picture or video
                self.show_media_name()
            self.set_style(key, color)

    def pick_media(self):
        path = filedialog.askopenfilename(parent=self.win, title="Choose a picture or moving background",
            filetypes=[("Pictures and videos", "*.jpg *.jpeg *.png *.bmp *.gif *.webp *.mp4 *.m4v *.mov "
                        "*.wmv *.avi *.mpg *.mpeg *.mkv *.webm")])
        if path:
            self.set_style("bg_media", path)
            self.show_media_name()

    def show_media_name(self):
        self.media_name.config(text=Path(self.style.get("bg_media", "")).name)

    def present(self):
        chosen = self.slides()
        if not chosen:
            return
        arg = {"slides": chosen[0], "index": chosen[1], "style": self.style}
        d = self.live()
        if d:       # already on screen: swap the text only, a new window would flash
            d.arg = arg
            d.redraw_scripture()
        else:
            self.app.show(self.mon, "scripture", arg)

    def step(self, d):
        if self.live():
            self.live().step_scripture(d)
            return
        chosen = self.slides()      # nothing on screen yet: move inside the library only
        if chosen:
            i = max(0, min(len(chosen[0]) - 1, chosen[1] + d))
            pick = parse_ref(chosen[0][i][1])
            if pick:
                self.follow(pick)

    def add_custom_verse(self, edit_index=None):
        """Add or edit pasted scripture text without requiring an installed Bible version."""
        ui = sys.modules[type(self.app).__module__]
        dialog = tk.Toplevel(self.win)
        editing = edit_index is not None
        existing = self.custom_verses[edit_index] if editing else {}
        dialog.title("Edit Bible Verse" if editing else "Add Bible Verse")
        dialog.configure(bg=ui.BG)
        dialog.transient(self.win)
        dialog.grab_set()
        screen_w, screen_h = dialog.winfo_screenwidth(), dialog.winfo_screenheight()
        dialog_w = min(760, screen_w - 80)
        dialog_h = min(640, screen_h - 100)
        dialog.geometry(f"{dialog_w}x{dialog_h}")
        dialog.minsize(min(560, screen_w - 40), min(460, screen_h - 40))
        dialog.resizable(True, True)
        dialog.columnconfigure(0, weight=1)
        tk.Label(dialog, text="Reference / title", bg=ui.BG, fg=ui.FG).grid(
            row=0, column=0, sticky="w", padx=14, pady=(14, 4))
        reference = tk.Entry(dialog, bg=ui.INPUT, fg=ui.FG, insertbackground=ui.FG,
                             relief="flat", font=(ui.UI_FONT, 11))
        reference.grid(row=1, column=0, sticky="ew", padx=14, ipady=6)
        reference.insert(0, existing.get("reference", "John 3:16"))

        editor_label = tk.Label(dialog, text="Paste or type the Bible verse / passage",
                                bg=ui.BG, fg=ui.FG)
        editor_label.grid(row=2, column=0, sticky="nw", padx=14, pady=(12, 4))
        editor = tk.Text(dialog, wrap="word", undo=True, bg=ui.INPUT, fg=ui.FG,
                         insertbackground=ui.FG, relief="flat", font=(ui.UI_FONT, 11),
                         padx=10, pady=10)
        editor.grid(row=3, column=0, sticky="nsew", padx=14)
        dialog.rowconfigure(3, weight=1)
        if editing:
            editor.insert("1.0", existing.get("text", ""))
        editor.focus_set()

        tools = tk.Frame(dialog, bg=ui.BG)
        tools.grid(row=4, column=0, sticky="ew", padx=14, pady=10)
        tk.Label(tools, text="Text case:", bg=ui.BG, fg=ui.MUTED).pack(side="left")

        def change_case(mode):
            value = editor.get("1.0", "end-1c")
            editor.delete("1.0", "end")
            editor.insert("1.0", value.upper() if mode == "upper" else value.lower())

        self.app.btn(tools, "UPPERCASE", lambda: change_case("upper"), small=True).pack(side="left", padx=(8, 4))
        self.app.btn(tools, "lowercase", lambda: change_case("lower"), small=True).pack(side="left", padx=4)

        actions = tk.Frame(dialog, bg=ui.BG)
        actions.grid(row=5, column=0, sticky="ew", padx=14, pady=(0, 14))

        def save():
            ref = reference.get().strip()
            text = editor.get("1.0", "end-1c").strip()
            if not text:
                messagebox.showwarning("Add Bible Verse", "Please paste or type the verse text first.",
                                       parent=dialog)
                editor.focus_set()
                return
            item = {"reference": ref or "Custom verse", "text": text}
            previous = list(self.custom_verses)
            if editing:
                self.custom_verses[edit_index] = item
            else:
                self.custom_verses.append(item)
            try:
                self._save_custom_verses()
            except OSError as exc:
                self.custom_verses = previous
                messagebox.showerror("Could not save verse", str(exc), parent=dialog)
                return
            self.results = [("Custom", -1, -1, i, x["text"])
                            for i, x in enumerate(self.custom_verses)]
            self.query.set("")
            self.version.set("All versions")
            self.fill_list()
            self.list.selection_clear(0, "end")
            self.list.selection_set(len(self.results) - 1)
            self.list.see(len(self.results) - 1)
            self.status.config(text=f"{len(self.custom_verses)} saved custom verses")
            self.preview()
            self.remember_pick()
            self.on_list_selection()
            dialog.destroy()

        self.app.btn(actions, "Cancel", dialog.destroy, small=True).pack(side="right", padx=(6, 0))
        self.app.btn(actions, "Save Verse", save, primary=True).pack(side="right")

    def on_list_selection(self, _event=None):
        self.preview()
        self.remember_pick()
        selected = self.list.curselection()
        is_custom = bool(selected) and all(
            0 <= self.results[i][3] < len(self.custom_verses)
            and self.results[i][0] == "Custom" for i in selected
        )
        self.edit_btn.config(state="normal" if is_custom and len(selected) == 1 else "disabled")
        self.delete_btn.config(state="normal" if is_custom else "disabled")

    def _save_custom_verses(self):
        self.custom_file.parent.mkdir(parents=True, exist_ok=True)
        self.custom_file.write_text(
            json.dumps(self.custom_verses, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def edit_custom_verse(self):
        selected = self.list.curselection()
        if len(selected) != 1:
            return
        row = self.results[selected[0]]
        if row[0] != "Custom" or not (0 <= row[3] < len(self.custom_verses)):
            return
        index = row[3]
        item = self.custom_verses[index]
        self.add_custom_verse(edit_index=index)

    def delete_custom_verse(self):
        selected = list(self.list.curselection())
        indexes = sorted({self.results[i][3] for i in selected
                          if self.results[i][0] == "Custom"
                          and 0 <= self.results[i][3] < len(self.custom_verses)}, reverse=True)
        if not indexes:
            return
        count = len(indexes)
        prompt = ("Delete this saved custom verse?" if count == 1
                  else f"Delete these {count} saved custom verses?")
        if not messagebox.askyesno("Delete custom verse", prompt, parent=self.win):
            return
        previous = list(self.custom_verses)
        for index in indexes:
            del self.custom_verses[index]
        try:
            self._save_custom_verses()
        except OSError as exc:
            self.custom_verses = previous
            messagebox.showerror("Could not delete verse", str(exc), parent=self.win)
            return
        self.results = [("Custom", -1, -1, i, x["text"])
                        for i, x in enumerate(self.custom_verses)]
        self.version.set("All versions")
        self.fill_list()
        self.status.config(text=f"{len(self.custom_verses)} saved custom verses")
        self.preview()
        self.edit_btn.config(state="disabled")
        self.delete_btn.config(state="disabled")

    def import_version(self):
        path = filedialog.askopenfilename(parent=self.win, title="Import a Bible version",
                                          filetypes=[("Bible files", "*.xml *.json *.csv *.tsv")])
        if not path:
            return
        name = simpledialog.askstring("Version name", "Name for this version (e.g. ESV, MBBTAG):",
                                      initialvalue=Path(path).stem, parent=self.win)
        name = re.sub(r'[<>:"/\\|?*]', "-", name or "").strip()
        if not name:
            return
        try:
            books = read_bible(path)
            self.user_dir.mkdir(parents=True, exist_ok=True)
            (self.user_dir / f"{name}.json").write_text(json.dumps(books, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            messagebox.showerror("Import failed", str(e), parent=self.win)
            return
        self.bibles[name] = books
        self.fill_versions()
        self.run()
