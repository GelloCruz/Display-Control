import ast
import unittest
from pathlib import Path

import camera_live

ROOT = Path(__file__).resolve().parents[1]


class Batch03RecoveryTests(unittest.TestCase):
    def test_audio_reconnect_backoff_is_bounded(self):
        delay = camera_live.Channel.retry_delay
        self.assertEqual(delay(0), 1.0)
        self.assertEqual(delay(1), 2.0)
        self.assertEqual(delay(2), 4.0)
        self.assertEqual(delay(3), 8.0)
        self.assertEqual(delay(4), 10.0)
        self.assertEqual(delay(20), 10.0)

    def test_process_audio_returns_float32_samples(self):
        import numpy as np
        channel = camera_live.Channel.__new__(camera_live.Channel)
        channel.eq_bass_db = channel.eq_mid_db = channel.eq_treble_db = 0.0
        channel.highpass = 0.0
        channel.gate_threshold_db = -60.0
        channel.comp_threshold_db = 0.0
        channel.comp_ratio = 1.0
        channel._gate_gain = 1.0
        channel._comp_gain = 1.0
        samples = np.zeros((128, 2), dtype=np.float64)
        result = channel.process_audio(np, samples)
        self.assertEqual(result.shape, samples.shape)
        self.assertEqual(result.dtype, np.float32)

    def test_retry_delay_is_callable_on_channel_instance(self):
        channel = camera_live.Channel.__new__(camera_live.Channel)
        self.assertEqual(channel.retry_delay(0), 1.0)
        self.assertEqual(channel.retry_delay(4), 10.0)

    def test_channel_close_cancels_reconnect_wait(self):
        channel = camera_live.Channel("", False, [])
        channel.close()
        self.assertFalse(channel.alive)
        self.assertTrue(channel._stop_event.is_set())

    def test_capture_worker_retries_without_switching_selected_device(self):
        source = (ROOT / "camera_live.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        channel = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Channel")
        run = next(n for n in channel.body if isinstance(n, ast.FunctionDef) and n.name == "run")
        body = ast.unparse(run)
        self.assertIn("while self.alive", body)
        self.assertIn("self._capture_once()", body)
        self.assertIn("self._stop_event.wait(delay)", body)
        self.assertIn("self.source", ast.unparse(next(
            n for n in channel.body if isinstance(n, ast.FunctionDef) and n.name == "_capture_once")))

    def test_capture_worker_retries_after_transient_failure(self):
        channel = camera_live.Channel.__new__(camera_live.Channel)
        channel.alive = True
        channel._stop_event = __import__("threading").Event()
        channel.name = "Test microphone"
        channel.loopback = False
        channel.errors = []
        channel.ready = True
        channel.levels = [0.0, 0.0]
        channel.chunks = __import__("collections").deque(maxlen=32)
        channel.proc = None
        channel.reconnect_attempts = 0
        channel._recovering = False
        channel.retry_delay = lambda _attempt: 0
        calls = []

        def capture_once():
            calls.append(True)
            if len(calls) == 1:
                raise OSError("simulated device disconnect")
            channel.alive = False

        channel._capture_once = capture_once
        channel.run()
        self.assertEqual(len(calls), 2)
        self.assertIn("disconnected", channel.errors[0])
        self.assertFalse(channel.ready)

    def test_capture_recovery_is_visible_in_camera_status(self):
        source = (ROOT / "camera_live.py").read_text(encoding="utf-8")
        self.assertIn('"disconnected" in lower', source)
        self.assertIn('"reconnected" in lower', source)
        self.assertIn('f"{source} reconnected ({self.name})."', source)


if __name__ == "__main__":
    unittest.main()
