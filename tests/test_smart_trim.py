"""Smart trim of clip edges (pure helper)."""
import unittest

from backend.video.edit_pipeline import intersect_segments, smart_trim_window

SPEECH = [{"word": f"w{i}", "start": 1.5 + i * 0.5, "end": 1.5 + i * 0.5 + 0.4} for i in range(50)]  # 1.5 .. 26.4


class TestSmartTrim(unittest.TestCase):
    def test_leading_silence_is_trimmed(self):
        start, end = smart_trim_window(SPEECH, 30.0)
        self.assertAlmostEqual(start, 1.38, places=2)
        self.assertAlmostEqual(end, 26.68, places=2)

    def test_clean_clip_is_left_alone(self):
        words = [{"word": "a", "start": 0.0, "end": 0.4}, {"word": "b", "start": 5.0, "end": 9.8}]
        self.assertIsNone(smart_trim_window(words, 10.0))

    def test_word_cut_off_at_the_end_is_dropped(self):
        words = [{"word": "a", "start": 0.0, "end": 8.0}, {"word": "pot", "start": 9.6, "end": 10.0}]
        self.assertEqual(smart_trim_window(words, 10.0), (0.0, 8.28))

    def test_shot_flash_at_edges(self):
        # cut before the first word -> start on the cut; cut that would slice a word -> ignored
        self.assertEqual(smart_trim_window(SPEECH, 30.0, [1.45])[0], 1.45)
        self.assertAlmostEqual(smart_trim_window(SPEECH, 30.0, [1.9])[0], 1.38, places=2)

    def test_never_shrinks_drastically(self):
        words = [{"word": "a", "start": 8.0, "end": 8.5}]
        self.assertIsNone(smart_trim_window(words, 10.0))

    def test_intersect(self):
        self.assertEqual(intersect_segments([(0, 4), (5, 10)], (1, 9)), [(1, 4), (5, 9)])


if __name__ == "__main__":
    unittest.main()
