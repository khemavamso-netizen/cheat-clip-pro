"""Marketplace helpers: clip registry similarity, proof redaction, competitor prompt."""
import json
import os
import tempfile
import unittest

from backend.services.campaign import build_campaign_prompt_block
from backend.services.clip_registry import similarity, write_proof


class TestMarketplace(unittest.TestCase):
    def test_similarity(self):
        a = [0b1010] * 8 + [2 ** 63 - 1] * 8
        self.assertEqual(similarity(a, a), 1.0)
        self.assertEqual(similarity(a[:8], [2 ** 63 - 1]), 0.0)
        self.assertEqual(similarity([], a), 0.0)

    def test_proof_drops_secrets(self):
        with tempfile.TemporaryDirectory() as d:
            mp4 = os.path.join(d, "clip_1.mp4")
            out = write_proof(mp4, {"settings": {"ai_engine": {"api_key": "x"}, "cookies": "c", "caption_style": "viral_pop"}})
            data = json.loads(open(out, encoding="utf-8").read())
            self.assertNotIn("ai_engine", data["settings"])
            self.assertNotIn("cookies", data["settings"])
            self.assertEqual(data["settings"]["caption_style"], "viral_pop")
            self.assertTrue(out.endswith("clip_1_proof.json"))

    def test_competitors_in_prompt(self):
        block = build_campaign_prompt_block({"name": "Milkow", "competitors": ["BrandX", "<script>"]})
        self.assertIn("BrandX", block)
        self.assertNotIn("<script>", block)


if __name__ == "__main__":
    unittest.main()
