import unittest

from backend.video.hook_score import heuristic, heuristic_score, parse

TR = [
    {"start": 100.0, "end": 103.0, "text": "jadi ya gitu deh"},
    {"start": 103.0, "end": 106.0, "text": "ternyata 57 ribu ton emas itu bohong?"},
    {"start": 106.0, "end": 140.0, "text": "dan seterusnya"},
]


class TestHookScore(unittest.TestCase):
    def test_filler_scores_low(self):
        self.assertLess(heuristic_score("jadi ya gitu deh"), heuristic_score("ternyata 57 ribu ton emas itu bohong?"))

    def test_heuristic_suggests_stronger_line(self):
        out = heuristic(TR, 100.0, 140.0)
        self.assertEqual(out["alternatives"][0]["start"], 103.0)

    def test_parse_snaps_and_filters(self):
        raw = '{"score": 3, "reason": "filler", "alternatives": [{"start": 103.4, "score": 8, "why": "x"}, {"start": 139, "score": 9}]}'
        out = parse(raw, TR, 100.0, 140.0)
        self.assertEqual(out["score"], 3)
        self.assertEqual([a["start"] for a in out["alternatives"]], [103.0])
        self.assertIsNone(parse("nope", TR, 100.0, 140.0))


if __name__ == "__main__":
    unittest.main()
