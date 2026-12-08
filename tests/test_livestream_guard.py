import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.services.youtube_service import active_livestream_message


class TestLivestreamGuard(unittest.TestCase):
    def test_live_now_is_blocked(self):
        self.assertIn("still in progress", active_livestream_message(True, "is_live"))
        self.assertIsNotNone(active_livestream_message(False, "is_live"))

    def test_upcoming_is_blocked(self):
        self.assertIn("not started", active_livestream_message(False, "is_upcoming"))

    def test_finished_streams_and_videos_pass(self):
        for status in ("not_live", "was_live", "post_live", None, ""):
            self.assertIsNone(active_livestream_message(False, status), status)


if __name__ == "__main__":
    unittest.main()
