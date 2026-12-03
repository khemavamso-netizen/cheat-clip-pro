import unittest

import numpy as np

from backend.video.reactions import detect_reactions, loud_bursts, reactions_prompt, text_reactions


class TestTextReactions(unittest.TestCase):
    def test_markers(self):
        tr = [
            {"start": 10, "text": "terus dia bilang gitu hahaha"},
            {"start": 30, "text": "[tepuk tangan]"},
            {"start": 50, "text": "wkwkwk parah"},
            {"start": 70, "text": "biasa aja"},
        ]
        kinds = dict(text_reactions(tr))
        self.assertEqual(kinds[10.0], "laughter")
        self.assertEqual(kinds[30.0], "applause")
        self.assertEqual(kinds[50.0], "laughter")
        self.assertNotIn(70.0, kinds)

    def test_single_exclamation_ignored_cluster_counted(self):
        self.assertEqual(text_reactions([{"start": 5, "text": "wah keren"}]), [])
        out = text_reactions([{"start": 5, "text": "wah"}, {"start": 9, "text": "gila sih"}])
        self.assertEqual([k for _, k in out], ["outburst", "outburst"])


class TestLoudBursts(unittest.TestCase):
    def test_finds_burst(self):
        rate = 4000
        rng = np.random.default_rng(0)
        x = rng.normal(0, 0.05, rate * 60).astype(np.float32)       # one minute of steady speech-level noise
        x[rate * 30: rate * 31] *= 6                                 # a loud second at 30 s
        bursts = loud_bursts(x, rate)
        self.assertTrue(any(abs(t - 30) <= 1 for t, _ in bursts))

    def test_detect_merges_and_prompt(self):
        r = detect_reactions([{"start": 10, "text": "hahaha"}, {"start": 11, "text": "wkwk"}], None, 0)
        self.assertEqual(len(r), 1)
        self.assertIn("REACTION MOMENTS", reactions_prompt(r))
        self.assertEqual(reactions_prompt([]), "")


if __name__ == "__main__":
    unittest.main()
