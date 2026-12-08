import unittest

from backend.schemas.render import RenderSettingsModel
from backend.services.render_service import expand_ratio_variants, ratio_file_tag


class MultiRatioExportTest(unittest.TestCase):
    def test_settings_clean_extra_ratios(self):
        s = RenderSettingsModel(aspect_ratio="9:16", extra_aspect_ratios=["1:1", "9:16", "1:1", "bogus", "16:9", "4:3", "16:9_landscape"])
        self.assertEqual(s.extra_aspect_ratios, ["1:1", "16:9", "4:3"])

    def test_full_bleed_layout_drops_extras(self):
        s = RenderSettingsModel(streamer_preset="two_speaker", extra_aspect_ratios=["1:1"])
        self.assertEqual(s.extra_aspect_ratios, [])

    def test_expand_adds_one_copy_per_ratio(self):
        s = RenderSettingsModel(extra_aspect_ratios=["1:1", "16:9_landscape"])
        clips = [{"title": "a"}, {"title": "b"}]
        out = expand_ratio_variants(clips, s)
        self.assertEqual([c.get("aspect_ratio") for c in out], [None, "1:1", "16:9_landscape", None, "1:1", "16:9_landscape"])
        self.assertEqual([c["title"] for c in out], ["a", "a", "a", "b", "b", "b"])
        self.assertNotIn("aspect_ratio", clips[0])

    def test_no_expansion_when_merged_or_empty(self):
        clips = [{"title": "a"}]
        self.assertEqual(expand_ratio_variants(clips, RenderSettingsModel()), clips)
        merged = RenderSettingsModel(extra_aspect_ratios=["1:1"])
        merged.render_mode = "merged"
        self.assertEqual(expand_ratio_variants(clips, merged), clips)

    def test_file_tag(self):
        self.assertEqual(ratio_file_tag("1:1"), "1x1")
        self.assertEqual(ratio_file_tag("16:9_landscape"), "16x9land")
        self.assertEqual(ratio_file_tag(None), "")


if __name__ == "__main__":
    unittest.main()
