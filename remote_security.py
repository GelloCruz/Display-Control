"""Security helpers for TanghalDeck's Tailscale-only remote control service.

No network listener or application state lives here, so the controls can be tested
without opening a port or starting the Tk application.
"""
from collections import defaultdict, deque
import hmac
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import secrets
import threading
import time

KEY_BYTES = 32                 # 256-bit access key
FAILURE_WINDOW = 300           # seconds
MAX_FAILURES = 5
LOCKOUT_SECONDS = 600


def new_access_key():
    return secrets.token_hex(KEY_BYTES)


def ensure_access_key(config):
    """Upgrade weak/legacy keys once; retain existing modern keys."""
    key = str(config.get("key", "")).strip().lower()
    if len(key) != KEY_BYTES * 2 or any(c not in "0123456789abcdef" for c in key):
        key = new_access_key()
        config["key"] = key
        return key, True
    config["key"] = key
    return key, False


def client_is_allowed(ip):
    """Only loopback and Tailscale CGNAT addresses may reach remote control."""
    try:
        address = ipaddress.ip_address(ip)
    except (ValueError, TypeError):
        return False
    return address.is_loopback or address in ipaddress.ip_network("100.64.0.0/10")


class RemoteSecurity:
    def __init__(self, audit_path, clock=None):
        self.audit_path = Path(audit_path)
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._failures = defaultdict(deque)
        self._blocked_until = {}
        self.logger = logging.getLogger(f"tanghaldeck.remote_audit.{id(self)}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(self.audit_path, maxBytes=1_000_000,
                                      backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        self.logger.addHandler(handler)

    def authenticate(self, ip, provided, expected):
        """Return (allowed, reason, retry_after); never log or retain supplied keys."""
        now = self._clock()
        with self._lock:
            blocked = self._blocked_until.get(ip, 0)
            if blocked > now:
                self.audit("auth_blocked", ip, retry_after=int(blocked - now))
                return False, "locked", max(1, int(blocked - now))
            if hmac.compare_digest(str(provided or "").strip().lower(), str(expected or "")):
                self._failures.pop(ip, None)
                self._blocked_until.pop(ip, None)
                return True, "ok", 0
            failures = self._failures[ip]
            while failures and now - failures[0] > FAILURE_WINDOW:
                failures.popleft()
            failures.append(now)
            if len(failures) >= MAX_FAILURES:
                self._blocked_until[ip] = now + LOCKOUT_SECONDS
                self.audit("auth_lockout", ip, failures=len(failures), seconds=LOCKOUT_SECONDS)
                return False, "locked", LOCKOUT_SECONDS
            self.audit("auth_failed", ip, failures=len(failures))
            return False, "invalid", 0

    def audit(self, event, ip, **details):
        """Write only bounded, non-secret metadata; never pass request bodies here."""
        safe = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._clock())),
                "event": str(event)[:48], "client": str(ip)[:64]}
        for key, value in details.items():
            if key in {"operation", "action", "result", "failures", "seconds", "retry_after", "file_type"}:
                safe[key] = str(value)[:64]
        with self._lock:
            self.logger.info(json.dumps(safe, ensure_ascii=True, separators=(",", ":")))

    def close(self):
        with self._lock:
            for handler in list(self.logger.handlers):
                self.logger.removeHandler(handler)
                handler.close()
