import os
import shutil
import tempfile
import unittest

from backend.services import brands

ASS = """[Script Info]
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: SubStyle,Montserrat,75,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,4,0,2,40,40,0,1
Style: NarrBox,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:01.00,SubStyle,,0,0,0,,{\\q2\\an2\\pos(540,1880)}{\\c&H0000E6FF\\3c&H00000000}KATA{\\c&H00FFFFFF\\3c&H00000000} biasa
Dialogue: 6,0:00:00.00,0:00:05.00,NarrBox,,0,0,0,,{\\an7\\pos(28,1000)\\c&H00B4B4B4&\\alpha&HF0&\\p1}m 0 0 l 10 0{\\p0}
"""


class TestBrands(unittest.TestCase):
    def setUp(self):
        self.accounts = brands.load_brands()
        if not self.accounts:
            self.skipTest("no brand kit in backend/data/brands")

    def test_eleven_accounts_and_unknown(self):
        expected = {"secuil.network", "secuil.cuan", "secuil.pop", "secuil.life", "secuil.money", "secuil.buzz", "secuil.daily",
                    "sela.media", "sela.modal", "sela.rame", "sela.kini"}
        self.assertTrue(expected <= set(self.accounts))
        self.assertIsNone(brands.get_account("nope.unknown"))
        self.assertIsNone(brands.get_account(None))

    def test_highlight_rules(self):
        self.assertEqual(brands.highlight_color(self.accounts["secuil.pop"]), "#FF0080")      # niche colour
        self.assertEqual(brands.highlight_color(self.accounts["secuil.money"]), "#BEFF00")    # foreground on dark
        self.assertEqual(brands.highlight_color(self.accounts["secuil.network"]), "#BEFF00")  # first accent
        self.assertEqual(brands.highlight_color(self.accounts["sela.rame"]), "#FFC933")       # yellow label

    def test_font_fallback(self):
        fam, exact = brands.resolve_font("Anton")
        self.assertEqual((fam, exact), ("Anton", True))
        fam, exact = brands.resolve_font("Fraunces Black")
        if not exact:
            self.assertEqual(fam, "DM Serif Display")
        else:
            self.assertTrue(brands.ass_family(fam).startswith("Fraunces"))
        self.assertEqual(brands.resolve_font("Nonexistent Font Bold"), ("Inter", False))

    def test_wordmark_within_limits(self):
        d = tempfile.mkdtemp()
        try:
            from PIL import Image
            for aid in ("secuil.pop", "sela.rame"):
                out = brands.wordmark_png(self.accounts[aid], os.path.join(d, aid + ".png"))
                self.assertTrue(out)
                im = Image.open(out)
                self.assertLessEqual(im.width, 220)
                self.assertLessEqual(im.height, 72)
                self.assertLess(max(im.getchannel("A").getdata()), 256)
            ov = brands.watermark_overlay(self.accounts["secuil.pop"], os.path.join(d, "w.png"), 20)
            self.assertEqual((ov["x"], ov["y"]), ("90", "220"))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_restyle_secuil_and_sela(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "a.ass")
            with open(p, "w") as f:
                f.write(ASS)
            brands.apply_brand_to_ass(p, self.accounts["secuil.pop"], subtitle_y=1250)
            t = open(p).read()
            self.assertIn("Style: SubStyle,Inter,64,&H00FFFFFF", t)
            self.assertIn("\\c&H008000FF", t)              # pink highlight
            self.assertIn("\\pos(540,1250)", t)
            self.assertIn("Style: NarrBox,Arial,20,&H008000FF", t)
            with open(p, "w") as f:
                f.write(ASS)
            brands.apply_brand_to_ass(p, self.accounts["sela.rame"])
            t = open(p).read()
            self.assertIn(",3,10,0,2", t)                   # SubStyle box
            line = [l for l in t.splitlines() if l.startswith("Dialogue: 0")][0]
            self.assertIn("\\c&H00111111&\\3c&H0033C9FF&}KATA", line)        # yellow label on the highlighted word
            self.assertIn("\\c&H00111111&\\3c&H00E6F4FF&} biasa", line)      # ink on cream after it
            self.assertNotIn("&H00FFFFFF", line)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
