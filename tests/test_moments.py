"""AI moments: phrase matching, planning and sound cues (pure helpers)."""
import unittest

from backend.video.edit_pipeline import build_zoom_filter
from backend.video.moments import _extract_json, heuristic_moments, match_phrase, plan_moments, sfx_events

TEXT = ("jadi kalau kita lihat bank gaib itu katanya menyimpan 57.000 ton emas dan semua orang percaya "
        "padahal itu cuma cerita lama yang terus diulang ulang sampai sekarang dan ternyata hasilnya nol besar").split()
WORDS = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate(TEXT)]


class TestMoments(unittest.TestCase):
    def test_match_is_tolerant(self):
        self.assertEqual(match_phrase(WORDS, "Bank Gaib,"), (4, 5))
        self.assertEqual(match_phrase(WORDS, "57.000 ton"), (9, 10))
        self.assertIsNone(match_phrase(WORDS, "pizza keju"))

    def test_plan_priorities_and_spacing(self):
        data = {
            "punchline": {"phrase": "ternyata hasilnya nol besar"},
            "broll": [{"phrase": "emas", "prompt": "gold bars"}],
            "keywords": [{"phrase": "emas", "label": "Emas", "emoji": "💰"},
                         {"phrase": "bank gaib", "label": "Bank Gaib", "emoji": "🏦"},
                         {"phrase": "cerita lama", "label": "Cerita Lama", "emoji": "📜"}],
        }
        plan = plan_moments(WORDS, data, len(WORDS) * 0.5)
        self.assertEqual(len(plan["punch"]), 1)
        self.assertEqual(plan["broll"][0]["prompt"], "gold bars")          # image wins over the same keyword
        self.assertNotIn("Emas", [k["text"] for k in plan["keywords"]])
        spans = [(k["start"], k["end"]) for k in plan["keywords"]] + [(b["start"], b["end"]) for b in plan["broll"]]
        for i, (a, b) in enumerate(spans):                               # visual effects never overlap
            for c, d in spans[i + 1:]:
                self.assertTrue(b <= c or d <= a)

    def test_hook_card_is_respected(self):
        plan = plan_moments(WORDS, {"keywords": [{"phrase": "bank gaib", "label": "x", "emoji": ""}]}, 20.0, avoid_until=3.0)
        self.assertEqual(plan["keywords"], [])

    def test_heuristic_and_sfx(self):
        h = heuristic_moments(WORDS, "ternyata hasilnya nol besar")
        self.assertEqual(h["keywords"][0]["phrase"], "57.000")
        plan = plan_moments(WORDS, h, 20.0)
        cues = sfx_events(plan, shot_switches=[1.0, 2.0, 9.0])
        kinds = [k for _, k in cues]
        self.assertIn("ding", kinds)
        self.assertIn("boom", kinds)
        self.assertEqual(sum(1 for k in kinds if k == "whoosh"), 2)       # switches 1.0 and 9.0, not 2.0

    def test_extract_json_from_prose(self):
        self.assertEqual(_extract_json('Sure!\n```json\n{"keywords": []}\n```'), {"keywords": []})
        self.assertIsNone(_extract_json("no json here"))

    def test_punch_zoom_filter(self):
        f = build_zoom_filter([], 1080, 1920, punch=[(3.0, 4.2)])
        self.assertIn("zoompan", f)
        self.assertIn("sin(on*2.7)", f)
        self.assertIsNone(build_zoom_filter([], 1080, 1920))


if __name__ == "__main__":
    unittest.main()
