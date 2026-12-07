"""Tests for the 2026 clipper formats: new layouts, safe zones, caption styles, AI labels."""
import os
import tempfile
import unittest

from backend.routers.analyze import CLIP_FORMATS, HOOK_TYPES, normalize_clip_label
from backend.schemas.render import RenderSettingsModel
from backend.video.filtergraph import build_ffmpeg_filtergraph
from backend.video.multi_layouts import NEW_LAYOUT_PRESETS, normalize_aspect_for_preset
from backend.video.safe_zones import clamp_subtitle_y, clamp_title_top, get_safe_zone
from backend.video_engine import generate_ass_file

WORDS = [
    {"word": "Ini", "start": 0.0, "end": 0.4},
    {"word": "tes", "start": 0.4, "end": 0.8},
    {"word": "caption", "start": 0.8, "end": 1.4},
]


class TestNewLayouts(unittest.TestCase):
    def test_filtergraph_for_each_new_layout(self):
        for preset in NEW_LAYOUT_PRESETS:
            for aspect in ("9:16", "16:9", "1:1"):
                graph, out = build_ffmpeg_filtergraph(aspect, "blurred", streamer_preset=preset)
                self.assertTrue(graph.startswith("[0:v]setpts"), preset)
                self.assertTrue(out.startswith("["), preset)
                self.assertNotIn("min(ih,iw,", graph)  # min() takes exactly 2 args

    def test_aspect_is_forced_to_portrait(self):
        for preset in NEW_LAYOUT_PRESETS:
            self.assertEqual(normalize_aspect_for_preset("16:9", preset), "9:16")
        self.assertEqual(normalize_aspect_for_preset("16:9", "pip_corner"), "16:9")

    def test_schema_forces_portrait(self):
        m = RenderSettingsModel(aspect_ratio="16:9", streamer_preset="two_speaker")
        self.assertEqual(m.aspect_ratio, "9:16")
        m2 = RenderSettingsModel(aspect_ratio="16:9", streamer_preset="pip_corner")
        self.assertEqual(m2.aspect_ratio, "16:9")


class TestSafeZones(unittest.TestCase):
    def test_off_is_a_noop(self):
        self.assertIsNone(get_safe_zone("off"))
        self.assertEqual(clamp_title_top(50, "off"), 50)
        self.assertEqual(clamp_subtitle_y(1800, "off", False, 80), 1800)

    def test_title_clamped_below_platform_top_band(self):
        self.assertGreaterEqual(clamp_title_top(10, "reels"), 210)
        self.assertEqual(clamp_title_top(900, "reels"), 900)

    def test_subtitle_clamped_above_bottom_band(self):
        y = clamp_subtitle_y(1900, "tiktok", False, 80)
        self.assertLessEqual(y, 1920 - 320)


class TestCaptionStyles(unittest.TestCase):
    def test_new_styles_generate_ass(self):
        for style in ("dynamic_minimal", "pill_box", "typewriter", "quiet_lowercase"):
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, f"{style}.ass")
                generate_ass_file(WORDS, style, "Outfit", path, safe_zone="tiktok")
                content = open(path, encoding="utf-8").read()
                self.assertIn("Dialogue:", content, style)

    def test_quiet_lowercase_forces_lowercase(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "q.ass")
            generate_ass_file(WORDS, "quiet_lowercase", "Outfit", path, text_case="uppercase")
            content = open(path, encoding="utf-8").read()
            self.assertIn("caption", content)
            self.assertNotIn("CAPTION", content)


class TestAiLabels(unittest.TestCase):
    def test_normalize_known_and_unknown(self):
        self.assertEqual(normalize_clip_label("Hot Take", CLIP_FORMATS), "hot_take")
        self.assertEqual(normalize_clip_label("outcome-first", HOOK_TYPES), "outcome_first")
        self.assertEqual(normalize_clip_label("nonsense", HOOK_TYPES), "")
        self.assertEqual(normalize_clip_label(None, HOOK_TYPES), "")


if __name__ == "__main__":
    unittest.main()
