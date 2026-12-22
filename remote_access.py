"""Remote access: edit saved lyrics from another computer's browser, over Tailscale.

The web server runs on its own threads. Anything that touches the songs is handed to the Tk
thread through a queue, because Tkinter must only be used from there.
"""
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

            def reply(self, status, body, kind="application/json"):
                body = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind + "; charset=utf-8")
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
                        self.reply(200, PAGE, "text/html")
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


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Display Control - Remote lyrics</title>
<style>
body{margin:0 auto;max-width:760px;padding:16px;font:15px system-ui,sans-serif;background:#15161a;color:#f2f2f2}
input,textarea,select{box-sizing:border-box;width:100%;padding:9px;margin:4px 0;background:#0b0d11;color:#f2f2f2;border:1px solid #333;font:inherit}
button{padding:8px 14px;margin:3px 3px 3px 0;background:#2b313c;color:#f2f2f2;border:0;cursor:pointer;font:inherit}
button.main{background:#ffd900;color:#171717;font-weight:600}
h2{font-size:16px;margin:18px 0 4px}
.song{display:flex;justify-content:space-between;align-items:center;background:#1d2027;padding:4px 10px;margin-top:2px}
#message{color:#ffd900;min-height:20px}
</style></head><body>
<h1>Remote lyrics</h1>
<div id="message"></div>
<div id="login"><input id="key" type="password" placeholder="Access key from the main PC">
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
let key = sessionStorage.getItem("key") || "", data = {songs: [], folders: []}, editing = null;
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
$("logout").onclick = () => { sessionStorage.removeItem("key"); location.reload(); };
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
