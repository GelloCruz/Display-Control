"""Regression checks for Stability Batch 05 remote-access security."""
from pathlib import Path
import unittest


class Batch05RemoteSecurityTests(unittest.TestCase):
    def test_remote_security_key_is_256_bits_and_legacy_key_upgrades(self):
        import remote_security
        config = {"key": "short-key"}
        key, changed = remote_security.ensure_access_key(config)
        self.assertTrue(changed)
        self.assertEqual(len(key), 64)
        self.assertEqual(config["key"], key)
        same, changed_again = remote_security.ensure_access_key(config)
        self.assertEqual(same, key)
        self.assertFalse(changed_again)

    def test_remote_security_allows_only_loopback_and_tailscale_ranges(self):
        import remote_security
        self.assertTrue(remote_security.client_is_allowed("127.0.0.1"))
        self.assertTrue(remote_security.client_is_allowed("100.90.1.2"))
        self.assertFalse(remote_security.client_is_allowed("192.168.1.20"))
        self.assertFalse(remote_security.client_is_allowed("not-an-ip"))

    def test_remote_security_locks_out_repeated_bad_keys(self):
        import remote_security
        from tempfile import TemporaryDirectory
        now = [1000.0]
        with TemporaryDirectory() as folder:
            security = remote_security.RemoteSecurity(Path(folder) / "audit.log", clock=lambda: now[0])
            try:
                for _ in range(remote_security.MAX_FAILURES - 1):
                    self.assertEqual(security.authenticate("100.64.0.2", "wrong", "right")[1], "invalid")
                allowed, reason, retry = security.authenticate("100.64.0.2", "wrong", "right")
                self.assertFalse(allowed)
                self.assertEqual(reason, "locked")
                self.assertEqual(retry, remote_security.LOCKOUT_SECONDS)
                self.assertEqual(security.authenticate("100.64.0.2", "right", "right")[1], "locked")
                now[0] += remote_security.LOCKOUT_SECONDS + 1
                self.assertTrue(security.authenticate("100.64.0.2", "right", "right")[0])
            finally:
                security.close()

    def test_remote_audit_never_writes_credentials_or_request_content(self):
        import remote_security
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            path = Path(folder) / "audit.log"
            security = remote_security.RemoteSecurity(path)
            try:
                security.audit("remote_action", "100.64.0.2", operation="ppt", action="next")
            finally:
                security.close()
            content = path.read_text(encoding="utf-8")
            self.assertIn('"event":"remote_action"', content)
            self.assertNotIn("access_key", content)
            self.assertNotIn("password", content)
            self.assertNotIn("lyrics", content)
