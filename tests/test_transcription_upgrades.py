import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.services.caption_parser import extract_reactions, parse_json3, words_for_range
from backend.services.youtube_service import normalize_transcript

JSON3 = {
    "events": [
        {"tStartMs": 0, "dDurationMs": 2000, "segs": [{"utf8": "[Music]"}]},
        {"tStartMs": 2000, "dDurationMs": 3000, "segs": [
            {"utf8": "ini"}, {"utf8": " modal", "tOffsetMs": 400}, {"utf8": " awalnya", "tOffsetMs": 900}]},
        {"tStartMs": 4500, "dDurationMs": 10, "aAppend": 1, "segs": [{"utf8": "\n"}]},
        {"tStartMs": 4600, "dDurationMs": 2500, "segs": [
            {"utf8": "cuma"}, {"utf8": " sejuta", "tOffsetMs": 500}, {"utf8": " [tertawa]", "tOffsetMs": 1200}]},
    ]
}


class TestJson3Parser(unittest.TestCase):
    def setUp(self):
        self.lines = parse_json3(JSON3)

    def test_reaction_only_event_is_dropped_but_kinds_kept_elsewhere(self):
        self.assertEqual([ln["text"] for ln in self.lines], ["ini modal awalnya", "cuma sejuta"])

    def test_word_timings_from_offsets(self):
        words = self.lines[0]["words"]
        self.assertEqual([w["word"] for w in words], ["ini", "modal", "awalnya"])
        self.assertAlmostEqual(words[1]["start"], 2.4)
        self.assertAlmostEqual(words[0]["end"], 2.4)          # runs to next word
        self.assertLessEqual(words[-1]["end"], self.lines[1]["start"])  # clamped at next line

    def test_reactions_recorded(self):
        self.assertEqual(self.lines[1]["reactions"], ["laughter"])
        self.assertNotIn("tertawa", self.lines[1]["text"])

    def test_overlapping_lines_are_clamped(self):
        a, b = self.lines
        self.assertLessEqual(a["start"] + a["duration"], b["start"] + 1e-6)

    def test_rolling_repeat_keeps_only_new_text(self):
        data = {"events": [
            {"tStartMs": 0, "dDurationMs": 1000, "segs": [{"utf8": "halo semua"}]},
            {"tStartMs": 1000, "dDurationMs": 1000, "segs": [{"utf8": "halo semua apa kabar"}]},
        ]}
        self.assertEqual([ln["text"] for ln in parse_json3(data)], ["halo semua", "apa kabar"])

    def test_extract_reactions_keeps_unknown_brackets(self):
        text, kinds = extract_reactions("[Applause] lihat [catatan] ini")
        self.assertEqual(kinds, ["applause"])
        self.assertIn("[catatan]", text)

    def test_normalize_keeps_words_and_reactions(self):
        norm = normalize_transcript(self.lines)
        self.assertIn("words", norm[0])
        self.assertEqual(norm[1]["reactions"], ["laughter"])


class TestManualCaptions(unittest.TestCase):
    def test_manual_caption_lines_get_no_invented_word_times(self):
        data = {"events": [
            {"tStartMs": 1200, "dDurationMs": 2160, "segs": [{"utf8": "All right, so here we are"}]},
            {"tStartMs": 5318, "dDurationMs": 2656, "segs": [{"utf8": "the cool thing about these guys"}]},
        ]}
        lines = parse_json3(data)
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("words" not in ln for ln in lines))
        self.assertEqual(words_for_range(lines, 0.0, 10.0), [])

    def test_partial_word_coverage_falls_back(self):
        lines = parse_json3(JSON3) + [{"text": "tanpa timing", "start": 7.5, "duration": 2.0}]
        self.assertEqual(words_for_range(lines, 2.0, 9.0), [])
        self.assertTrue(words_for_range(lines, 2.0, 7.0))


class TestAutoCaptionMultiTokenSegments(unittest.TestCase):
    def test_multi_token_segment_is_spread_in_auto_doc(self):
        single = [{"tStartMs": i * 1000, "dDurationMs": 1000,
                   "segs": [{"utf8": f"w{i}a"}, {"utf8": f" w{i}b", "tOffsetMs": 500}]} for i in range(15)]
        odd = {"tStartMs": 20000, "dDurationMs": 2000,
               "segs": [{"utf8": "Kalista ikut naik"}, {"utf8": " juga", "tOffsetMs": 1500}]}
        lines = parse_json3({"events": single + [odd]})
        words = lines[-1]["words"]
        self.assertEqual([w["word"] for w in words], ["Kalista", "ikut", "naik", "juga"])
        self.assertEqual([w["start"] for w in words], [20.0, 20.5, 21.0, 21.5])
        self.assertTrue(words_for_range(lines, 0.0, 22.0))

    def test_manual_doc_still_gets_no_words(self):
        data = {"events": [{"tStartMs": i * 3000, "dDurationMs": 3000, "segs": [{"utf8": f"kalimat manual nomor {i}"}]}
                           for i in range(30)]}
        self.assertTrue(all("words" not in ln for ln in parse_json3(data)))


class TestCaptionWordLines(unittest.TestCase):
    def setUp(self):
        from backend.services import render_service
        self.rs = render_service
        render_service._CAPTION_WORD_LINES.clear()

    def test_fetches_once_per_video_and_caches(self):
        fetched = [{"text": "halo", "start": 0.0, "duration": 1.0,
                    "words": [{"word": "halo", "start": 0.0, "end": 1.0}]}]
        with mock.patch("backend.services.youtube_service.fetch_transcript_ytdlp", return_value=fetched) as f:
            a = asyncio.run(self.rs.caption_word_lines("https://www.youtube.com/watch?v=BgKpSJoqs9Q"))
            b = asyncio.run(self.rs.caption_word_lines("https://youtu.be/BgKpSJoqs9Q"))
        self.assertEqual(a, fetched)
        self.assertEqual(b, fetched)
        self.assertEqual(f.call_count, 1)

    def test_lines_without_words_are_not_used(self):
        with mock.patch("backend.services.youtube_service.fetch_transcript_ytdlp",
                        return_value=[{"text": "x", "start": 0.0, "duration": 1.0}]):
            self.assertEqual(asyncio.run(self.rs.caption_word_lines("https://www.youtube.com/watch?v=BgKpSJoqs9Q")), [])

    def test_non_youtube_url_skips_fetch(self):
        with mock.patch("backend.services.youtube_service.fetch_transcript_ytdlp") as f:
            self.assertEqual(asyncio.run(self.rs.caption_word_lines("https://www.twitch.tv/videos/123")), [])
        f.assert_not_called()


class TestWordsForRange(unittest.TestCase):
    def test_relative_words_inside_range(self):
        lines = parse_json3(JSON3)
        words = words_for_range(lines, 2.3, 5.0)  # "sejuta" starts at 5.1
        self.assertEqual([w["word"] for w in words], ["ini", "modal", "awalnya", "cuma"])
        self.assertEqual(words[0]["start"], 0.0)
        self.assertTrue(all(0.0 <= w["start"] <= w["end"] <= 2.7 for w in words))

    def test_no_word_timings_returns_empty(self):
        self.assertEqual(words_for_range([{"start": 0, "end": 5, "text": "x"}], 0, 5), [])




if __name__ == "__main__":
    unittest.main()
