"""Remote access: edit saved lyrics from another computer's browser, over Tailscale.

The web server runs on its own threads. Anything that touches the songs is handed to the Tk
thread through a queue, because Tkinter must only be used from there.
"""
import base64
import hmac
import ipaddress
import json
import os
import queue
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
    address = ipaddress.ip_address(ip)
    return address.is_loopback or address in TAILSCALE


class Conflict(Exception):
    pass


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


def library(app):
    keys = ("title", "lyrics", "folder")
    return {"folders": list(app.lyrics_folders),
            "songs": [{k: str(s.get(k) or "") for k in keys} for s in app.lyrics_songs]}


class RemoteAccess:
    def __init__(self, app, data_dir):
        self.app = app
        self.file = data_dir / "remote.json"
        self.server = None
        self.error = ""
        self.jobs = queue.Queue()
        try:
            self.config = json.loads(self.file.read_text(encoding="utf-8"))
            assert isinstance(self.config, dict)
        except Exception:
            self.config = {}
        if len(str(self.config.get("key", ""))) < 16:
            self.config["key"] = secrets.token_hex(8)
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
        self.app.root.after(100, self.pump)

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
                self.end_headers()
                self.wfile.write(body)

            def authorised(self):
                given = self.headers.get("X-Key", "").strip().lower().encode()
                if hmac.compare_digest(given, remote.config["key"].encode()):
                    return True
                time.sleep(1)               # slows down guessing
                self.reply(401, {"error": "Wrong access key."})
                return False

            def handle_request(self, work):
                try:
                    if not allowed_client(self.client_address[0]):
                        return self.reply(403, {"error": "Connect through Tailscale."})
                    work()
                except Conflict as e:
                    self.reply(409, {"error": str(e)})
                except Exception as e:
                    self.reply(400, {"error": str(e)})

            def do_GET(self):
                def work():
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
                    if self.path != "/api/change" or not 0 < size <= 1_000_000:
                        return self.reply(404, {"error": "Not found."})
                    if not self.authorised():
                        return
                    data = json.loads(self.rfile.read(size))

                    def change():
                        apply_change(remote.app, data)
                        return library(remote.app)
                    self.reply(200, remote.on_tk_thread(change))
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
        self.config["key"] = secrets.token_hex(8)
        self.save_config()


# the app icon, shown on a phone's Home Screen
ICON = base64.b64decode(
    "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"
    "AABJRU5ErkJggg==")


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Display Remote">
<meta name="apple-mobile-web-app-status-bar-style" content="black">
<meta name="theme-color" content="#15161a">
<link rel="apple-touch-icon" href="/icon.png"><link rel="icon" href="/icon.png">
<title>Display Remote</title>
<style>
body{margin:0 auto;max-width:760px;padding:16px;font:15px system-ui,sans-serif;background:#15161a;color:#f2f2f2}
input,textarea,select{box-sizing:border-box;width:100%;padding:9px;margin:4px 0;background:#0b0d11;color:#f2f2f2;border:1px solid #333;font:inherit}
button{padding:8px 14px;margin:3px 3px 3px 0;background:#2b313c;color:#f2f2f2;border:0;cursor:pointer;font:inherit}
button.main{background:#ffd900;color:#171717;font-weight:600}
h2{font-size:16px;margin:18px 0 4px}
.song{display:flex;justify-content:space-between;align-items:center;background:#1d2027;padding:4px 10px;margin-top:2px}
#message{color:#ffd900;min-height:20px}
label input{width:auto;margin-right:8px}
.song>span:first-child{min-width:0;overflow-wrap:anywhere}
.song>span:last-child{white-space:nowrap}
@media (max-width:600px){body{padding:10px;font-size:16px}button{min-height:44px}input,textarea,select{font-size:16px}h1{font-size:22px}}
</style></head><body>
<h1>Remote lyrics</h1>
<div id="message"></div>
<div id="login"><input id="key" type="password" placeholder="Access key from the main PC">
<label><input id="remember" type="checkbox">Remember the key on this device (only if it is yours)</label><br>
<button class="main" id="connect">Connect</button></div>
<div id="app" hidden>
<input id="search" placeholder="Find a song">
<button class="main" id="add">+ New song</button><button id="folder">+ New folder</button>
<button id="reload">Reload</button><button id="logout">Disconnect</button>
<div id="editor" hidden><h2 id="heading"></h2><select id="where"></select><input id="title" placeholder="Song title">
<textarea id="lyrics" rows="14" placeholder="Lyrics (leave an empty line between slides)"></textarea>
<button class="main" id="save">Save song</button><button id="cancel">Cancel</button></div>
<div id="list"></div></div>
<script>
const $ = id => document.getElementById(id);
let key = localStorage.getItem("key") || sessionStorage.getItem("key") || "", data = {songs: [], folders: []}, editing = null;
function say(t) { $("message").textContent = t; }
async function call(path, body) {
  const r = await fetch(path, {method: body ? "POST" : "GET", headers: {"X-Key": key},
                               body: body ? JSON.stringify(body) : undefined});
  const j = await r.json();
  if (!r.ok) throw Object.assign(new Error(j.error), {status: r.status});
  return j;
}
async function load() {
  try {
    data = await call("/api/library");
    sessionStorage.setItem("key", key);
    if ($("remember").checked) localStorage.setItem("key", key);
    $("login").hidden = true; $("app").hidden = false; draw();
  } catch (e) { say(e.status ? e.message : "Cannot reach the main PC."); }
}
async function change(body, done) {
  try { data = await call("/api/change", body); say(done); draw(); return true; }
  catch (e) {
    say(e.status ? e.message : "Cannot reach the main PC. Your change may not be saved.");
    if (e.status === 409) await load();
    return false;
  }
}
function el(tag, text, click) {
  const n = document.createElement(tag); n.textContent = text; if (click) n.onclick = click; return n;
}
function draw() {
  const q = $("search").value.trim().toLowerCase(), list = $("list");
  list.textContent = "";
  for (const name of [...data.folders, ""]) {
    const songs = data.songs.filter(s => s.folder === name &&
      (s.title + " " + s.lyrics + " " + s.folder).toLowerCase().includes(q));
    if (!songs.length && (q || !name)) continue;
    const head = el("h2", name || "Not in a folder");
    if (name) head.append(" ", el("button", "Rename", () => {
      const n = prompt("New folder name", name);
      if (n) change({op: "rename_folder", folder: name, name: n}, "Folder renamed.");
    }), el("button", "Delete", () => {
      if (confirm("Delete the folder " + name + "? Its songs are kept."))
        change({op: "delete_folder", folder: name}, "Folder deleted.");
    }));
    list.append(head);
    for (const s of songs) {
      const row = el("div", ""); row.className = "song";
      const actions = el("span", "");
      actions.append(el("button", "Edit", () => edit(s)), el("button", "Delete", () => {
        if (confirm("Delete " + s.title + "?")) change({op: "delete_song", old: s}, "Song deleted.");
      }));
      row.append(el("span", s.title), actions); list.append(row);
    }
  }
}
function edit(song) {
  editing = song;
  $("heading").textContent = song ? "Edit song" : "New song";
  $("where").textContent = "";
  for (const name of ["", ...data.folders]) {
    const o = el("option", name || "(No folder)"); o.value = name; $("where").append(o);
  }
  $("where").value = song ? song.folder : "";
  $("title").value = song ? song.title : "";
  $("lyrics").value = song ? song.lyrics : "";
  $("editor").hidden = false; $("title").focus(); scrollTo(0, 0);
}
$("connect").onclick = () => { key = $("key").value.trim(); say(""); load(); };
$("key").onkeydown = e => { if (e.key === "Enter") $("connect").click(); };
$("logout").onclick = () => { sessionStorage.removeItem("key"); localStorage.removeItem("key"); location.reload(); };
$("reload").onclick = () => { say(""); load(); };
$("search").oninput = draw;
$("add").onclick = () => edit(null);
$("folder").onclick = () => {
  const n = prompt("Folder name (example: Sunday Service 12/27/2026)");
  if (n) change({op: "new_folder", name: n}, "Folder created.");
};
$("cancel").onclick = () => { $("editor").hidden = true; };
$("save").onclick = async () => {
  $("save").disabled = true;
  if (await change({op: "save_song", old: editing, title: $("title").value, lyrics: $("lyrics").value,
                    folder: $("where").value}, "Saved on the main PC.")) $("editor").hidden = true;
  $("save").disabled = false;
};
if (key) load();
</script></body></html>
"""
