"""Caption text helpers: profanity, lyric alignment, translation lines."""
import os
import tempfile
import unittest

from backend.video.text_fixes import align_lyrics, censor_words, is_profane
from backend.video.translate_subs import append_translation_to_ass, parse_translation, sentence_lines


def W(text, step=0.5):
    return [{"word": t, "start": i * step, "end": i * step + step - 0.1} for i, t in enumerate(text.split())]


class TestCensor(unittest.TestCase):
    def test_masks_and_windows(self):
        out, win = censor_words(W("dasar anjing kamu, fucking hell"))
        self.assertEqual([w["word"] for w in out], ["dasar", "a*****", "kamu,", "f******", "hell"])
        self.assertEqual(len(win), 2)
        self.assertFalse(is_profane("anjungan"))     # stems only where intended

class TestLyrics(unittest.TestCase):
    def test_misheard_words_take_the_lyrics(self):
        heard = W("leave me drowning in my phone stay at night")
        lyrics = "Some intro line nobody sings here\nLeave me drowning in my own\nStay up all night\nOutro line"
        out = align_lyrics(heard, lyrics)
        text = " ".join(w["word"] for w in out)
        self.assertIn("Leave me drowning in my own", text)
        self.assertIn("Stay up all night", text)
        self.assertNotIn("intro", text)
        self.assertNotIn("Outro", text)
        self.assertEqual(out[0]["start"], 0.0)                     # timing kept from Whisper

    def test_unrelated_lyrics_are_ignored(self):
        heard = W("halo semuanya apa kabar")
        self.assertEqual([w["word"] for w in align_lyrics(heard, "completely different song text")],
                         ["halo", "semuanya", "apa", "kabar"])


class TestTranslation(unittest.TestCase):
    def test_lines_and_parse(self):
        lines = sentence_lines(W("ini kalimat pertama. lalu yang kedua"))
        self.assertEqual([l["text"] for l in lines], ["ini kalimat pertama.", "lalu yang kedua"])
        self.assertEqual(parse_translation('{"lines": ["first", "second"]}', 2), ["first", "second"])
        self.assertIsNone(parse_translation('{"lines": ["only one"]}', 2))

    def test_append_to_ass(self):
        from backend.video_engine import generate_ass_file
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.ass")
            words = W("ini kalimat pertama. lalu yang kedua")
            generate_ass_file(words, "viral_pop", "Montserrat", p, duration_seconds=4)
            lines = sentence_lines(words)
            self.assertEqual(append_translation_to_ass(p, lines, ["first sentence", "then the second"]), 2)
            txt = open(p, encoding="utf-8").read()
            self.assertIn("Style: TransStyle", txt)
            self.assertIn("first sentence", txt)


if __name__ == "__main__":
    unittest.main()


class TestLyricsInsertOrder(unittest.TestCase):
    def test_inserted_words_stay_before_next_word(self):
        words = [{"word": w, "start": s, "end": e} for w, s, e in
                 [("dibuka", 7.84, 8.3), ("itu", 10.34, 10.42), ("bisa", 10.44, 10.8), ("membuat", 10.88, 11.4)]]
        out = align_lyrics(words, "dibuka ya kan itu tuh apa namanya bisa membuat")
        by_time = [w["word"] for w in sorted(out, key=lambda w: w["start"])]
        self.assertEqual(by_time, ["dibuka", "ya", "kan", "itu", "tuh", "apa", "namanya", "bisa", "membuat"])
        self.assertTrue(all(out[i]["start"] <= out[i + 1]["start"] for i in range(len(out) - 1)))



class TestSubtractRanges(unittest.TestCase):
    def test_cuts(self):
        from backend.video.text_fixes import subtract_ranges
        self.assertEqual(subtract_ranges([(0, 10)], [(2, 3), (5, 5.05), (9.9, 12)]), [(0, 2), (3, 5), (5.05, 9.9)])
        self.assertEqual(subtract_ranges([(0, 4), (6, 10)], [(3, 7)]), [(0, 3), (7, 10)])


class TestSnapCuts(unittest.TestCase):
    def test_snaps_to_word_edges(self):
        from backend.video.text_fixes import snap_cuts_to_words
        words = [{"word": w, "start": s, "end": e} for w, s, e in [("a", 0.0, 0.4), ("b", 0.5, 0.9), ("c", 1.0, 1.4), ("d", 1.5, 2.0)]]
        out = snap_cuts_to_words([(0.55, 1.2)], words)
        self.assertAlmostEqual(out[0][0], 0.47, places=2)
        self.assertAlmostEqual(out[0][1], 1.43, places=2)
