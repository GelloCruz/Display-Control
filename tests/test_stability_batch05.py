"""Regression checks for Stability Batch 05 remote-access security."""
from pathlib import Path
import unittest


class Batch05RemoteSecurityTests(unittest.TestCase):
    def test_remote_security_allows_only_loopback_and_tailscale_ranges(self):
        import remote_security
        self.assertTrue(remote_security.client_is_allowed("127.0.0.1"))
        self.assertTrue(remote_security.client_is_allowed("100.90.1.2"))
        self.assertFalse(remote_security.client_is_allowed("192.168.1.20"))
        self.assertFalse(remote_security.client_is_allowed("not-an-ip"))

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
