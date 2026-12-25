import tempfile
import unittest
from pathlib import Path

import diagnostics


class DiagnosticsTests(unittest.TestCase):
    def test_redacts_common_credentials(self):
        value = diagnostics.redact("access_key=abc123 api-key:xyz token=secret authorization: Bearer abc")
        self.assertNotIn("abc123", value)
        self.assertNotIn("xyz", value)
        self.assertNotIn("secret", value)
        self.assertNotIn("Bearer abc", value)

    def test_report_contains_runtime_info_and_omits_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            try:
                data_dir = Path(folder)
                (data_dir / "settings.json").write_text(
                    '{"password":"do-not-include"}', encoding="utf-8"
                )
                diagnostics.install(data_dir, "test-version")
                output = diagnostics.create_diagnostics_report(data_dir / "support.txt")
                report = output.read_text(encoding="utf-8")
                self.assertIn("TanghalDeck diagnostics report", report)
                self.assertIn("test-version", report)
                self.assertIn("Active threads:", report)
                self.assertNotIn("do-not-include", report)
            finally:
                diagnostics.shutdown()

    def test_exception_logging_redacts_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            try:
                log_path = diagnostics.install(folder, "test-version")
                try:
                    raise RuntimeError("access_key=private-value token=private-token")
                except RuntimeError as exc:
                    diagnostics.log_exception("test failure", exc)
                diagnostics.logger().handlers[0].flush()
                logged = log_path.read_text(encoding="utf-8")
                self.assertNotIn("private-value", logged)
                self.assertNotIn("private-token", logged)
                self.assertIn("[REDACTED]", logged)
            finally:
                diagnostics.shutdown()

    def test_install_is_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            try:
                path1 = diagnostics.install(folder, "test")
                handler_count = len(diagnostics.logger().handlers)
                path2 = diagnostics.install(folder, "test")
                self.assertEqual(path1, path2)
                self.assertEqual(handler_count, len(diagnostics.logger().handlers))
            finally:
                diagnostics.shutdown()

    def test_shutdown_closes_handler_and_allows_reinstall(self):
        with tempfile.TemporaryDirectory() as folder:
            path = diagnostics.install(folder, "test")
            handler = diagnostics.logger().handlers[0]
            diagnostics.shutdown()
            self.assertTrue(handler.stream is None)
            self.assertEqual([], diagnostics.logger().handlers)
            new_path = diagnostics.install(folder, "test-again")
            self.assertEqual(path, new_path)
            diagnostics.shutdown()


if __name__ == "__main__":
    unittest.main()
