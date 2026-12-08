import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.services.local_scorer import build_candidates, hook_strength, score_clips_locally


def _line(start, end, text, eng=0.0):
    return {"start": start, "end": end, "text": text, "engagement": eng}


def _transcript():
    lines = [_line(0, 5, "Halo semuanya, selamat datang di channel kami.", 0.1)]
    t = 5.0
    for i in range(40):
        eng = 0.9 if 60 <= t < 100 else 0.2
        text = "Ini cerita biasa tentang perjalanan kami."
        if t == 60:
            text = "Kenapa ternyata 3726 mdpl itu berat banget?"
        if t == 80:
            text = "Wkwkwk kita semua ketawa di puncak!"
        lines.append(_line(t, t + 5, text, eng))
        t += 5
    return lines


class TestLocalScorer(unittest.TestCase):
    def test_hook_strength(self):
        self.assertGreater(hook_strength("Kenapa ternyata 3 kali lebih berat?"), 0.8)
        self.assertLess(hook_strength("ini cerita biasa."), 0.1)

    def test_candidates_fit_duration(self):
        for c in build_candidates(_transcript(), 20, 40):
            dur = c["lines"][-1]["end"] - c["lines"][0]["start"]
            self.assertTrue(20 <= dur <= 40, dur)

    def test_picks_hook_and_heatmap_peak_first(self):
        clips = score_clips_locally(_transcript(), target_count=3, min_duration=20, max_duration=40)
        self.assertTrue(clips)
        best = clips[0]
        self.assertEqual(best["start_time"], 60.0)
        self.assertIn("Kenapa", best["title"])
        self.assertTrue(20 <= best["end_time"] - best["start_time"] <= 40)

    def test_no_overlap_and_intro_avoided(self):
        clips = score_clips_locally(_transcript(), target_count=5, min_duration=20, max_duration=40)
        spans = sorted((c["start_time"], c["end_time"]) for c in clips)
        for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
            self.assertLessEqual(e1, s2)
        self.assertNotEqual(clips[0]["start_time"], 0)

    def test_works_without_heatmap_and_with_focus(self):
        lines = [dict(l, engagement=0.0) for l in _transcript()]
        clips = score_clips_locally(lines, 2, 20, 40, focus="puncak ketawa")
        self.assertTrue(clips)
        self.assertTrue(all(1 <= c["virality_score"] <= 100 for c in clips))

    def test_empty_inputs(self):
        self.assertEqual(score_clips_locally([], 3, 20, 40), [])
        self.assertEqual(score_clips_locally(_transcript(), 0, 20, 40), [])


if __name__ == "__main__":
    unittest.main()
