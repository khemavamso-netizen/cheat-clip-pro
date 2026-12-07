"""TikTok / Instagram links as clip sources (detection only; no network)."""
import unittest

from backend.services.social_service import detect_social_platform, is_social_video_id


class TestSocialSources(unittest.TestCase):
    def test_tiktok_links(self):
        for url in (
            "https://www.tiktok.com/@scout2015/video/6718335390845095173",
            "https://vm.tiktok.com/ZMexample1/",
            "https://vt.tiktok.com/ZSexample2/",
        ):
            self.assertEqual(detect_social_platform(url), "tiktok", url)

    def test_instagram_links(self):
        for url in (
            "https://www.instagram.com/reel/C1a2b3c4d5e/",
            "https://www.instagram.com/reels/C1a2b3c4d5e/",
            "https://www.instagram.com/p/C1a2b3c4d5e/?igsh=abc",
            "https://www.instagram.com/someuser/reel/C1a2b3c4d5e/",
        ):
            self.assertEqual(detect_social_platform(url), "instagram", url)

    def test_other_links_are_not_social(self):
        for url in (
            "https://www.instagram.com/someuser/",
            "https://www.youtube.com/watch?v=8sr4sApCTVA",
            "https://notiktok.com/video/1",
            "",
        ):
            self.assertIsNone(detect_social_platform(url), url)

    def test_video_id_prefixes(self):
        self.assertTrue(is_social_video_id("tiktok_123_title"))
        self.assertTrue(is_social_video_id("ig_C1a2b3_title"))
        self.assertFalse(is_social_video_id("gdrive_abc"))


if __name__ == "__main__":
    unittest.main()
