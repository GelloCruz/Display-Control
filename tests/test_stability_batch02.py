"""Source-level regression checks for Stability Batch 02."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def source(name):
    return (ROOT / name).read_text(encoding="utf-8")


class Batch02RegressionTests(unittest.TestCase):
    def test_displays_refresh_menu_uses_existing_refresh_method(self):
        menu = source("dashboard_menu.py")
        app_tree = ast.parse(source("display_control.py"))
        app_class = next(n for n in app_tree.body if isinstance(n, ast.ClassDef) and n.name == "App")
        methods = {n.name for n in app_class.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.assertIn("refresh", methods)
        self.assertIn('label="Refresh", command=app.refresh', menu)
        self.assertNotIn('label="Refresh", command=app.update_monitors', menu)

    def test_preview_worker_stop_waits_for_worker(self):
        tree = ast.parse(source("display_control.py"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PreviewWorker")
        stop = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "stop")
        calls = [n.func.attr for n in ast.walk(stop) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        self.assertIn("set", calls)
        self.assertIn("join", calls)

    def test_audio_reader_has_explicit_stop_and_join(self):
        tree = ast.parse(source("audio_monitor.py"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Reader")
        names = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
        self.assertIn("stop", names)
        stop = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "stop")
        calls = [n.func.attr for n in ast.walk(stop) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        self.assertIn("join", calls)

    def test_input_monitor_stops_reader_on_hide_or_selection_change(self):
        text = source("audio_monitor.py")
        self.assertIn("self.reader.stop()", text)
        self.assertIn("self.lister.stop()", text)


if __name__ == "__main__":
    unittest.main()
