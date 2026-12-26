"""Access control and audit log for TanghalDeck's Tailscale-only remote control.

Every person has their own 6-digit PIN and a list of permissions. A PIN is typed once to
sign in; after that the device holds a random session token. No network listener or
application state lives here, so this can be tested without opening a port or starting Tk.
"""
import base64
from collections import defaultdict, deque
import hashlib
import hmac
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import secrets
import threading
import time

PERMISSIONS = {
    "lyrics": "Present lyrics",
    "edit": "Edit songs and backgrounds",
    "bible": "Bible",
    "timer": "Timer",
    "ppt": "PowerPoint",
    "screens": "Black screen, message and media",
}
PIN_LENGTH = 6
FAILURE_WINDOW = 300           # one device: MAX_FAILURES wrong PINs inside this...
MAX_FAILURES = 5
LOCKOUT_SECONDS = 600          # ...blocks it this long
GLOBAL_WINDOW = 900            # all devices together, so switching address does not help
GLOBAL_MAX_FAILURES = 20
GLOBAL_LOCKOUT_SECONDS = 900
IDLE_SHORT = 12 * 3600         # signed out after this long unused
IDLE_REMEMBERED = 14 * 86400
MAX_AGE = 30 * 86400           # and after this long in any case
MAX_SESSIONS = 50
LOG_BYTES, LOG_BACKUPS = 2_000_000, 5


def client_is_allowed(ip):
    """Only loopback and Tailscale CGNAT addresses may reach remote control."""
    try:
        address = ipaddress.ip_address(ip)
    except (ValueError, TypeError):
        return False
    return address.is_loopback or address in ipaddress.ip_network("100.64.0.0/10")


def weak_pin(pin):
    """One repeated digit, a straight run, or a repeated pair or triple."""
    steps = {(int(b) - int(a)) % 10 for a, b in zip(pin, pin[1:])}
    return steps in ({0}, {1}, {9}) or pin == pin[:2] * 3 or pin == pin[:3] * 2


def seal(pin):
    """Encrypt a PIN with Windows' own protection (DPAPI), so that only this Windows account on
    this PC can read it back. "" where that is not available: a PIN is never saved as plain text."""
    try:
        import win32crypt
        return base64.b64encode(win32crypt.CryptProtectData(pin.encode(), None, None, None, None, 0)).decode()
    except Exception:
        return ""


def unseal(text):
    try:
        import win32crypt
        return win32crypt.CryptUnprotectData(base64.b64decode(text), None, None, None, 0)[1].decode()
    except Exception:
        return ""


class AccessError(ValueError):
    pass


class RemoteSecurity:
    def __init__(self, audit_path, config=None, save=None, clock=None):
        self.audit_path = Path(audit_path)
        self.config = config if config is not None else {}
        self._save = save or (lambda: None)
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._failures = defaultdict(deque)
        self._all_failures = deque()
        self._blocked_until = {}
        self._all_blocked_until = 0
        self._noted = set()           # one "blocked" line per lockout, so nobody can flood the log
        self.config.setdefault("users", {})
        self.config.setdefault("sessions", {})
        self.config.setdefault("pin_salt", secrets.token_hex(16))
        self.logger = logging.getLogger(f"tanghaldeck.remote_audit.{id(self)}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(self.audit_path, maxBytes=LOG_BYTES,
                                      backupCount=LOG_BACKUPS, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        self.logger.addHandler(handler)

    # ---------- people ----------
    def _hash(self, pin):
        return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(self.config["pin_salt"]),
                                   100_000).hex()

    def _checked_pin(self, pin, uid=None):
        """A usable PIN for this person; a random one when none was typed."""
        taken = {u["pin"] for other, u in self.config["users"].items() if other != uid}
        pin = str(pin or "").strip()
        if not pin:
            while True:
                pin = f"{secrets.randbelow(10 ** PIN_LENGTH):0{PIN_LENGTH}}"
                if not weak_pin(pin) and self._hash(pin) not in taken:
                    return pin
        if len(pin) != PIN_LENGTH or not (pin.isascii() and pin.isdigit()):
            raise AccessError(f"The PIN must be exactly {PIN_LENGTH} digits.")
        if weak_pin(pin):
            raise AccessError("That PIN is too easy to guess. Choose another.")
        if self._hash(pin) in taken:
            raise AccessError("Choose a different PIN.")
        return pin

    def _checked_name(self, name, uid=None):
        name = " ".join(str(name or "").split())[:40]
        if not name:
            raise AccessError("Enter a name.")
        if any(u["name"].casefold() == name.casefold()
               for other, u in self.config["users"].items() if other != uid):
            raise AccessError("That name is already on the list.")
        return name

    def users(self):
        with self._lock:
            return [{"id": uid, "name": u["name"], "perms": list(u["perms"]),
                     "first": bool(u.get("first")), "changed": u.get("changed", 0),
                     "seen": u.get("seen", 0)}
                    for uid, u in self.config["users"].items()]

    def add_user(self, name, perms, pin=""):
        """Returns (id, PIN). The PIN is shown once; only its hash is kept."""
        with self._lock:
            name, pin = self._checked_name(name), self._checked_pin(pin)
            uid = secrets.token_hex(8)
            self.config["users"][uid] = {"name": name, "pin": self._hash(pin), "sealed": seal(pin),
                                         "perms": [p for p in PERMISSIONS if p in perms],
                                         "first": True}       # offered their own PIN at first sign-in
            self._save()
            self.audit("person_added", "local", user=name)
            return uid, pin

    def update_user(self, uid, name, perms):
        with self._lock:
            user = self.config["users"][uid]
            user.update(name=self._checked_name(name, uid), perms=[p for p in PERMISSIONS if p in perms])
            self._save()
            self.audit("person_changed", "local", user=user["name"], detail=", ".join(user["perms"]))

    def set_pin(self, uid, pin=""):
        with self._lock:
            user = self.config["users"][uid]
            pin = self._checked_pin(pin, uid)
            user.update(pin=self._hash(pin), sealed=seal(pin), first=True, changed=0)
            self._drop(lambda s: s["user"] == uid)
            self.audit("pin_changed", "local", user=user["name"])
            return pin

    def remove_user(self, uid):
        with self._lock:
            user = self.config["users"].pop(uid)
            self._drop(lambda s: s["user"] == uid)
            self.audit("person_removed", "local", user=user["name"])

    def reveal_pin(self, uid):
        """The PIN for the owner of the main PC, or "" when no readable copy was saved."""
        with self._lock:
            user = self.config["users"][uid]
            pin = unseal(user["sealed"]) if user.get("sealed") else ""
            if pin:
                self.audit("pin_viewed", "local", user=user["name"])
            return pin

    # ---------- signing in ----------
    def _drop(self, match):
        sessions = self.config["sessions"]
        for token in [t for t, s in sessions.items() if match(s)]:
            del sessions[token]
        self._save()

    def locked_for(self, ip=None):
        with self._lock:
            until = max(self._all_blocked_until, self._blocked_until.get(ip, 0))
            return max(0, int(until - self._clock() + 0.999))

    def has_lockouts(self):
        with self._lock:
            return any(until > self._clock() for until in self._blocked_until.values())

    def unlock(self):
        with self._lock:
            self._failures.clear()
            self._all_failures.clear()
            self._blocked_until.clear()
            self._all_blocked_until = 0
            self._noted.clear()
            self.audit("unlocked", "local")

    def login(self, ip, pin, device="", remember=False):
        """Returns (token, "ok", 0), or (None, "invalid" or "locked", seconds to wait)."""
        with self._lock:
            now = self._clock()
            wait = self.locked_for(ip)
            if wait:
                if ip not in self._noted:
                    self._noted.add(ip)
                    self.audit("login_blocked", ip, device=device, seconds=wait)
                return None, "locked", wait
            pin = str(pin or "")
            digest = self._hash(pin[:32])
            uid = next((i for i, u in self.config["users"].items()
                        if hmac.compare_digest(u["pin"], digest)), None)
            if uid is None:
                wait = self._failed(ip, device)
                if wait:
                    return None, "locked", wait
                return None, "invalid", 0
            self._failures.pop(ip, None)
            user = self.config["users"][uid]
            if not user.get("sealed"):       # PINs made before this feature: kept from the next sign-in
                user["sealed"] = seal(pin)
            user["seen"] = now
            token = secrets.token_urlsafe(32)
            sessions = self.config["sessions"]
            while len(sessions) >= MAX_SESSIONS:
                del sessions[min(sessions, key=lambda t: sessions[t]["seen"])]
            sessions[_digest(token)] = {"user": uid, "ip": ip, "device": str(device)[:60],
                                        "created": now, "seen": now, "remember": bool(remember)}
            self._save()
            self.audit("signed_in", ip, user=self.config["users"][uid]["name"], device=device)
            return token, "ok", 0

    def _failed(self, ip, device):
        """Count a wrong guess. Returns the seconds now locked, or 0."""
        now = self._clock()
        for queue, window in ((self._failures[ip], FAILURE_WINDOW), (self._all_failures, GLOBAL_WINDOW)):
            while queue and now - queue[0] > window:
                queue.popleft()
            queue.append(now)
        self.audit("login_failed", ip, device=device, failures=len(self._failures[ip]))
        if len(self._failures[ip]) >= MAX_FAILURES:
            self._blocked_until[ip] = now + LOCKOUT_SECONDS
            self._failures.pop(ip)
        if len(self._all_failures) >= GLOBAL_MAX_FAILURES:
            self._all_blocked_until = now + GLOBAL_LOCKOUT_SECONDS
            self._all_failures.clear()
        wait = self.locked_for(ip)
        if wait:
            self._noted.discard(ip)
            self.audit("login_lockout", ip, device=device, seconds=wait)
        return wait

    def first_time(self, uid):
        with self._lock:
            return bool(self.config["users"].get(uid, {}).get("first"))

    def choose_pin(self, token, ip, pin=None, current=None):
        """A signed-in person may change their PIN at any time; pin=None keeps the given one, first sign-in only."""
        with self._lock:
            who = self.session(token, ip)
            user = self.config["users"].get(who["uid"]) if who else None
            if not user or (pin is None and not user.get("first")):
                raise AccessError("Ask the main PC for a new PIN.")
            if pin is not None:
                if self.locked_for(ip):
                    raise AccessError("Too many tries. Try again later.")
                pin = str(pin)
                if not pin:
                    raise AccessError("Enter a 6-digit PIN.")
                if not user.get("first"):       # changing it again: prove you know the one in use
                    current = str(current or "")
                    if not current:
                        raise AccessError("Enter your current PIN first.")
                    if not hmac.compare_digest(user["pin"], self._hash(current[:32])):
                        self._failed(ip, who["device"])   # counts like a wrong sign-in, so it cannot be guessed
                        raise AccessError("Current PIN is incorrect. Your PIN was not changed.")
                try:
                    pin = self._checked_pin(pin, who["uid"])
                except AccessError:
                    # "someone else has it" must not become a free way to find other people's PINs
                    if any(u["pin"] == self._hash(pin[:32]) for i, u in self.config["users"].items()
                           if i != who["uid"]):
                        self._failed(ip, who["device"])
                    raise
                if self._hash(pin) == user["pin"]:
                    raise AccessError("Choose a PIN different from your current one.")
                user.update(pin=self._hash(pin), sealed=seal(pin), changed=self._clock())
                self._drop(lambda s: s["user"] == who["uid"] and s is not self.config["sessions"][who["sid"]])
            user["first"] = False
            self._save()
            self.audit("pin_kept" if pin is None else "pin_changed_by_user", ip, user=who["name"],
                       device=who["device"])

    def _expired(self, s):
        now = self._clock()
        return now - s["seen"] > (IDLE_REMEMBERED if s["remember"] else IDLE_SHORT) or now - s["created"] > MAX_AGE

    def session(self, token, ip):
        """Who this token belongs to, with their permissions as they are now; else None."""
        if not token:
            return None
        with self._lock:
            key = _digest(token)
            s = self.config["sessions"].get(key)
            user = self.config["users"].get(s["user"]) if s else None
            if user is None:
                return None
            if self._expired(s):
                self._drop(lambda other: other is s)
                return None
            stale = self._clock() - s["seen"] > 300 or s["ip"] != ip
            s.update(seen=self._clock(), ip=ip)
            user["seen"] = s["seen"]            # kept after sign-out, for "Last active"
            if stale:                 # not on every poll: that would rewrite the file all day
                self._save()
            return {"sid": key, "uid": s["user"], "name": user["name"], "perms": list(user["perms"]),
                    "device": s["device"]}

    def sessions(self):
        with self._lock:
            self._drop(self._expired)
            return [{"sid": key, "name": self.config["users"][s["user"]]["name"], "device": s["device"],
                     "ip": s["ip"], "seen": s["seen"]}
                    for key, s in self.config["sessions"].items() if s["user"] in self.config["users"]]

    def active_users(self, within=30):
        """Ids of the people whose device has contacted the main PC in the last few seconds."""
        with self._lock:
            now = self._clock()
            return {s["user"] for s in self.config["sessions"].values() if now - s["seen"] <= within}

    def sign_out(self, sid, ip="local"):
        with self._lock:
            s = self.config["sessions"].pop(sid, None)
            if s:
                self._save()
                self.audit("signed_out", ip, device=s["device"],
                           user=self.config["users"].get(s["user"], {}).get("name", ""))

    def sign_out_all(self):
        with self._lock:
            self._drop(lambda s: True)
            self.audit("everyone_signed_out", "local")

    # ---------- audit log ----------
    def audit(self, event, ip, **details):
        """Write only bounded, non-secret metadata; never pass PINs, tokens or request bodies."""
        safe = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._clock())),
                "event": str(event)[:48], "client": str(ip)[:64]}
        for key in ("user", "device", "operation", "action", "detail", "result", "failures",
                    "seconds", "file_type"):
            if details.get(key) not in (None, ""):
                safe[key] = str(details[key])[:100]
        with self._lock:
            self.logger.info(json.dumps(safe, ensure_ascii=True, separators=(",", ":")))

    def read_audit(self, limit=1000):
        """The newest entries first, continuing into the rotated files."""
        rows = []
        with self._lock:
            for n in range(LOG_BACKUPS + 1):
                path = Path(f"{self.audit_path}.{n}") if n else self.audit_path
                try:
                    lines = path.read_text(encoding="utf-8").splitlines()
                except OSError:
                    continue
                for line in reversed(lines):
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict):
                        rows.append(row)
                        if len(rows) >= limit:
                            return rows
        return rows

    def clear_audit(self):
        """Delete the whole log, old rotated files too. Nothing is written afterwards.
        Raises OSError when Windows will not let a file go."""
        with self._lock:
            for handler in self.logger.handlers:
                handler.close()                # it reopens by itself at the next entry
            for n in range(LOG_BACKUPS, -1, -1):
                Path(f"{self.audit_path}.{n}" if n else self.audit_path).unlink(missing_ok=True)

    def close(self):
        with self._lock:
            for handler in list(self.logger.handlers):
                self.logger.removeHandler(handler)
                handler.close()


def _digest(token):
    return hashlib.sha256(str(token).encode()).hexdigest()
