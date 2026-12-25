"""Regression tests for the unified browser/mobile remote workspace."""
import unittest
from pathlib import Path
import remote_access


class RemoteWorkspaceUITests(unittest.TestCase):
    def test_remote_has_four_requested_control_sections(self):
        for section in ("lyricsPanel", "biblePanel", "timerPanel", "pptPanel"):
            self.assertIn(f'id="{section}"', remote_access.PAGE)

    def test_remote_does_not_expose_camera_or_live_controls(self):
        page = remote_access.PAGE.lower()
        self.assertNotIn('id="cameraPanel"', page)
        self.assertNotIn('id="livePanel"', page)
        self.assertNotIn('data-tab="camera"', page)
        self.assertNotIn('data-tab="live"', page)

    def test_remote_has_touch_friendly_responsive_navigation(self):
        self.assertIn("touch-action:manipulation", remote_access.PAGE)
        self.assertIn("@media(min-width:900px)", remote_access.PAGE)
        self.assertIn('name="viewport"', remote_access.PAGE)

    def test_remote_bible_and_powerpoint_actions_are_wired(self):
        self.assertIn('op:"bible_search"', remote_access.PAGE)
        self.assertIn('action:"present"', remote_access.PAGE)
        self.assertIn('action:"goto"', remote_access.PAGE)
        self.assertIn('id="pptNext"', remote_access.PAGE)

    def test_remote_shows_live_bible_and_ppt_layouts(self):
        for part in ('id="bibleLiveRef"', 'id="pptCustomize"', "presenter", "current_next",
                     "all_slides", "vertical", "top_grid"):
            self.assertIn(part, remote_access.PAGE)

    def test_camera_and_live_are_not_remote_action_operations(self):
        self.assertIn('("screen", "timer", "media", "ppt", "bible")', Path(remote_access.__file__).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
