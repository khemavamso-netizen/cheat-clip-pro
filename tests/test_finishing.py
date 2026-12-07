"""Finishing touches, word fixes and cross-video compilation grouping (pure helpers)."""
import unittest

from backend.video.compilation import heuristic_groups, validate_groups
from backend.video.finishing import apply_word_fixes, progress_bar_chain, teaser_text

W = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate("katanya Bang Goib itu nyimpan emas.".split())]


class TestWordFixes(unittest.TestCase):
    def test_phrase_fix_merges_words_and_keeps_timing(self):
        out = apply_word_fixes(W, {"bang goib": "bank gaib"})
        self.assertEqual([w["word"] for w in out], ["katanya", "bank gaib", "itu", "nyimpan", "emas."])
        self.assertEqual((out[1]["start"], out[1]["end"]), (0.5, 1.4))

    def test_single_word_fix_keeps_punctuation(self):
        out = apply_word_fixes(W, {"emas": "EMAS"})
        self.assertEqual(out[-1]["word"], "EMAS.")
        self.assertIs(apply_word_fixes(W, {}), W)


class TestFinishing(unittest.TestCase):
    def test_progress_bar_and_teaser(self):
        chain = progress_bar_chain("[v]", "[out]", 20.0)
        self.assertIn("t/20.000", chain)
        self.assertTrue(chain.endswith("[out]"))
        self.assertEqual(teaser_text("id", 3), "PART 3")
        self.assertIn("part 2", teaser_text("en").lower())


VIDEOS = [
    {"title": "Podcast A", "clips": [{"title": "Rahasia bank gaib dan emas revolusi", "summary": "emas revolusi disimpan"},
                                     {"title": "Resep nasi goreng", "summary": "masak cepat"}]},
    {"title": "Podcast B", "clips": [{"title": "Misteri emas revolusi Soekarno", "summary": "bank gaib emas revolusi"}]},
]


class TestCompilation(unittest.TestCase):
    def test_heuristic_groups_cross_video_only(self):
        groups = validate_groups(heuristic_groups(VIDEOS), VIDEOS)
        self.assertEqual(len(groups), 1)
        self.assertEqual({i["video"] for i in groups[0]["items"]}, {0, 1})

    def test_validate_drops_bad_groups(self):
        bad = [{"title": "x", "items": ["V1C1", "V1C2"]},          # same video only
               {"title": "y", "items": ["V1C1", "V9C9"]},          # unknown id
               {"title": "z", "items": ["v1c1", "V2C1"]}]          # ok (case-insensitive)
        out = validate_groups(bad, VIDEOS)
        self.assertEqual([g["title"] for g in out], ["z"])


if __name__ == "__main__":
    unittest.main()
