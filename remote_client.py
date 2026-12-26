"""Control Display Control on another PC, using its address and access key (see remote_access).

All network calls run on background threads. Their results come back through a queue,
because Tkinter must only be used from the Tk thread.
"""
import http.client
import io
import json
import queue
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from urllib.parse import urlsplit

from PIL import Image, ImageTk

import remote_access


class RemoteError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


def parse_address(text):
    """(host, port) from "100.1.2.3", "my-pc:8765" or "http://100.1.2.3:8765/"."""
    text = text.strip()
    try:
        url = urlsplit(text if "//" in text else "//" + text)
        if url.hostname:
            return url.hostname, url.port or remote_access.PORT
    except ValueError:
        pass
    raise RemoteError("Paste the address shown under Remote access on the other PC.")


class Client:
    def __init__(self, address, token=""):
        self.host, self.port = parse_address(address)
        self.token = token
        self.offer_pin = False

    def sign_in(self, pin, remember):
        self.token = ""
        reply = self.request("/api/login", {"pin": pin.strip(), "remember": remember})
        self.token = reply["token"]
        self.offer_pin = reply.get("me", {}).get("offer_pin", False)

    def request(self, path, body=None):
        """The decoded JSON reply, or the bytes of a picture."""
        connection = http.client.HTTPConnection(self.host, self.port, timeout=20)
        try:
            connection.request("POST" if body else "GET", path,
                               body=json.dumps(body).encode() if body else None,
                               headers={"X-Session": self.token, "User-Agent": "TanghalDeck Windows"})
            reply = connection.getresponse()
            data = reply.read()
            if reply.getheader("Content-Type", "").startswith("image/"):
                return data
            result = json.loads(data)
        except (OSError, http.client.HTTPException, ValueError):
            raise RemoteError("Cannot reach the other PC. Check that Remote access is ON there and that "
                              "Tailscale is connected on both PCs.")
        finally:
            connection.close()
        if reply.status == 404 and path in ("/api/state", "/api/login"):
            raise RemoteError("Update Display Control on the other PC first.", 404)
        if reply.status != 200:
            raise RemoteError(result.get("error", "The other PC refused the request."), reply.status)
        return result


def slides(song):
    return remote_access.slides(song.get("lyrics", ""))


def same(a, b):
    return bool(a and b) and all(a.get(k) == b.get(k) for k in ("title", "folder", "lyrics"))


def open_window(app, data_dir, colors):
    window = getattr(app, "remote_control", None)
    if window is not None and window.alive():
        window.top.deiconify()
        window.top.lift()
        window.top.focus_force()
    else:
        app.remote_control = RemoteWindow(app, data_dir, colors)


class RemoteWindow:
    def __init__(self, app, data_dir, colors):
        self.app, self.c = app, colors
        self.file = data_dir / "remote_peers.json"
        self.client = None
        self.session = 0                       # replies from an earlier connection are ignored
        self.results = queue.Queue()
        self.commands = queue.Queue()          # one at a time and in order, so no click is lost
        self.refreshing = self.picturing = False
        self.data = {"songs": [], "folders": [], "live": {}}
        self.state = {"screens": [], "timer": {}, "media": "", "ppt": None}
        self.shown_songs, self.song, self.page = [], None, 0
        self.screen = None
        self.photo = None
        top = self.top = tk.Toplevel(app.root)
        top.title("Control another PC")
        top.configure(bg=self.c["bg"])
        top.protocol("WM_DELETE_WINDOW", self.close)
        threading.Thread(target=self.run_commands, daemon=True).start()
        self.build_login()
        self.pump()
        self.poll()
        self.picture_loop()

    def alive(self):
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def close(self):
        self.session += 1
        self.commands.put(None)
        self.top.destroy()

    # ---------- small widget helpers ----------
    def label(self, parent, text="", muted=False, bold=False, size=10, **kw):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=self.c["muted" if muted else "fg"],
                        font=(self.c["font"], size, "bold" if bold else "normal"), **kw)

    def entry(self, parent, **kw):
        return tk.Entry(parent, bg=self.c["input"], fg=self.c["fg"], insertbackground=self.c["fg"],
                        relief="flat", font=(self.c["font"], 11), **kw)

    def listbox(self, parent, height):
        return tk.Listbox(parent, height=height, bg=self.c["input"], fg=self.c["fg"], relief="flat",
                          highlightthickness=0, selectbackground=self.c["accent"],
                          selectforeground=self.c["on_accent"], exportselection=False, activestyle="none",
                          font=(self.c["font"], 10))

    def buttons(self, parent, items, **pack):
        row = tk.Frame(parent, bg=parent["bg"])
        row.pack(fill="x", pady=3, **pack)
        made = []
        for text, command in items:
            b = self.app.btn(row, text, command, small=True)
            b.pack(side="left", fill="x", expand=True, padx=2)
            made.append(b)
        return made

    # ---------- connecting ----------
    def saved(self):
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def build_login(self, error=""):
        self.session += 1
        self.client = None
        for child in self.top.winfo_children():
            child.destroy()
        self.top.geometry("")
        box = tk.Frame(self.top, bg=self.c["card"], padx=18, pady=16)
        box.pack(fill="both", expand=True)
        self.label(box, "Connect to another PC", bold=True, size=13).pack(anchor="w")
        self.label(box, "On the other PC, click Remote access and turn it on. Use its address and your 6-digit PIN.",
                   muted=True, wraplength=380, justify="left").pack(anchor="w", pady=(2, 8))
        saved = self.saved()
        fields = []
        for name, key, hide in (("Address", "address", ""), ("6-digit PIN", "pin", "•")):
            self.label(box, name).pack(anchor="w")
            e = self.entry(box, width=42, show=hide)
            e.insert(0, saved.get(key, ""))
            e.pack(fill="x", pady=(0, 8), ipady=5)
            e.bind("<Return>", lambda ev: self.connect())
            fields.append(e)
        self.address, self.pin = fields
        if saved.get("token"):
            self.label(box, "Leave the PIN empty to stay signed in.", muted=True).pack(anchor="w")
        self.remember = tk.BooleanVar(value=bool(saved))
        tk.Checkbutton(box, text="Remember on this PC", variable=self.remember, bg=self.c["card"],
                       fg=self.c["fg"], selectcolor=self.c["input"], activebackground=self.c["card"],
                       activeforeground=self.c["fg"]).pack(anchor="w")
        self.connect_btn = self.app.btn(box, "Connect", self.connect, primary=True)
        self.connect_btn.pack(anchor="w", pady=(8, 0))
        self.message = self.label(box, error, wraplength=380, justify="left")
        self.message.config(fg=self.c["bad"])
        self.message.pack(anchor="w", pady=(8, 0))
        self.address.focus_set()

    def connect(self):
        address, pin, saved = self.address.get().strip(), self.pin.get().strip(), self.saved()
        token = saved.get("token", "") if not pin and saved.get("address") == address else ""
        try:
            client = Client(address, token)
        except RemoteError as e:
            self.message.config(text=str(e))
            return
        if not pin and not token:
            self.message.config(text="Enter your 6-digit PIN.")
            return
        remember = self.remember.get()
        self.connect_btn.config(state="disabled")
        self.message.config(text="Connecting…")
        self.session += 1

        def done(result, error):
            if error:
                self.connect_btn.config(state="normal")
                self.message.config(text=str(error))
                return
            try:
                if remember:
                    self.file.write_text(json.dumps({"address": address, "token": client.token}),
                                         encoding="utf-8")
                else:
                    self.file.unlink(missing_ok=True)
            except OSError:
                pass
            self.client = client
            self.build_main()
            self.accept(result)
            if client.offer_pin:
                self.offer_new_pin()
        def work():
            if pin:
                client.sign_in(pin, remember)
            return client.request("/api/state"), client.request("/api/library")
        self.background(work, done)

    def sign_out(self):
        client = self.client
        if client:
            self.background(lambda: client.request("/api/logout", {"bye": True}), lambda r, e: None)
        try:
            self.file.unlink(missing_ok=True)
        except OSError:
            pass
        self.build_login()

    def offer_new_pin(self, problem=""):
        """First sign-in: let the person set their own PIN. Cancel keeps the given one."""
        client = self.client
        ask = lambda text: simpledialog.askstring("Your PIN", text, show="•", parent=self.top)
        pin = ask((problem + "\n\n" if problem else "") +
                  "Choose your own 6-digit PIN.\nPress Cancel to keep the one you were given.")
        if pin and ask("Type the new PIN again.") != pin:
            return self.offer_new_pin("The two PINs do not match.")
        if not self.alive() or client is not self.client:
            return

        def done(result, error):
            if error and pin:
                self.offer_new_pin(str(error))
            elif not error:
                self.status.config(text="Your PIN was changed." if pin else "PIN kept.")
        client.offer_pin = False
        self.background(lambda: client.request("/api/pin", {"pin": pin} if pin else {"keep": True}), done)

    # ---------- background work ----------
    def background(self, work, done):
        session = self.session

        def run():
            try:
                self.results.put((session, done, work(), None))
            except Exception as e:
                self.results.put((session, done, None, e))
        threading.Thread(target=run, daemon=True).start()

    def run_commands(self):
        while True:
            job = self.commands.get()
            if job is None:
                return
            session, client, body, done = job
            if session != self.session:
                continue
            try:
                client.request("/api/change", body)
                result, error = (client.request("/api/state"), client.request("/api/library")), None
            except Exception as e:
                result, error = None, e
            self.results.put((session, done, result, error))

    def send(self, body, after=None):
        if not self.client:
            return

        def done(result, error):
            if error:
                self.status.config(text=str(error), fg=self.c["bad"])
            else:
                self.status.config(text="Connected", fg=self.c["muted"])
                self.accept(result)
            if after:
                after(error)
        self.commands.put((self.session, self.client, body, done))

    def pump(self):
        if not self.alive():
            return
        try:
            while not self.results.empty():
                session, done, result, error = self.results.get()
                if session == self.session:
                    done(result, error)
        finally:
            self.top.after(50, self.pump)

    def poll(self):
        """Follow what happens on the other PC."""
        if not self.alive():
            return
        client = self.client
        if client and not self.refreshing:
            self.refreshing = True

            def done(result, error):
                self.refreshing = False
                if error and getattr(error, "status", 0) == 401:
                    self.build_login("You were signed out. Enter your PIN again.")
                elif error:
                    self.status.config(text=str(error), fg=self.c["bad"])
                else:
                    self.status.config(text="Connected", fg=self.c["muted"])
                    self.accept(result)
            self.background(lambda: (client.request("/api/state"), client.request("/api/library")), done)
        elif not client:
            self.refreshing = False
        self.top.after(1500, self.poll)

    def picture_loop(self):
        if not self.alive():
            return
        client, screen = self.client, self.current_screen()
        if not client:
            self.picturing = False
        elif screen and screen["preview"] and not self.picturing and self.top.state() != "iconic":
            self.picturing = True
            wanted = screen["idx"]

            def work():
                image = Image.open(io.BytesIO(client.request(f"/api/frame?display={wanted}&any=1")))
                image.thumbnail((384, 216))
                return image

            def done(image, error):
                self.picturing = False
                now = self.current_screen()
                if not error and now and now["idx"] == wanted and now["preview"]:
                    self.photo = ImageTk.PhotoImage(image)
                    self.canvas.delete("all")
                    self.canvas.create_image(192, 108, image=self.photo)
            self.background(work, done)
        self.top.after(600, self.picture_loop)

    # ---------- the control panel ----------
    def build_main(self):
        for child in self.top.winfo_children():
            child.destroy()
        c = self.c
        sw, sh = self.top.winfo_screenwidth(), self.top.winfo_screenheight()
        self.top.geometry(f"{min(900, sw - 60)}x{min(700, sh - 100)}")
        self.shown_songs, self.song, self.page, self.screen = [], None, 0, None
        self.data = {"songs": [], "folders": [], "live": {}}

        head = tk.Frame(self.top, bg=c["bg"])
        head.pack(fill="x", padx=12, pady=(10, 4))
        self.label(head, f"Controlling {self.client.host}", bold=True, size=13).pack(side="left")
        self.app.btn(head, "Sign out", self.sign_out, small=True).pack(side="right")
        self.status = self.label(self.top, "Connected", muted=True, anchor="w", wraplength=860, justify="left")
        self.status.pack(fill="x", padx=12)

        body = tk.Frame(self.top, bg=c["bg"])
        body.pack(fill="both", expand=True, padx=8, pady=8)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        left = tk.Frame(body, bg=c["card"], padx=8, pady=8)
        left.grid(row=0, column=0, sticky="ns", padx=4)
        right = tk.Frame(body, bg=c["card"], padx=8, pady=8)
        right.grid(row=0, column=1, sticky="nsew", padx=4)

        self.label(left, "Screens", bold=True).pack(anchor="w")
        self.screens = self.listbox(left, 3)
        self.screens.pack(fill="x", pady=3)
        self.screens.bind("<<ListboxSelect>>", lambda e: self.pick_screen())
        self.canvas = tk.Canvas(left, width=384, height=216, bg="black", highlightthickness=0)
        self.canvas.pack(pady=3)
        self.buttons(left, [("Timer", lambda: self.on_screen("timer")),
                            ("Black", lambda: self.on_screen("black")),
                            ("Message", self.message_screen),
                            ("Close", lambda: self.on_screen("close"))])
        self.clock = self.label(left, "", bold=True, size=24)
        self.clock.pack(pady=(8, 0))
        self.play, _ = self.buttons(left, [("Start", lambda: self.send({"op": "timer", "action": "toggle"})),
                                           ("Reset", lambda: self.send({"op": "timer", "action": "reset"}))])
        row = tk.Frame(left, bg=c["card"])
        row.pack(fill="x", pady=3)
        self.label(row, "Minutes").pack(side="left")
        self.minutes = self.entry(row, width=6)
        self.minutes.insert(0, "5")
        self.minutes.pack(side="left", padx=6, ipady=4)
        self.minutes.bind("<Return>", lambda e: self.set_timer())
        self.app.btn(row, "Set timer", self.set_timer, small=True).pack(side="left")

        self.media_box = tk.Frame(left, bg=c["card"])
        self.media_label = self.label(self.media_box, "", muted=True, wraplength=370)
        self.media_label.pack(anchor="w")
        self.buttons(self.media_box, [(text, lambda a=action: self.send({"op": "media", "action": a}))
                                      for text, action in (("Play / Pause", "toggle"), ("Restart", "restart"),
                                                           ("Stop", "stop"))])
        self.ppt_box = tk.Frame(left, bg=c["card"])
        self.ppt_label = self.label(self.ppt_box, "", muted=True)
        self.ppt_label.pack(anchor="w")
        self.buttons(self.ppt_box, [(text, lambda a=action: self.send({"op": "ppt", "action": a}))
                                    for text, action in (("◀ Previous", "previous"), ("Next ▶", "next"),
                                                         ("End show", "end"))])

        self.label(right, "Saved lyrics (type to search)", bold=True).pack(anchor="w")
        self.search = self.entry(right)
        self.search.pack(fill="x", pady=3, ipady=4)
        self.search.bind("<KeyRelease>", lambda e: self.draw_songs())
        # packed from the bottom up, so a short window shrinks the lists and never hides the buttons
        bottom = tk.Frame(right, bg=c["card"])
        bottom.pack(side="bottom", fill="x")
        self.songs = self.listbox(right, 8)
        self.songs.pack(fill="both", expand=True)
        self.songs.bind("<<ListboxSelect>>", lambda e: self.pick_song())
        self.buttons(bottom, [("＋ New", lambda: self.edit(None)), ("Edit", self.edit_selected),
                              ("Delete", self.delete), ("＋ Folder", self.new_folder)])
        self.pages = self.listbox(bottom, 5)
        self.pages.pack(fill="x", pady=3)
        self.pages.bind("<<ListboxSelect>>", lambda e: self.pick_page())
        self.live_label = self.label(bottom, "", muted=True, wraplength=420, justify="left", height=5,
                                     anchor="nw")
        self.live_label.pack(fill="x")
        self.buttons(bottom, [("◀ Previous", lambda: self.step(-1)), ("Present song", self.present),
                              ("Next ▶", lambda: self.step(1))])
        self.app.wheel_targets[str(self.top)] = lambda steps: self.songs.yview_scroll(steps, "units")

    def accept(self, result):
        state, data = result
        changed = (data["songs"], data["folders"]) != (self.data["songs"], self.data["folders"])
        self.state, self.data = state, data
        if changed:
            self.draw_songs()
        self.draw_state()

    def draw_state(self):
        screens = self.state["screens"]
        if self.current_screen() is None:          # first screen that is free to present on
            usable = [s for s in screens if not s["here"]] or screens
            self.screen = usable[0]["idx"] if usable else None
        names = [s["name"] + ("  (control window)" if s["here"] else "") +
                 (f"  •  {s['showing']}" if s["showing"] else "") for s in screens]
        if list(self.screens.get(0, "end")) != names:
            self.screens.delete(0, "end")
            self.screens.insert("end", *names)
        self.screens.selection_clear(0, "end")
        for i, s in enumerate(screens):
            if s["idx"] == self.screen:
                self.screens.selection_set(i)
        screen = self.current_screen()
        if not screen or not screen["preview"]:
            self.canvas.delete("all")
            self.canvas.create_text(192, 108, fill="white", justify="center",
                                    text=(screen or {}).get("showing") or "Nothing shown")
        timer = self.state["timer"]
        self.clock.config(text=timer.get("text", ""), fg=self.c["bad" if timer.get("done") else "fg"])
        self.play.config(text="Pause" if timer.get("running") else "Start")
        if self.state["media"]:
            self.media_label.config(text=f"Media: {self.state['media']}")
            self.media_box.pack(fill="x", pady=(8, 0))
        else:
            self.media_box.pack_forget()
        ppt = self.state["ppt"]
        if ppt:
            self.ppt_label.config(text=f"PowerPoint: slide {ppt['slide']} of {ppt['count']}")
            self.ppt_box.pack(fill="x", pady=(8, 0))
        else:
            self.ppt_box.pack_forget()
        self.draw_live()

    # ---------- screens and timer ----------
    def current_screen(self):
        return next((s for s in self.state["screens"] if s["idx"] == self.screen), None)

    def pick_screen(self):
        chosen = self.screens.curselection()
        if chosen:
            self.screen = self.state["screens"][chosen[0]]["idx"]
            self.draw_state()

    def on_screen(self, action, text=""):
        if self.screen is not None:
            self.send({"op": "screen", "action": action, "display": self.screen, "text": text})

    def message_screen(self):
        text = simpledialog.askstring("Message", "Text to show on the other PC's screen:", parent=self.top)
        if text:
            self.on_screen("message", text)

    def set_timer(self):
        try:
            seconds = int(float(self.minutes.get()) * 60)
            if seconds <= 0:
                raise ValueError
        except (ValueError, OverflowError):
            self.status.config(text="Enter the number of minutes, for example 5.", fg=self.c["bad"])
            return
        self.send({"op": "timer", "action": "set", "seconds": seconds})

    # ---------- lyrics ----------
    def draw_songs(self):
        query = self.search.get().strip().lower()
        self.shown_songs = sorted(
            (s for s in self.data["songs"] if query in " ".join((s["title"], s["folder"], s["lyrics"])).lower()),
            key=lambda s: (s["folder"] == "", s["folder"].lower()))
        self.songs.delete(0, "end")
        for s in self.shown_songs:
            self.songs.insert("end", f"{s['folder']}  /  {s['title']}" if s["folder"] else s["title"])
        if self.song:
            found = next((s for s in self.data["songs"] if same(s, self.song)), None) or \
                next((s for s in self.data["songs"] if s["title"] == self.song["title"]), None)
            self.song = found
            for i, s in enumerate(self.shown_songs):
                if same(s, found):
                    self.songs.selection_set(i)
                    self.songs.see(i)
        self.draw_pages()

    def draw_pages(self):
        self.pages.delete(0, "end")
        if self.song:
            parts = slides(self.song)
            self.page = max(0, min(self.page, len(parts) - 1))
            self.pages.insert("end", *[f"{i + 1}.  {p.replace(chr(10), ' / ')}" for i, p in enumerate(parts)])
            self.pages.selection_set(self.page)
            self.pages.see(self.page)
        self.draw_live()

    def draw_live(self):
        now = self.data["live"].get(str(self.screen))
        if now:
            text = f"LIVE: {now['title']} ({now['page'] + 1} of {now['total']})\n{now['text']}"
        else:
            text = "Not on screen\n" + (slides(self.song)[self.page] if self.song else "")
        self.live_label.config(text=text)

    def pick_song(self):
        chosen = self.songs.curselection()
        if chosen:
            self.song, self.page = self.shown_songs[chosen[0]], 0
            self.draw_pages()

    def pick_page(self):
        chosen = self.pages.curselection()
        if chosen:
            self.page = chosen[0]
            now = self.data["live"].get(str(self.screen))
            if now and self.song and now["title"] == self.song["title"]:
                self.present()                     # already on screen: jump to this slide
            else:
                self.draw_live()

    def present(self):
        if self.song and self.screen is not None:
            self.send({"op": "present", "old": self.song, "page": self.page, "display": self.screen})

    def step(self, delta):
        now = self.data["live"].get(str(self.screen))
        if now:
            if self.song and now["title"] == self.song["title"]:
                self.page = max(0, min(len(slides(self.song)) - 1, now["page"] + delta))
                self.draw_pages()
            self.send({"op": "step", "delta": delta, "display": self.screen})
        elif self.song:
            self.page += delta
            self.draw_pages()

    def edit_selected(self):
        if self.song:
            self.edit(self.song)

    def delete(self):
        song = self.song
        if song and messagebox.askyesno("Delete song", f"Delete {song['title']} on the other PC?",
                                        parent=self.top):
            self.send({"op": "delete_song", "old": song})

    def new_folder(self):
        name = simpledialog.askstring("New folder", "Folder name:", parent=self.top)
        if name and name.strip():
            self.send({"op": "new_folder", "name": name.strip()})

    def edit(self, song):
        d = tk.Toplevel(self.top)
        d.title("Edit Song" if song else "New Song")
        d.configure(bg=self.c["card"], padx=14, pady=12)
        d.transient(self.top)
        d.geometry("520x520")
        self.label(d, "Folder").pack(anchor="w")
        folder = ttk.Combobox(d, state="readonly", values=["(No folder)"] + self.data["folders"])
        folder.set((song or {}).get("folder") or "(No folder)")
        folder.pack(fill="x")
        self.label(d, "Song title").pack(anchor="w", pady=(6, 0))
        title = self.entry(d)
        title.pack(fill="x", ipady=4)
        self.label(d, "Lyrics (leave an empty line between slides)").pack(anchor="w", pady=(6, 0))
        note = self.label(d, "", wraplength=480)
        note.config(fg=self.c["bad"])
        row = tk.Frame(d, bg=self.c["card"])
        row.pack(side="bottom", fill="x")
        note.pack(side="bottom", anchor="w")
        lyrics = tk.Text(d, wrap="word", undo=True, bg=self.c["input"], fg=self.c["fg"], relief="flat",
                         insertbackground=self.c["fg"], font=(self.c["font"], 11), height=8)
        lyrics.pack(fill="both", expand=True)
        if song:
            title.insert(0, song["title"])
            lyrics.insert("1.0", song["lyrics"])
        session = self.session

        def save():
            new = {"title": title.get().strip(), "lyrics": lyrics.get("1.0", "end").strip(),
                   "folder": "" if folder.current() == 0 or folder.get() == "(No folder)" else folder.get()}
            if not new["title"] or not new["lyrics"]:
                note.config(text="Enter a song title and lyrics.")
                return
            if session != self.session:
                note.config(text="The connection changed. Copy your text and open the editor again.")
                return
            button.config(state="disabled")
            note.config(text="Saving…")
            before = self.song
            self.song, self.page = new, 0

            def after(error):
                if error:
                    self.song = before
                if not d.winfo_exists():
                    return
                if error:
                    button.config(state="normal")
                    note.config(text=str(error))
                else:
                    d.destroy()
                    self.draw_songs()
            self.send({"op": "save_song", "old": song, **new}, after)

        button = self.app.btn(row, "Save Song", save, primary=True)
        button.pack(side="right")
        self.app.btn(row, "Cancel", d.destroy).pack(side="right", padx=6)
        title.focus_set()
