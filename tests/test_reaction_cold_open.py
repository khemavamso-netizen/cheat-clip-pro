"""Cold open on the clip's biggest reaction when the AI hook already opens the clip (pure helpers)."""
import unittest

from backend.video.hook_intro import PEAK_MAX_LEN, peak_window, pick_reaction_hook, plan_cold_open


def _words(*items):
    return [{"word": w, "start": s, "end": s + 0.4} for w, s in items]


class TestReactionColdOpen(unittest.TestCase):
    def test_strongest_burst_wins_and_starts_on_the_setup_line(self):
        words = _words(("terus", 10.0), ("dia", 10.5), ("bilang", 11.0), ("gitu", 11.5), ("dan", 20.0), ("aku", 20.6))
        hook = pick_reaction_hook(words, [(12.4, 3.1), (21.8, 5.0)], 30.0, seconds=2.5)
        # biggest reaction at 21.8 s, lead 1.5 s -> the word starting at 20.0 s (the setup) + plan's 0.15 s
        self.assertAlmostEqual(hook, 20.15)
        plan = plan_cold_open(words, 30.0, hook, 2.5)
        self.assertIsNotNone(plan)
        self.assertAlmostEqual(plan[0][0][0], 20.0)

    def test_laughter_word_counts_as_a_reaction(self):
        words = _words(("serius", 7.0), ("wkwkwk", 8.4))
        self.assertAlmostEqual(pick_reaction_hook(words, [], 20.0), 7.15)

    def test_weak_or_early_or_cut_reactions_are_ignored(self):
        self.assertIsNone(pick_reaction_hook([], [(9.0, 2.0)], 20.0))            # not loud enough
        self.assertIsNone(pick_reaction_hook([], [(1.8, 6.0)], 20.0))            # already at the start
        self.assertIsNone(pick_reaction_hook([], [(12.0, 6.0)], 20.0, keep_segments=[(0.0, 9.0)]))  # cut away
        self.assertIsNone(pick_reaction_hook([], [(25.0, 6.0)], 20.0))           # outside the clip


    def test_peak_line_runs_on_into_its_laugh(self):
        words = _words(("jadi", 3.0), ("aku", 12.0), ("salah", 12.4), ("masuk", 12.8), ("toilet", 13.2), ("cewek", 13.6), ("terus", 20.0))
        win = peak_window(words, "aku salah masuk toilet cewek", [(15.0, 4.0)], seconds=2.5)
        self.assertEqual(win[0], 12.0)
        self.assertAlmostEqual(win[1], 16.2)            # the laugh at 15.0 s is kept (+1.2 s)
        plan = plan_cold_open(words, 30.0, win[0] + 0.15, 2.5, end_local=win[1])
        self.assertAlmostEqual(plan[0][0][0], 12.0)
        self.assertAlmostEqual(plan[0][0][1], 16.28)

    def test_insight_without_laugh_keeps_the_whole_line(self):
        words = _words(*[(w, 8.0 + 0.4 * i) for i, w in enumerate("kuncinya bukan modal besar tapi berani mulai kecil hari ini".split())])
        win = peak_window(words, "kuncinya bukan modal besar tapi berani mulai kecil", [], seconds=2.5)
        self.assertEqual(win[0], 8.0)
        self.assertAlmostEqual(win[1], 8.0 + 0.4 * 7 + 0.4)   # to the end of "kecil"
        self.assertLessEqual(win[1] - win[0], PEAK_MAX_LEN)

    def test_peak_phrase_not_in_transcript(self):
        self.assertIsNone(peak_window(_words(("halo", 1.0)), "kalimat yang tidak ada"))


if __name__ == "__main__":
    unittest.main()
