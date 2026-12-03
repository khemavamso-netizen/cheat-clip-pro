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


class TestNarrative(unittest.TestCase):
    def test_parse_and_events(self):
        from backend.video.engagement_text import fallback_narrative, narrative_events, parse_narrative
        self.assertEqual(parse_narrative('{"sentence": "Cowok ini jelasin rahasia bank gaib"}'), "Cowok ini jelasin rahasia bank gaib.")
        self.assertEqual(fallback_narrative("MISTERI BANK GAIB"), "Misteri bank gaib.")
        ev = narrative_events("Pria ini bongkar rumor bank gaib yang katanya simpan emas.", 20, "Arial", "@akun.saya")
        self.assertTrue(any(l.startswith("Style: NarrText") for l in ev))
        self.assertTrue(any("0:00:20.00,NarrBox" in l for l in ev))
        self.assertTrue(any(l.endswith("AKUN.SAYA") for l in ev))
        text_lines = [l for l in ev if ",NarrText,," in l]
        self.assertLessEqual(len(text_lines), 5)


if __name__ == "__main__":
    unittest.main()


class TestHookEdit(unittest.TestCase):
    def test_trim_mute_rename_focus(self):
        import subprocess
        from backend.services import hook_library as hl
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg missing")
        old = hl.LIB
        hl.LIB = __import__("pathlib").Path(tempfile.mkdtemp())
        try:
            (hl.LIB / "P").mkdir()
            src = str(hl.LIB / "P" / "a.mp4")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=6",
                            "-f", "lavfi", "-i", "sine=d=6", "-shortest", "-c:v", "libx264", "-c:a", "aac", src], check=True)
            out = hl.edit_hook("P", "a.mp4", start=1.0, end=3.5, mute=True, rename="reaksi", focus=0.2)
            self.assertEqual(out["name"], "reaksi.mp4")
            self.assertAlmostEqual(out["duration"], 2.5, delta=0.2)
            self.assertTrue(out["muted"])
            self.assertEqual(hl.read_meta(hl.LIB / "P" / "reaksi.mp4")["focus"], 0.2)
            self.assertFalse(hl._probe(str(hl.LIB / "P" / "reaksi.mp4"))["audio"])
            self.assertEqual(hl.list_projects()[0]["items"][0]["focus"], 0.2)
            self.assertEqual(hl.remove_hook("P", "reaksi.mp4"), "reaksi.mp4")
            self.assertFalse((hl.LIB / "P" / "reaksi.mp4.json").exists())
        finally:
            shutil.rmtree(hl.LIB, ignore_errors=True)
            hl.LIB = old


class TestCampaignRules(unittest.TestCase):
    def test_avoid_in_prompts(self):
        from backend.video.engagement_text import headline_prompt, narrative_prompt, question_prompt
        for p in (headline_prompt("t", "x", "id", avoid=["pasti cuan"]), narrative_prompt("t", "x", "id", avoid=["pasti cuan"]),
                  question_prompt("t", "x", "id", avoid=["pasti cuan"])):
            self.assertIn("pasti cuan", p)
            self.assertIn("Reply with JSON only", p)
        self.assertNotIn("Never use", question_prompt("t", "x", "id"))

    def test_campaign_block_banned(self):
        from backend.services.campaign import build_campaign_prompt_block
        block = build_campaign_prompt_block({"banned_phrases": ["dijamin untung", "#falcon"]}, "Indonesian")
        self.assertIn("dijamin untung", block)
        self.assertIn("#falcon", block)

    def test_outro_append(self):
        import subprocess
        from backend.services.hook_library import _dur, append_outro
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg missing")
        d = tempfile.mkdtemp()
        try:
            clip, outro = os.path.join(d, "c.mp4"), os.path.join(d, "o.mp4")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=180x320:rate=30:duration=4",
                            "-f", "lavfi", "-i", "sine=d=4", "-shortest", "-c:v", "libx264", "-c:a", "aac", clip], check=True)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=2",
                            "-c:v", "libx264", outro], check=True)        # landscape, no audio
            self.assertTrue(append_outro(clip, outro))
            self.assertAlmostEqual(_dur(__import__("pathlib").Path(clip)), 6.0, delta=0.25)
        finally:
            shutil.rmtree(d, ignore_errors=True)
