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
import re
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


def slides(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()] or [text]


def control_screen(app, data):
    """Present, step through or close lyrics on a screen of the main PC. Runs on the Tk thread."""
    mon = next((m for m in app.mons if m.idx == data.get("display")), None)
    if mon is None:
        raise Conflict("That screen is no longer connected.")
    window = app.windows.get(mon.idx)
    showing = window is not None and window.mode == "lyrics"
    if data["op"] == "close":
        if showing:                                   # never closes a timer, video and so on
            app.close_display(mon.idx)
        return
    if data["op"] == "step":
        if showing:
            app.lyrics_page = window.lyrics_page
            app.lyrics_step(1 if data.get("delta", 0) > 0 else -1)
        return
    old = data.get("old") or {}
    song = next((s for s in app.lyrics_songs
                 if all(str(s.get(k) or "").strip() == str(old.get(k) or "").strip()
                        for k in ("title", "lyrics", "folder"))), None)
    if song is None:
        raise Conflict("This song was changed on the main PC. The list has been reloaded.")
    here = app.controller_monitor()
    if here and here.idx == mon.idx:                  # checked here so no message box opens on the PC
        raise ValueError("The control window is on that screen. Choose another screen.")
    pages = slides(song.get("lyrics", ""))
    page = max(0, min(len(pages) - 1, int(data.get("page") or 0)))
    app.lyrics_target = mon
    if not (showing and window.arg.get("song") is song and window.arg.get("pages") == pages):
        app.show(mon, "lyrics", {"title": song.get("title", "Song"), "pages": pages, "song": song,
                                 "style": app.style_for(song)})
        window = app.windows.get(mon.idx)
    app.lyrics_page = window.lyrics_page = page
    window.draw_lyrics()


def library(app):
    keys = ("title", "lyrics", "folder")
    here = app.controller_monitor()
    live = {}
    for idx, window in app.windows.items():
        if window.mode == "lyrics":
            pages = window.arg.get("pages") or [""]
            page = max(0, min(len(pages) - 1, window.lyrics_page))
            live[str(idx)] = {"title": window.arg.get("title", "Song"), "page": page,
                              "total": len(pages), "text": pages[page]}
    return {"folders": list(app.lyrics_folders), "live": live,
            "displays": [{"idx": m.idx, "name": app.display_name(m), "here": bool(here and here.idx == m.idx)}
                         for m in app.mons],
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
                        screen = data.get("op") in ("present", "step", "close")
                        (control_screen if screen else apply_change)(remote.app, data)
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


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Display Remote">
<meta name="apple-mobile-web-app-status-bar-style" content="black">
<meta name="theme-color" content="#14161a">
<link rel="apple-touch-icon" href="/icon.png"><link rel="icon" href="/icon.png">
<title>Display Remote</title>
<style>
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;font:15px "Segoe UI",system-ui,sans-serif;background:#14161a;color:#f1f2f4;padding:env(safe-area-inset-top) 0 0}
input,textarea,select{width:100%;padding:10px;background:#0d0e11;color:#f1f2f4;border:0;font:16px inherit}
button{min-height:44px;padding:8px 12px;background:#2b2f37;color:#f1f2f4;border:0;font:inherit;cursor:pointer}
button.main{background:#ffd400;color:#14161a;font-weight:700}
button:disabled{opacity:.45}
.card{background:#1e2127;margin:8px;padding:10px}
header{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px}
h1{font-size:21px;margin:0}
header label{display:flex;align-items:center;gap:6px;color:#9aa1ad;font-size:13px}
header select{width:auto;max-width:190px;padding:6px}
.label{font-weight:700;margin:0 0 6px}
.muted{color:#9aa1ad}
#message{color:#ffd400;margin:0 12px;min-height:18px;font-size:14px}
#preview{aspect-ratio:16/9;display:flex;align-items:center;justify-content:center;text-align:center;white-space:pre-wrap;overflow:hidden;padding:6%;
 font-weight:700;font-size:clamp(17px,4.5vw,32px);text-shadow:2px 2px 0 #000;
 background:radial-gradient(120% 55% at 25% 75%,#d64b3c 55%,transparent 56%),radial-gradient(120% 60% at 85% 60%,#7c2b27 55%,transparent 56%),linear-gradient(#10091f 5%,#3b1412 20% 80%,#10091f)}
#status{font-size:13px;margin:6px 0}
.controls{display:grid;grid-template-columns:1fr 1fr;gap:6px}
#list{margin-top:8px;background:#0d0e11;padding-bottom:8px}
.folder{display:flex;align-items:center;background:#2b313c;margin-top:4px}
.folder b{flex:1;padding:11px 8px;cursor:pointer;overflow-wrap:anywhere}
.folder button{background:none;font-size:13px;padding:6px 9px}
.red{color:#ff7b7b}
.song{display:flex;justify-content:space-between;gap:8px;background:#191c22;padding:11px 9px;margin-top:2px;font-weight:700;cursor:pointer;overflow-wrap:anywhere}
.song.on{background:#ffd400;color:#171717}
.inside{margin-left:14px}
.slide{margin:6px 8px;padding:10px;background:#171a20;border:1px solid #a92727;white-space:pre-wrap;cursor:pointer;font-size:14px}
.slide.on{background:#252a33;border-color:#ffd400}
#actions{position:sticky;bottom:0;display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;background:#1e2127;padding:8px 8px calc(8px + env(safe-area-inset-bottom))}
.overlay{position:fixed;inset:0;background:#000a;display:flex;align-items:center;justify-content:center;padding:env(safe-area-inset-top) 8px env(safe-area-inset-bottom)}
#dialog{background:#14161a;width:100%;max-width:800px;height:94%;display:flex;flex-direction:column;border:1px solid #343942}
.bar{display:flex;justify-content:space-between;align-items:center;background:#f3f3f3;color:#111;padding:0 0 0 12px}
.bar button{background:none;color:#111;font-size:20px;width:48px}
.body{flex:1;display:flex;flex-direction:column;padding:10px;min-height:0;gap:6px}
.tools{display:grid;grid-template-columns:1fr 1fr;gap:6px;background:#1e2127;padding:6px}
#lyrics{flex:1;min-height:90px;resize:none}
#note{color:#ffd400;font-size:13px}
.foot{display:flex;justify-content:flex-end;gap:8px;background:#1e2127;padding:9px}
#login{max-width:420px;margin:40px auto}
#login input[type=checkbox]{width:auto;margin-right:8px}
@media (min-width:800px){
 main{display:grid;grid-template-columns:340px 1fr;align-items:start}
 #right{grid-column:2;grid-row:1;position:sticky;top:0}
 #left{grid-column:1;grid-row:1}
 #list{max-height:60vh;overflow:auto}
 .controls{grid-template-columns:repeat(4,1fr)}
}
</style></head><body>
<div id="login" class="card"><h1>SAVED LYRICS</h1><p class="muted">Connect to your main PC.</p>
<input id="key" type="password" placeholder="Access key">
<p><label><input id="remember" type="checkbox">Remember the key on this device (only if it is yours)</label></p>
<button class="main" id="connect">Connect</button></div>
<div id="message"></div>
<div id="app" hidden>
<header class="card"><h1>SAVED LYRICS</h1><label>Presenting to <select id="display"></select></label></header>
<main>
<section id="right" class="card"><div class="label muted">PRESENTATION PREVIEW</div>
<div id="preview"></div><div id="status" class="muted"></div>
<div class="controls"><button id="prev">◀ Previous</button><button class="main" id="next">Next ▶</button>
<button class="main" id="present">Present song</button><button id="close" class="red">Close screen</button></div></section>
<section id="left" class="card"><div class="label">Find a song</div><input id="search">
<button id="folder" style="width:100%;margin-top:8px">＋ New Folder</button><div id="list"></div></section>
</main>
<div id="actions"><button id="add">＋ New</button><button id="edit">Edit</button><button id="remove">Delete</button></div>
<p style="text-align:center"><button id="logout">Disconnect</button></p>
</div>
<div id="editor" class="overlay" hidden><div id="dialog">
<div class="bar"><b id="heading"></b><button id="x" aria-label="Close">✕</button></div>
<div class="body"><b>Folder</b><select id="where"></select><b>Song title</b><input id="title">
<b>Lyrics</b><div class="tools"><button id="upper">Uppercase Converter</button><button id="lower">Lowercase Converter</button>
<button class="main" id="auto">Auto Space Verse</button><button id="spaces">All Spaces</button></div>
<div id="note"></div><textarea id="lyrics" placeholder="Leave an empty line between slides"></textarea></div>
<div class="foot"><button class="main" id="save">Save Song</button><button id="cancel">Cancel</button></div></div></div>
<script>
const $ = id => document.getElementById(id);
let key = localStorage.getItem("key") || sessionStorage.getItem("key") || "";
let data = {songs: [], folders: [], displays: [], live: {}}, shown = "", connected = false;
let selected = null, expanded = false, page = 0, editing = null, busy = false;
const open = new Set();
let current = "";
const say = t => { $("message").textContent = t; };
const id = s => JSON.stringify([s.title, s.folder, s.lyrics]);
const pages = s => s.lyrics.trim().split(/\n\s*\n/).map(p => p.trim()).filter(p => p);
const song = () => data.songs.find(s => id(s) === selected);
const live = () => data.live[$("display").value];

async function call(path, body) {
  const r = await fetch(path, {method: body ? "POST" : "GET", headers: {"X-Key": key},
                               body: body ? JSON.stringify(body) : undefined});
  const j = await r.json();
  if (!r.ok) throw Object.assign(new Error(j.error), {status: r.status});
  return j;
}
function accept(j) {
  const text = JSON.stringify(j);
  if (text !== shown) { shown = text; data = j; draw(); }
}
function showLogin() { connected = false; $("app").hidden = true; $("editor").hidden = true; $("login").hidden = false; }
async function load() {
  try {
    accept(await call("/api/library"));
    sessionStorage.setItem("key", key);
    if ($("remember").checked) localStorage.setItem("key", key);
    if (!connected) say("");
    connected = true; $("login").hidden = true; $("app").hidden = false;
  } catch (e) {
    say(e.status ? e.message : "Cannot reach the main PC.");
    if (e.status === 401) showLogin();
  }
}
async function change(body, done) {
  if (busy) return false;
  busy = true;
  try { accept(await call("/api/change", body)); say(done || ""); return true; }
  catch (e) {
    say(e.status ? e.message : "Cannot reach the main PC. Your change may not be saved.");
    if (e.status === 409) await load();
    return false;
  } finally { busy = false; }
}
function el(tag, cls, text, click) {
  const n = document.createElement(tag); n.className = cls; n.textContent = text;
  if (click) n.onclick = click; return n;
}
function draw() {
  const choice = $("display").value;
  $("display").textContent = "";
  for (const d of data.displays) {
    const o = el("option", "", d.name + (d.here ? " (control window)" : "")); o.value = d.idx; o.disabled = d.here;
    $("display").append(o);
  }
  const usable = data.displays.filter(d => !d.here);
  $("display").value = usable.some(d => String(d.idx) === choice) ? choice : usable.length ? usable[0].idx : "";
  drawList(); drawPreview();
}
function drawList() {
  const q = $("search").value.trim().toLowerCase(), list = $("list");
  list.textContent = "";
  for (const name of [...data.folders, ""]) {
    const songs = data.songs.filter(s => s.folder === name &&
      (s.title + " " + s.lyrics + " " + s.folder).toLowerCase().includes(q));
    if (!songs.length && (q || !name)) continue;
    const isOpen = !name || q || open.has(name);
    if (name) {
      const row = el("div", "folder", "");
      row.append(el("b", "", (isOpen ? "▼  " : "▶  ") + name + "  (" + songs.length + ")", () => {
        if (open.has(name)) { open.delete(name); current = ""; } else { open.add(name); current = name; }
        drawList();
      }), el("button", "", "Rename", async () => {
        const n = (prompt("Folder name", name) || "").trim();
        if (n && n !== name && await change({op: "rename_folder", folder: name, name: n}, "Folder renamed.")) {
          if (open.delete(name)) open.add(n);
          if (current === name) current = n;
          drawList();
        }
      }), el("button", "red", "Delete", () => {
        if (confirm("Delete the folder " + name + "? Its songs are kept."))
          change({op: "delete_folder", folder: name}, "Folder deleted.");
      }));
      list.append(row);
    } else if (data.folders.length) list.append(el("div", "muted", "Not in a folder"));
    if (!isOpen) continue;
    for (const s of songs) {
      const on = id(s) === selected, inside = name ? " inside" : "";
      const row = el("div", "song" + (on ? " on" : "") + inside, "", () => {
        expanded = !(on && expanded); selected = id(s); if (!on) page = 0; drawList(); drawPreview();
      });
      row.append(el("span", "", s.title), el("span", "", on && expanded ? "▼" : "▶"));
      list.append(row);
      if (on && expanded) pages(s).forEach((text, i) => list.append(
        el("div", "slide" + (i === page ? " on" : "") + inside, text, () => {
          page = i; drawList(); drawPreview();
          if (live()) present();          // already on screen: jump to this slide, as on the PC
        })));
    }
  }
  if (!list.children.length) list.append(el("div", "muted", "No saved songs found"));
}
function drawPreview() {
  const now = live(), s = song(), list = s ? pages(s) : [];
  // while the selected song is on screen, follow the screen
  if (now && s && now.title === s.title && now.text === (list[now.page] || "") && page !== now.page) {
    page = now.page; drawList();
  }
  page = Math.max(0, Math.min(page, list.length - 1));
  const onScreen = now && (!s || now.title === s.title);
  $("preview").textContent = onScreen ? now.text : s ? list[page] || "" : "Select a song or add a new song";
  $("status").textContent = now ? "LIVE: " + now.title + " (" + (now.page + 1) + " of " + now.total + ")"
                                : !$("display").value ? "No second screen is available on the main PC."
                                : "Not on screen (the preview shows the words only)";
  $("present").disabled = !s || !$("display").value;
  $("close").disabled = !now;
  $("edit").disabled = $("remove").disabled = !s;
  $("prev").disabled = $("next").disabled = !now && !s;
}
function present() {
  const s = song();
  if (s) change({op: "present", old: s, page: page, display: Number($("display").value)});
}
function step(delta) {
  if (live()) return change({op: "step", delta: delta, display: Number($("display").value)});
  page += delta; drawPreview(); drawList();
}
function edit(s) {
  editing = s;
  $("heading").textContent = s ? "Edit Song" : "New Song";
  $("where").textContent = "";
  for (const name of ["", ...data.folders]) {
    const o = el("option", "", name || "(No folder)"); o.value = name; $("where").append(o);
  }
  $("where").value = s ? s.folder : current;
  $("title").value = s ? s.title : "";
  $("lyrics").value = s ? s.lyrics : "";
  $("note").textContent = "";
  $("editor").hidden = false;
}
// the same text tools as the PC's song editor
const clean = () => $("lyrics").value.replace(/\r\n?/g, "\n");
$("upper").onclick = () => { $("lyrics").value = clean().toUpperCase(); };
$("lower").onclick = () => { $("lyrics").value = clean().toLowerCase(); };
$("spaces").onclick = () => {
  const lines = clean().split("\n").map(l => l.trim()).filter(l => l);
  if (lines.length) $("lyrics").value = lines.join("\n\n");
  $("note").textContent = lines.length ? "Done! " + lines.length + " lines, one per slide." : "Enter some lyrics first.";
};
$("auto").onclick = () => {
  const heading = /^\s*\[?\s*(?:verse\s*\d*|chorus|pre[- ]?chorus|bridge|intro|outro|tag|refrain|interlude)\s*\]?\s*:?\s*$/i;
  const slides = [];
  for (const block of clean().split(/\n\s*\n/)) {
    const lines = block.split("\n").map(l => l.replace(/[ \t]+/g, " ").trim()).filter(l => l);
    if (!lines.length) continue;
    const head = heading.test(lines[0]) ? lines.shift() : "";
    if (!lines.length) slides.push(head);
    for (let i = 0; i < lines.length; i += 2) {
      const part = lines.slice(i, i + 2);
      if (head && !i) part.unshift(head);
      slides.push(part.join("\n"));
    }
  }
  if (slides.length) $("lyrics").value = slides.join("\n\n");
  $("note").textContent = slides.length ? "Done! " + slides.length + " slides." : "Enter some lyrics first.";
};
$("save").onclick = async () => {
  const s = {title: $("title").value.trim(), lyrics: clean().trim(), folder: $("where").value};
  if (!s.title || !s.lyrics) { $("note").textContent = "Enter a song title and lyrics."; return; }
  const before = [selected, expanded];
  selected = id(s); expanded = true; page = 0;
  if (s.folder) open.add(s.folder);
  if (await change({op: "save_song", old: editing, ...s}, "Saved on the main PC.")) { $("editor").hidden = true; draw(); }
  else { [selected, expanded] = before; $("note").textContent = $("message").textContent; }
};
$("cancel").onclick = $("x").onclick = () => { $("editor").hidden = true; };
$("add").onclick = () => edit(null);
$("edit").onclick = () => { if (song()) edit(song()); };
$("remove").onclick = () => {
  const s = song();
  if (s && confirm("Delete " + s.title + "?")) change({op: "delete_song", old: s}, "Song deleted.");
};
$("folder").onclick = async () => {
  const n = (prompt("Folder name (example: Sunday Service 12/27/2026)") || "").trim();
  if (n && await change({op: "new_folder", name: n}, "Folder created.")) { open.add(n); current = n; drawList(); }
};
$("present").onclick = present;
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("close").onclick = () => change({op: "close", display: Number($("display").value)});
$("display").onchange = drawPreview;
$("search").oninput = drawList;
$("connect").onclick = () => { key = $("key").value.trim().toLowerCase(); say(""); load(); };
$("key").onkeydown = e => { if (e.key === "Enter") $("connect").click(); };
$("logout").onclick = () => { sessionStorage.removeItem("key"); localStorage.removeItem("key"); location.reload(); };
setInterval(() => { if (connected && !busy && !document.hidden) load(); }, 3000);   // follow the main PC
if (key) load();
</script></body></html>
"""
