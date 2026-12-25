"""Regression checks for Stability Batch 04 camera/live recovery."""
import ast
from pathlib import Path
import unittest

import camera_live

ROOT = Path(__file__).resolve().parents[1]


def methods(path, class_name):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    return {node.name: node for node in cls.body if isinstance(node, ast.FunctionDef)}


class Batch04CameraRecoveryTests(unittest.TestCase):
    def test_preview_retry_delay_is_bounded_and_increases(self):
        delay = camera_live.preview_retry_delay
        self.assertEqual([delay(i) for i in range(5)], [1.5, 3.0, 6.0, 12.0, 15.0])
        self.assertEqual(delay(100), 15.0)
        self.assertEqual(delay(-1), 1.5)

    def test_legacy_camera_preview_retries_after_capture_process_exit(self):
        source = (ROOT / "camera_live.py").read_text(encoding="utf-8")
        self.assertIn('if self.mode == "preview" and not self.closing:', source)
        self.assertIn('self._schedule_preview_retry()', source)
        self.assertIn('self.start("preview")', source)

    def test_legacy_camera_retry_is_cancelled_on_close(self):
        camera = methods("camera_live.py", "CameraWindow")
        close = ast.unparse(camera["close"])
        self.assertIn("self.closing = True", close)
        self.assertIn("after_cancel", close)

    def test_qt_camera_tracks_device_id_and_hotplug_signal(self):
        source = (ROOT / "camera_qt.py").read_text(encoding="utf-8")
        self.assertIn("videoInputsChanged.connect(self.refresh_camera_devices)", source)
        self.assertIn("self.selected_camera_id = device.id()", source)
        self.assertIn("self.camera_box.addItem(device.description(), device.id())", source)
        self.assertIn("self.camera_box.findData(old_id)", source)

    def test_qt_camera_error_retries_selected_camera(self):
        camera = methods("camera_qt.py", "Window")
        self.assertIn("_camera_error", camera)
        self.assertIn("_schedule_camera_retry", camera)
        self.assertIn("refresh_camera_devices", camera)
        self.assertIn("self.set_camera(index)", ast.unparse(camera["refresh_camera_devices"]))

    def test_qt_camera_retry_timer_stops_when_window_closes(self):
        camera = methods("camera_qt.py", "Window")
        self.assertIn("self.camera_retry_timer.stop()", ast.unparse(camera["closeEvent"]))

    def test_qt_encoder_start_failure_closes_local_audio_server(self):
        studio = methods("camera_qt.py", "Studio")
        start = ast.unparse(studio["start"])
        self.assertIn("server.close()", start)
        self.assertIn("if server is not None", start)

    def test_qt_encoder_kill_waits_for_process_exit(self):
        studio = methods("camera_qt.py", "Studio")
        stop = ast.unparse(studio["stop"])
        self.assertIn("proc.kill()", stop)
        self.assertIn("proc.wait(timeout=3)", stop)


if __name__ == "__main__":
    unittest.main()
