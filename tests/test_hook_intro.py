"""Hook intro card + cold open (pure helpers and .ass editing)."""
import os
import tempfile
import unittest

from backend.video.hook_intro import append_hook_to_ass, plan_cold_open, wrap_hook_text

WORDS = [{"word": f"w{i}", "start": i * 0.5, "end": i * 0.5 + 0.4} for i in range(40)]  # 20 s of speech


class TestHookIntro(unittest.TestCase):
    def test_wrap(self):
        self.assertEqual(wrap_hook_text(""), [])
        lines = wrap_hook_text("Ribuan ton emas di bank gaib yang katanya disimpan sejak lama sekali")
        self.assertLessEqual(len(lines), 3)
        self.assertTrue(all(len(l) <= 16 for l in lines[:-1]))
        self.assertNotIn("{", "".join(wrap_hook_text("hack {\\b1} me")))

    def test_cold_open_prepends_hook_and_keeps_whole_clip(self):
        segs, words, dur = plan_cold_open(WORDS, 20.0, 10.0, 2.5)
        self.assertAlmostEqual(segs[0][0], 9.85, places=2)
        self.assertEqual(segs[1], (0.0, 20.0))
        self.assertAlmostEqual(dur, (segs[0][1] - segs[0][0]) + 20.0, places=2)
        self.assertEqual(words[0]["word"], "w20")              # first word heard is the hook line
        self.assertLess(words[0]["start"], 0.3)
        hook_len = segs[0][1] - segs[0][0]
        w0 = [w for w in words if w["word"] == "w0"][-1]       # clip start follows right after the cold open
        self.assertAlmostEqual(w0["start"], hook_len, places=2)

    def test_cold_open_skipped_when_pointless(self):
        self.assertIsNone(plan_cold_open(WORDS, 20.0, 0.5, 2.5))    # hook already at the start
        self.assertIsNone(plan_cold_open(WORDS, 20.0, None, 2.5))
        self.assertIsNone(plan_cold_open(WORDS, 4.0, 2.0, 2.5))     # clip too short

    def test_cold_open_on_jump_cut_timeline(self):
        base = [(0.0, 8.0), (12.0, 20.0)]
        segs, words, dur = plan_cold_open(WORDS, 20.0, 14.0, 2.0, base)
        self.assertEqual(segs[1:], base)
        self.assertAlmostEqual(dur, (segs[0][1] - segs[0][0]) + 16.0, places=2)

    def test_append_hook_to_ass(self):
        from backend.video_engine import generate_ass_file
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.ass")
            generate_ass_file([], "none", "Outfit", p, duration_seconds=20)
            self.assertTrue(append_hook_to_ass(p, "Angkanya nggak masuk akal", 2.5))
            txt = open(p, encoding="utf-8").read()
            self.assertIn("Style: HookStyle", txt)
            self.assertIn("Dialogue: 9,0:00:00.00,0:00:02.50,HookStyle", txt)
            self.assertFalse(append_hook_to_ass(p, "   ", 2.5))


if __name__ == "__main__":
    unittest.main()
