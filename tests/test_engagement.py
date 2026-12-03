import os
import shutil
import tempfile
import unittest

import numpy as np

from backend.video.engagement_text import (append_to_ass, fallback_headline, headline_events, parse_headline,
                                           parse_question, question_events)
from backend.video.face_blur import background_faces, blur_filter
from backend.video.music_check import audio_features, audio_says_music, marker_share
from backend.services import hook_library

ASS = """[Script Info]
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


class TestEngagementText(unittest.TestCase):
    def test_headline_and_question_into_ass(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "a.ass")
            with open(p, "w") as f:
                f.write(ASS)
            h = {"kicker": "Jangan terjebak", "highlight": "ekspektasi cepat kaya", "context": "Pembicara menyoroti risiko kelas trading berbayar"}
            self.assertTrue(append_to_ass(p, headline_events(h, 5, "Montserrat", fade_in=0) + question_events("Setuju nggak?", 20, "Montserrat", end_gap=2.6)))
            txt = open(p).read()
            self.assertIn("Style: HeadKicker", txt.split("[Events]")[0])
            self.assertIn("JANGAN TERJEBAK", txt)
            self.assertIn("EKSPEKTASI CEPAT KAYA!", txt)
            self.assertIn("\\fad(0,220)", txt)
            self.assertIn("0:00:14.20,0:00:17.40,EndQ", txt)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_parsers(self):
        self.assertEqual(parse_headline('ok {"kicker":"A","highlight":"B","context":"C"}')["kicker"], "A")
        self.assertIsNone(parse_headline("no json"))
        self.assertEqual(parse_question('{"question": "Kamu pilih mana"}'), "Kamu pilih mana?")
        self.assertEqual(fallback_headline("Satu dua tiga empat lima")["kicker"], "Satu dua")


class TestFaceBlur(unittest.TestCase):
    def test_only_small_faces_tracked(self):
        main = {"cx": 0.5, "cy": 0.4, "w": 0.2, "h": 0.3, "conf": 0.9}
        small = {"cx": 0.85, "cy": 0.7, "w": 0.04, "h": 0.06, "conf": 0.9}
        tracks = background_faces([(0.0, [main, small]), (0.5, [main, small]), (1.0, [main])])
        self.assertEqual(len(tracks), 1)
        self.assertGreater(tracks[0]["box"][0], 0.7)
        graph, out = blur_filter(tracks, 1920, 1080)
        self.assertIn("boxblur", graph)
        self.assertEqual(out, "o0")
        self.assertEqual(background_faces([(0.0, [main])]), [])


class TestMusicCheck(unittest.TestCase):
    def test_tone_bed_vs_silence_gaps(self):
        rate = 8000
        t = np.arange(rate * 10) / rate
        speech = np.random.default_rng(1).normal(0, 0.2, t.size) * (np.sin(2 * np.pi * 0.5 * t) > 0)   # bursts + silent gaps
        bed = 0.05 * np.sin(2 * np.pi * 220 * t)
        self.assertLess(audio_says_music(audio_features(speech.astype(np.float32))), 0.3)
        self.assertGreater(audio_says_music(audio_features((speech + bed).astype(np.float32))), 0.5)

    def test_markers(self):
        tr = [{"start": 0, "end": 2, "text": "[musik]"}, {"start": 2, "end": 4, "text": "halo"}]
        self.assertEqual(marker_share(tr, 0, 4), 0.5)


class TestHookLibrary(unittest.TestCase):
    def test_safe_and_pick(self):
        self.assertEqual(hook_library.safe("../Podcast Daging!!"), "Podcast Daging")
        self.assertIsNone(hook_library.resolve("x", "../../etc/passwd"))
        self.assertIsNone(hook_library.pick("Nope Project", "random"))


if __name__ == "__main__":
    unittest.main()
