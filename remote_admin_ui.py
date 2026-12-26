"""The "Remote access" window on the main PC: on/off, people and PINs, devices, activity log."""
import csv
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import remote_access
import remote_security

EVENTS = {"signed_in": "Signed in", "signed_out": "Signed out", "login_failed": "Wrong PIN",
          "login_lockout": "Locked out", "login_blocked": "Blocked while locked", "denied": "Not allowed",
          "action": "Action", "media_uploaded": "Uploaded a file", "person_added": "Person added",
          "person_changed": "Permissions changed", "person_removed": "Person removed",
          "pin_changed": "PIN changed", "network_denied": "Blocked (not Tailscale)",
          "remote_error": "Error", "unlocked": "Sign-in unlocked", "everyone_signed_out": "Everyone signed out",
          "shared_key_removed": "Old access key removed", "pin_changed_by_user": "Changed own PIN",
          "pin_kept": "Kept the given PIN", "pin_viewed": "PIN viewed on main PC",
          "log_cleared": "Activity log cleared"}
PROBLEMS = {"login_failed", "login_lockout", "login_blocked", "denied", "network_denied", "remote_error"}
COLUMNS = ("Time", "Who", "What", "Details", "Device", "Address")


def row_values(row):
    """One log entry as the six columns of the table, in this PC's local time."""
    try:
        stamp = time.strptime(row["time"], "%Y-%m-%dT%H:%M:%SZ")
        import calendar
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(calendar.timegm(stamp)))
    except (KeyError, ValueError):
        when = row.get("time", "")
    what = EVENTS.get(row.get("event"), row.get("event", ""))
    if row.get("event") == "action":
        what = " ".join(filter(None, (row.get("operation"), row.get("action")))).replace("_", " ")
        if row.get("result") == "failed":
            what += " (failed)"
    detail = row.get("detail") or row.get("result", "")
    if row.get("event") == "action" and detail in ("ok", "failed"):
        detail = ""
    return (when, row.get("user", ""), what, detail, row.get("device", ""), row.get("client", ""))


def pin_status(user):
    if user["changed"]:
        return "Changed " + time.strftime("%b %d, %H:%M", time.localtime(user["changed"]))
    return "Not signed in yet" if user["first"] else "As given"


def activity(user, active, now=None):
    if active:
        return "● Active"
    if not user["seen"]:
        return "Not active"
    minutes = int(max(0, (now or time.time()) - user["seen"]) // 60)
    if minutes < 1:
        return "Last active just now"
    if minutes < 60:
        return f"Last active {minutes} min ago"
    if minutes < 1440:
        return f"Last active {minutes // 60} hr ago"
    days = minutes // 1440
    return f"Last active {days} day{'s' if days > 1 else ''} ago"


def notify_sign_in(root, name, device):
    """A small note at the bottom right that closes by itself. It takes no focus and blocks nothing."""
    old = getattr(root, "sign_in_note", None)
    if old is not None and old.winfo_exists():
        old.destroy()
    w = root.sign_in_note = tk.Toplevel(root)
    w.overrideredirect(True)
    w.attributes("-topmost", True)
    w.configure(bg="#161616", highlightthickness=1, highlightbackground="#e5b84b")
    tk.Label(w, text=f"{name} signed in", bg="#161616", fg="#ffffff",
             font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=16, pady=(12, 0))
    tk.Label(w, text=device or "Remote device", bg="#161616", fg="#b0b0b0",
             font=("Segoe UI", 10)).pack(anchor="w", padx=16, pady=(0, 12))
    w.update_idletasks()
    width = max(280, w.winfo_reqwidth())
    w.geometry(f"{width}x{w.winfo_reqheight()}+{w.winfo_screenwidth() - width - 16}"
               f"+{w.winfo_screenheight() - w.winfo_reqheight() - 60}")
    for part in (w, *w.winfo_children()):
        part.bind("<Button-1>", lambda e: w.destroy())
    w.after(6000, w.destroy)


def spreadsheet_safe(value):
    """A song title or device name must never run as a formula when the CSV is opened."""
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def open_window(app, colors):
    old = getattr(app, "remote_admin", None)
    if old is not None and old.top.winfo_exists():
        old.top.lift()
        old.top.focus_force()
    else:
        app.remote_admin = AdminWindow(app, colors)


class AdminWindow:
    def __init__(self, app, colors):
        self.app, self.c, self.remote = app, colors, app.remote
        self.security = app.remote.security
        top = self.top = tk.Toplevel(app.root)
        top.title("Remote access")
        top.configure(bg=colors["card"], padx=16, pady=12)
        top.transient(app.root)
        top.minsize(560, 0)

        self.status = self.label(top, bold=True, size=12)
        self.status.pack(anchor="w")
        self.address = self.label(top, size=11)
        self.address.pack(anchor="w", pady=2)
        self.warning = self.label(top, wraplength=540, justify="left")
        self.warning.config(fg=colors["bad"])
        self.warning.pack(anchor="w")
        row = self.row(top)
        self.toggle_btn = self.button(row, "", self.toggle, primary=True)
        self.button(row, "Copy address", self.copy_address)
        self.qr_btn = self.button(row, "QR code", self.show_qr)
        self.unlock_btn = self.button(row, "Unlock sign-in", lambda: (self.security.unlock(), self.refresh()))

        self.notify = tk.BooleanVar(value=self.remote.config.get("notify", True))
        tk.Checkbutton(top, text="Show a popup when someone signs in", variable=self.notify,
                       command=self.set_notify, bg=colors["card"], fg=colors["fg"], selectcolor=colors["input"],
                       activebackground=colors["card"], activeforeground=colors["fg"]).pack(anchor="w")

        self.label(top, "People who can sign in", bold=True).pack(anchor="w", pady=(10, 2))
        self.people = self.table(top, ("Name", "Status", "Allowed to use", "PIN"), (110, 170, 250, 150), 5)
        row = self.row(top)
        self.button(row, "Add person", lambda: self.person_form(None))
        self.button(row, "Edit", lambda: self.with_person(self.person_form))
        self.button(row, "Show PIN", lambda: self.with_person(self.reveal))
        self.button(row, "New PIN", lambda: self.with_person(self.pin_form))
        self.button(row, "Remove", lambda: self.with_person(self.remove))

        self.label(top, "Signed-in devices", bold=True).pack(anchor="w", pady=(10, 2))
        self.devices = self.table(top, ("Name", "Device", "Address", "Last used"), (120, 210, 90, 130), 4)
        row = self.row(top)
        self.button(row, "Sign out device", self.sign_out)
        self.button(row, "Sign out everyone", lambda: (self.security.sign_out_all(), self.refresh()))
        self.button(row, "Activity log", self.show_log)
        self.button(row, "Close", top.destroy)
        self.refresh()
        self.tick()

    # ---------- widgets ----------
    def label(self, parent, text="", muted=False, bold=False, size=10, **kw):
        return tk.Label(parent, text=text, bg=self.c["card"], fg=self.c["muted" if muted else "fg"],
                        font=(self.c["font"], size, "bold" if bold else "normal"), **kw)

    def row(self, parent):
        row = tk.Frame(parent, bg=self.c["card"])
        row.pack(fill="x", pady=4)
        return row

    def button(self, row, text, command, primary=False):
        b = self.app.btn(row, text, command, primary=primary, small=True)
        b.pack(side="left", padx=(0, 6))
        return b

    def table(self, parent, names, widths, height):
        c, style = self.c, ttk.Style(self.top)          # same colours as the app's active theme
        style.configure("Remote.Treeview", background=c["input"], fieldbackground=c["input"],
                        foreground=c["fg"], bordercolor=c["panel"], lightcolor=c["panel"],
                        darkcolor=c["panel"], rowheight=26)
        style.configure("Remote.Treeview.Heading", background=c["panel"], foreground=c["muted"],
                        relief="flat")
        style.map("Remote.Treeview", background=[("selected", c["selected"])],
                  foreground=[("selected", c["fg"])])
        style.map("Remote.Treeview.Heading", background=[("active", c["panel"])])
        tree = ttk.Treeview(parent, columns=names, show="headings", height=height, selectmode="browse",
                            style="Remote.Treeview")
        for name, width in zip(names, widths):
            tree.heading(name, text=name, anchor="w")
            tree.column(name, width=width, anchor="w")
        tree.pack(fill="both", expand=True)
        return tree

    def fill(self, tree, rows):
        """Redraw only when something changed, so the selection and scroll stay put."""
        if getattr(tree, "shown", None) == rows:
            return
        tree.shown, chosen = rows, tree.selection()
        tree.delete(*tree.get_children())
        for iid, values in rows:
            tree.insert("", "end", iid=iid, values=values)
        tree.selection_set([i for i in chosen if tree.exists(i)])

    # ---------- state ----------
    def tick(self):
        if self.top.winfo_exists():
            self.refresh(network=False)
            self.top.after(2000, self.tick)

    def refresh(self, network=True):
        if network:
            self.ip = remote_access.tailscale_ip()
        on = self.remote.server is not None
        self.status.config(text="Remote access is ON" if on else "Remote access is OFF")
        self.toggle_btn.config(text="Turn off" if on else "Turn on")
        self.url = f"http://{self.ip}:{remote_access.PORT}" if on and self.ip else ""
        self.address.config(text=self.url or "")
        self.qr_btn.config(state="normal" if self.url else "disabled")
        users = self.security.users()
        warnings = [self.remote.error]
        if on and not self.ip:
            warnings.append("Tailscale is not connected. Sign in to Tailscale, then reopen this window.")
        if not users:
            warnings.append("No one can sign in yet. Click Add person to create a PIN.")
        wait = self.security.locked_for()
        self.unlock_btn.config(state="normal" if wait or self.security.has_lockouts() else "disabled")
        if wait:
            warnings.append(f"Sign-in is locked for {wait // 60 + 1} min after many wrong PINs. "
                            "People already signed in are not affected.")
        self.warning.config(text="\n".join(w for w in warnings if w))
        active = self.security.active_users()
        self.fill(self.people, [(u["id"], (u["name"], activity(u, u["id"] in active),
                                ", ".join(remote_security.PERMISSIONS[p]
                                for p in u["perms"]) or "View only", pin_status(u))) for u in users])
        self.fill(self.devices, [(s["sid"], (s["name"], s["device"], s["ip"],
                                 time.strftime("%b %d, %H:%M", time.localtime(s["seen"]))))
                                 for s in self.security.sessions()])

    def toggle(self):
        self.remote.set_enabled(self.remote.server is None)
        self.refresh()

    def copy_address(self):
        if self.url:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(self.url)

    def set_notify(self):
        self.remote.config["notify"] = bool(self.notify.get())
        self.remote.save_config()

    def show_qr(self):
        if not self.url:
            return
        try:
            import qrcode
        except ImportError:
            messagebox.showinfo("QR code", "The QR code package is not installed yet.\n\n"
                                "Run:  python -m pip install qrcode", parent=self.top)
            return
        code = qrcode.QRCode(border=4)             # the white margin is what lets a camera find it
        code.add_data(self.url)
        cells = code.get_matrix()
        size = 8
        d = tk.Toplevel(self.top)
        d.title("Scan to open the remote")
        d.configure(bg=self.c["card"], padx=16, pady=12)
        d.transient(self.top)
        d.resizable(False, False)
        side = len(cells) * size
        canvas = tk.Canvas(d, width=side, height=side, bg="white", highlightthickness=0)
        canvas.pack()
        for y, line in enumerate(cells):
            for x, dark in enumerate(line):
                if dark:
                    canvas.create_rectangle(x * size, y * size, (x + 1) * size, (y + 1) * size,
                                            fill="black", width=0)
        self.label(d, self.url, size=11).pack(pady=(10, 2))
        self.label(d, "Turn on Tailscale on the phone, then scan with its camera.", muted=True).pack()

    def with_person(self, action):
        chosen = self.people.selection()
        user = next((u for u in self.security.users() if chosen and u["id"] == chosen[0]), None)
        if user is None:
            messagebox.showinfo("Remote access", "Select a person in the list first.", parent=self.top)
        else:
            action(user)

    def reveal(self, user):
        pin = self.security.reveal_pin(user["id"])
        if pin:
            self.show_pin(user["name"], pin, "Make sure no one else can see this screen.")
        else:
            messagebox.showinfo("Show PIN", f"No readable copy of {user['name']}'s PIN is saved yet. It appears "
                                "after their next sign-in with the PIN, or click New PIN.", parent=self.top)

    def remove(self, user):
        if messagebox.askyesno("Remove person", f"Remove {user['name']}? Their devices are signed out at once.",
                               parent=self.top):
            self.security.remove_user(user["id"])
            self.refresh()

    def sign_out(self):
        for sid in self.devices.selection():
            self.security.sign_out(sid)
        self.refresh()

    # ---------- forms ----------
    def dialog(self, title):
        d = tk.Toplevel(self.top)
        d.title(title)
        d.configure(bg=self.c["card"], padx=18, pady=14)
        d.transient(self.top)
        d.wait_visibility()
        d.grab_set()
        return d

    def entry(self, parent, value=""):
        e = tk.Entry(parent, bg=self.c["input"], fg=self.c["fg"], insertbackground=self.c["fg"],
                     relief="flat", font=(self.c["font"], 12), width=28)
        e.insert(0, value)
        e.pack(fill="x", ipady=5, pady=(0, 8))
        return e

    def person_form(self, user):
        d = self.dialog("Edit person" if user else "Add person")
        self.label(d, "Name").pack(anchor="w")
        name = self.entry(d, user["name"] if user else "")
        self.label(d, "Allowed to use").pack(anchor="w")
        start = user["perms"] if user else ["lyrics", "bible", "timer", "ppt"]
        boxes = {}
        for key, text in remote_security.PERMISSIONS.items():
            boxes[key] = tk.BooleanVar(d, value=key in start)
            tk.Checkbutton(d, text=text, variable=boxes[key], bg=self.c["card"], fg=self.c["fg"],
                           selectcolor=self.c["input"], activebackground=self.c["card"],
                           activeforeground=self.c["fg"]).pack(anchor="w")
        pin = None
        if not user:
            self.label(d, "6-digit PIN (leave empty to make one for you)").pack(anchor="w", pady=(8, 0))
            pin = self.entry(d)
        note = self.label(d, wraplength=300, justify="left")
        note.config(fg=self.c["bad"])
        note.pack(anchor="w")

        def save():
            perms = [k for k, v in boxes.items() if v.get()]
            try:
                if user:
                    self.security.update_user(user["id"], name.get(), perms)
                    made = None
                else:
                    made = self.security.add_user(name.get(), perms, pin.get())[1]
            except remote_security.AccessError as e:
                note.config(text=str(e))
                return
            person = name.get().strip()     # read before the window and its box are gone
            d.destroy()
            self.refresh()
            if made:
                self.show_pin(person, made)

        row = self.row(d)
        self.button(row, "Save", save, primary=True)
        self.button(row, "Cancel", d.destroy)
        name.focus_set()

    def pin_form(self, user):
        d = self.dialog("New PIN")
        self.label(d, f"New PIN for {user['name']} (leave empty to make one)").pack(anchor="w")
        pin = self.entry(d)
        note = self.label(d, "Their devices will be signed out.", muted=True)
        note.pack(anchor="w")

        def save():
            try:
                made = self.security.set_pin(user["id"], pin.get())
            except remote_security.AccessError as e:
                note.config(text=str(e), fg=self.c["bad"])
                return
            d.destroy()
            self.refresh()
            self.show_pin(user["name"], made)

        row = self.row(d)
        self.button(row, "Set PIN", save, primary=True)
        self.button(row, "Cancel", d.destroy)
        pin.focus_set()

    def show_pin(self, name, pin, note="Give it to them now. You can see it again with Show PIN."):
        d = self.dialog("PIN")
        self.label(d, f"PIN for {name}").pack()
        self.label(d, f"{pin[:3]} {pin[3:]}", bold=True, size=30).pack(pady=8)
        self.label(d, note, muted=True).pack()
        row = self.row(d)
        self.button(row, "Copy", lambda: (self.app.root.clipboard_clear(), self.app.root.clipboard_append(pin)))
        self.button(row, "Done", d.destroy, primary=True)

    # ---------- activity log ----------
    def show_log(self):
        d = tk.Toplevel(self.top)
        d.title("Remote activity log")
        d.configure(bg=self.c["card"], padx=12, pady=10)
        d.geometry("1000x520")
        bar = self.row(d)
        self.label(bar, "Search").pack(side="left", padx=(0, 6))
        search = tk.Entry(bar, bg=self.c["input"], fg=self.c["fg"], insertbackground=self.c["fg"],
                          relief="flat", width=26)
        search.pack(side="left", ipady=4, padx=(0, 10))
        problems = tk.BooleanVar(d)
        tree = self.table(d, COLUMNS, (140, 100, 140, 260, 160, 100), 18)
        shown = []

        def draw(*_):
            q = search.get().strip().lower()
            shown[:] = [values for row in self.security.read_audit(2000)
                        if not problems.get() or row.get("event") in PROBLEMS
                        for values in [row_values(row)] if q in " ".join(values).lower()]
            tree.delete(*tree.get_children())
            for values in shown:
                tree.insert("", "end", values=values)

        def export():
            path = filedialog.asksaveasfilename(parent=d, defaultextension=".csv",
                                                filetypes=[("CSV", "*.csv")], initialfile="remote-activity.csv")
            if not path:
                return
            try:
                with open(path, "w", newline="", encoding="utf-8-sig") as out:
                    writer = csv.writer(out)
                    writer.writerow(COLUMNS)
                    writer.writerows([spreadsheet_safe(v) for v in values] for values in shown)
            except OSError as e:
                messagebox.showerror("Export", f"Could not save the file:\n{e}", parent=d)

        tk.Checkbutton(bar, text="Problems only", variable=problems, command=draw, bg=self.c["card"],
                       fg=self.c["fg"], selectcolor=self.c["input"], activebackground=self.c["card"],
                       activeforeground=self.c["fg"]).pack(side="left", padx=(0, 10))
        self.button(bar, "Refresh", draw)
        self.button(bar, "Export CSV", export)

        def clear():
            if not messagebox.askyesno("Clear log", "Delete the whole activity log? This cannot be undone.\n\n"
                                       "To keep a copy, choose No and click Export CSV first.",
                                       default="no", icon="warning", parent=d):
                return
            try:
                self.security.clear_audit()
            except OSError as e:
                messagebox.showerror("Clear log", f"Could not delete the log:\n{e}", parent=d)
            draw()

        self.button(bar, "Clear log", clear)
        search.bind("<KeyRelease>", draw)
        draw()
