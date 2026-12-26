"""Access control for remote access: PINs, permissions, lockout, sessions and the activity log."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import remote_access
import remote_security as rs


class AccessControlTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.now = [1_000_000.0]
        self.config = {}
        self.security = rs.RemoteSecurity(Path(self.folder.name) / "audit.log", self.config,
                                          clock=lambda: self.now[0])

    def tearDown(self):
        self.security.close()
        self.folder.cleanup()

    def login(self, pin, ip="100.64.0.2", **kw):
        return self.security.login(ip, pin, **kw)

    def test_pins_are_six_digits_unique_and_not_stored(self):
        _, pin = self.security.add_user("Ana", ["lyrics"])
        self.assertRegex(pin, r"^\d{6}$")
        for bad in ("123456", "000000", "121212", "12345", "abcdef", pin):
            with self.assertRaises(rs.AccessError):
                self.security.add_user("Ben", [], bad)
        self.assertNotIn(f'"{pin}"', json.dumps(self.config))

    def test_token_gives_current_permissions_and_is_not_stored(self):
        uid, pin = self.security.add_user("Ana", ["lyrics"])
        token = self.login(pin)[0]
        self.assertEqual(self.security.session(token, "100.64.0.2")["perms"], ["lyrics"])
        self.security.update_user(uid, "Ana", ["ppt"])
        self.assertEqual(self.security.session(token, "100.64.0.2")["perms"], ["ppt"])
        self.assertNotIn(token, json.dumps(self.config))

    def test_new_pin_or_removal_signs_the_person_out(self):
        uid, pin = self.security.add_user("Ana", [])
        token = self.login(pin)[0]
        new = self.security.set_pin(uid)
        self.assertIsNone(self.security.session(token, "100.64.0.2"))
        token = self.login(new)[0]
        self.security.remove_user(uid)
        self.assertIsNone(self.security.session(token, "100.64.0.2"))
        self.assertIsNone(self.login(new)[0])

    def test_one_device_is_locked_after_five_wrong_pins(self):
        _, pin = self.security.add_user("Ana", [], "482913")
        for _ in range(rs.MAX_FAILURES - 1):
            self.assertEqual(self.login("000001")[1], "invalid")
        self.assertEqual(self.login("000001")[1], "locked")
        self.assertEqual(self.login(pin)[1], "locked")
        self.assertEqual(self.login(pin, "100.64.0.3")[1], "ok")
        self.now[0] += rs.LOCKOUT_SECONDS + 1
        self.assertEqual(self.login(pin)[1], "ok")

    def test_guessing_from_many_devices_locks_everyone_until_unlocked(self):
        _, pin = self.security.add_user("Ana", [], "482913")
        token = self.login(pin)[0]
        for n in range(rs.GLOBAL_MAX_FAILURES):
            self.login("000001", f"100.64.1.{n}")
        self.assertEqual(self.login(pin, "100.64.9.9")[1], "locked")
        self.assertIsNotNone(self.security.session(token, "100.64.0.2"))     # people signed in carry on
        self.security.unlock()
        self.assertEqual(self.login(pin, "100.64.9.9")[1], "ok")

    def test_unused_sessions_expire(self):
        _, pin = self.security.add_user("Ana", [])
        short, long = self.login(pin)[0], self.login(pin, remember=True)[0]
        self.now[0] += rs.IDLE_SHORT + 1
        self.assertIsNone(self.security.session(short, "100.64.0.2"))
        self.assertIsNotNone(self.security.session(long, "100.64.0.2"))
        self.now[0] += rs.MAX_AGE
        self.assertIsNone(self.security.session(long, "100.64.0.2"))

    def test_log_names_the_person_but_never_the_pin(self):
        _, pin = self.security.add_user("Ana", [], "482913")
        token = self.login(pin, device="Safari on iPhone")[0]
        self.login("111222")
        text = (Path(self.folder.name) / "audit.log").read_text(encoding="utf-8")
        for secret in (pin, "111222", token):
            self.assertNotIn(secret, text)
        newest = self.security.read_audit()
        self.assertEqual(newest[0]["event"], "login_failed")
        self.assertEqual(newest[1]["user"], "Ana")

    def test_a_signed_in_person_can_change_their_pin_again(self):
        _, pin = self.security.add_user("Ana", [], "482913")
        token, other = self.login(pin)[0], self.login(pin)[0]
        self.security.choose_pin(token, "100.64.0.2", "739154")
        self.assertIsNone(self.login(pin)[0])
        self.assertIsNotNone(self.login("739154")[0])
        self.assertIsNotNone(self.security.session(token, "100.64.0.2"))
        self.assertIsNone(self.security.session(other, "100.64.0.2"))
        self.assertTrue(self.security.users()[0]["changed"])
        for wrong in (None, "000001"):
            with self.assertRaises(rs.AccessError):
                self.security.choose_pin(token, "100.64.0.2", "615283", wrong)
        self.security.choose_pin(token, "100.64.0.2", "615283", "739154")
        self.assertIsNone(self.login("739154")[0])
        self.assertIsNotNone(self.login("615283")[0])
        with self.assertRaises(rs.AccessError):          # "keep" is only for the first sign-in
            self.security.choose_pin(token, "100.64.0.2")

    def test_choosing_a_pin_cannot_be_used_to_guess_other_pins(self):
        self.security.add_user("Ben", [], "739154")
        _, pin = self.security.add_user("Ana", [], "482913")
        token = self.login(pin)[0]
        for _ in range(rs.MAX_FAILURES):
            with self.assertRaises(rs.AccessError):
                self.security.choose_pin(token, "100.64.0.2", "739154")
        self.assertTrue(self.security.locked_for("100.64.0.2"))

    def test_every_operation_needs_a_permission(self):
        self.assertEqual(remote_access.needed({"op": "delete_song"}), ("edit",))
        self.assertEqual(remote_access.needed({"op": "screen", "action": "black"}), ("screens",))
        self.assertEqual(remote_access.needed({"op": "ppt", "action": "next"}), ("ppt",))
        with self.assertRaises(ValueError):
            remote_access.needed({"op": "camera"})




class BibleSearchTests(unittest.TestCase):
    def test_browser_bible_search_finds_the_bundled_verses(self):
        import sys
        app = type("App", (), {})()
        sys.modules[type(app).__module__].DATA_DIR = Path("no-such-folder")
        self.assertTrue(remote_access.bible_search(app, "John 3:16")["results"])
