"""Stage display for the singer: current lyrics slide or Bible verse, the next one, title, clock and countdown.

It is its own window and only reads the app's state, so the outputs and the remote control are not changed.
It looks for changes every 50 ms, so it follows the keyboard, the buttons, the remote and MIDI alike."""
import time
import tkinter as tk
import tkinter.font as tkfont


class StageDisplay:
    def __init__(self, app, mon, font, on_close, kind="lyrics"):
        self.app, self.mon, self.font, self.on_close = app, mon, font, on_close
        self.kind = kind        # "lyrics" or "scripture": the only thing this screen follows
        self.job = self.head = self.body = None
        w = self.win = tk.Toplevel(app.root)
        w.configure(bg="black")
        w.overrideredirect(True)
        if mon.virtual:     # a Test mode screen: hidden off the desktop, seen only in the dashboard preview
            w.geometry(f"{mon.w}x{mon.h}+{mon.left}+{mon.top}")
        else:
            w.configure(cursor="none")
            geo = f"{mon.w}x{mon.h}{mon.left:+d}{mon.top:+d}"
            w.geometry(geo)
            w.attributes("-topmost", True)
            w.update_idletasks()
            w.geometry(geo)
        self.cv = tk.Canvas(w, bg="black", highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)
        w.bind("<Escape>", lambda e: self.on_close())
        self.seen, self.follow = {}, None
        if mon.virtual:
            w.update()
            app.sync_test_mon(self)
        self.tick()

    def slides(self):
        """(title, current, next, end label), or None when nothing of this screen's kind is being presented."""
        shown = {d.mon.idx: d for d in self.app.windows.values() if d.mode == self.kind}
        target = self.app.lyrics_target
        now = {i: (d, d.mode, d.arg["slides"][d.arg["index"]] if d.mode == "scripture" else
                   (getattr(d, "lyrics_page", 0), tuple(d.arg.get("pages") or ()))) for i, d in shown.items()}
        changed = [i for i in now if now[i] != self.seen.get(i)]
        self.seen = now
        if changed:     # follow whichever screen of this kind moved last, the Lyrics window's own screen first
            self.follow = target.idx if target is not None and target.idx in changed else changed[0]
        if not shown:
            return None
        d = shown.get(self.follow) or next(iter(shown.values()))
        if d.mode == "scripture":      # slides are (verse text, reference)
            verses, i = d.arg["slides"], d.arg["index"]
            text, ref = verses[i]
            after = verses[i + 1][0] if i + 1 < len(verses) else None
            return ref, text, after, "END OF PASSAGE"
        pages = d.arg.get("pages") or [""]
        page = max(0, min(len(pages) - 1, getattr(d, "lyrics_page", 0)))
        after = pages[page + 1] if page + 1 < len(pages) else None
        return d.arg.get("title", "Song"), pages[page], after, "END OF SONG"

    def text(self, tag, words, x, y, width, height, size, color, anchor="center", justify="center", whole_lines=False):
        """Draws bold text, as large as fits in width x height (size is the largest, in pixels)."""
        low, high = 8, max(8, int(size))
        item = self.cv.create_text(x, y, text=words, fill=color, width=width, anchor=anchor,
                                   justify=justify, tags=tag)
        font = tkfont.Font(root=self.win, family=self.font, weight="bold")
        while low < high:
            mid = (low + high + 1) // 2
            font.configure(size=-mid)
            self.cv.itemconfigure(item, font=(self.font, -mid, "bold"))
            left, top, right, bottom = self.cv.bbox(item)
            # The longest word must fit too, or Tk would break it in the middle.
            widest = max((font.measure(part) for part in (words.splitlines() if whole_lines else words.split())), default=0)
            if right - left <= width and bottom - top <= height and widest <= width:
                low = mid
            else:
                high = mid - 1
        if whole_lines and low < size * .5:         # a very long line: wrapping is easier to read
            self.cv.delete(item)
            return self.text(tag, words, x, y, width, height, size, color, anchor, justify)
        self.cv.itemconfigure(item, font=(self.font, -low, "bold"))

    def draw(self):
        W, H = self.cv.winfo_width(), self.cv.winfo_height()
        if W < 50 or H < 50:
            return
        pad = int(W * .03)
        slides = self.slides()
        timer = self.app.timer_text() if self.app.running else ""
        head = (W, H, slides[0] if slides else "", time.strftime("%I:%M %p").lstrip("0"), timer)
        if head != self.head:
            self.head = head
            self.cv.delete("head")
            _w, _h, title, clock, timer = head
            y, high = int(H * .065), int(H * .09)
            if title:
                self.text("head", title, pad, y, int(W * .44), high, H * .05, "#8fd3ff", "w", "left")
            if timer:
                self.text("head", timer, int(W * .62), y, int(W * .22), high, H * .075,
                          "#ff5252" if timer.startswith("-") else "#ffd54a")
            self.text("head", clock, W - pad, y, int(W * .2), high, H * .065, "white", "e", "right")
        body = (W, H, slides)
        if body == self.body:
            return
        self.body = body
        self.cv.delete("body")
        if not slides:
            return                              # lyrics or verse cleared: only the clock (and timer) stay
        _title, current, after, end = slides
        wide = W - 2 * pad
        self.text("body", current, W // 2, int(H * .415), wide, int(H * .56), H * .15, "white", whole_lines=True)
        self.cv.create_line(pad, int(H * .715), W - pad, int(H * .715), fill="#444444", width=2, tags="body")
        self.text("body", "NEXT" if after is not None else end, pad, int(H * .75),
                  wide, int(H * .045), H * .032, "#8a8a8a", "w", "left")
        if after is not None:
            self.text("body", after, W // 2, int(H * .875), wide, int(H * .2), H * .065, "#c4c9d1")

    def tick(self):
        try:
            self.draw()
        finally:
            self.job = self.win.after(50, self.tick)

    def close(self):
        try:
            self.win.after_cancel(self.job)
            self.win.destroy()
        except tk.TclError:
            pass
