import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("eval_clips", ROOT / "scripts" / "eval_clips.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)

TRANSCRIPT = [
    {"start": 0, "end": 4, "text": "Halo semuanya selamat datang di channel kami."},
    {"start": 30, "end": 34, "text": "Ternyata naik gunung itu berat."},
    {"start": 34, "end": 40, "text": "Kami jalan sembilan jam sampai puncak."},
    {"start": 40, "end": 44, "text": "Tapi karena"},
    {"start": 60, "end": 64, "text": "tapi kita tetap lanjut."},
    {"start": 64, "end": 70, "text": "Dan akhirnya sampai."},
]


class TestEvalClips(unittest.TestCase):
    def test_clean_clip_scores_100(self):
        rep = ev.evaluate_result({"clips": [{"start_time": 30, "end_time": 40}], "transcript": TRANSCRIPT}, 5, 60)
        self.assertEqual(rep["clips"][0]["boundary_score"], 100)

    def test_problems_detected(self):
        clips = [
            {"start_time": 0, "end_time": 44},   # intro opening, unfinished end
            {"start_time": 60, "end_time": 70},  # weak start
            {"start_time": 38, "end_time": 65, "quality_flags": ["story_incomplete"]},  # overlaps both
        ]
        rep = ev.evaluate_result({"clips": clips, "transcript": TRANSCRIPT}, 20, 40)
        p = [r["problems"] for r in rep["clips"]]
        self.assertIn("intro_opening", p[0])
        self.assertIn("unfinished_end", p[0])
        self.assertIn("too_long", p[0])
        self.assertIn("weak_start", p[1])
        self.assertIn("too_short", p[1])
        self.assertIn("overlap", p[2])
        self.assertIn("story_incomplete", p[2])
        self.assertLess(rep["boundary_score"], 70)

    def test_cli_reads_wrapped_result(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.json"
            f.write_text(json.dumps({"result": {"clips": [{"start_time": 30, "end_time": 40}], "transcript": TRANSCRIPT}}))
            self.assertEqual(ev.main([str(f), "--json"]), 0)


if __name__ == "__main__":
    unittest.main()
