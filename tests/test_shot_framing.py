"""Per-shot speaker framing (pure helpers; no video decoding)."""
import unittest

from backend.video.shot_framing import (
    MIN_FACE_W, build_shots, pick_main_face, piecewise_crop_ratio_expr, remap_shots,
)


class TestShotFraming(unittest.TestCase):
    def test_build_shots_merges_short_fragments(self):
        shots = build_shots([5.0, 5.3, 12.0], 20.0)
        self.assertEqual(shots, [(0.0, 5.3), (5.3, 12.0), (12.0, 20.0)])
        self.assertEqual(build_shots([], 10.0), [(0.0, 10.0)])

    def test_wall_mask_is_not_the_main_face(self):
        speaker = {"cx": 0.38, "cy": 0.33, "w": 0.13, "h": 0.3, "conf": 0.92}
        mask = {"cx": 0.73, "cy": 0.2, "w": 0.05, "h": 0.1, "conf": 0.85}
        self.assertIs(pick_main_face([mask, speaker]), speaker)
        tiny = {"cx": 0.5, "cy": 0.5, "w": MIN_FACE_W / 2, "h": 0.05, "conf": 0.99}
        self.assertIsNone(pick_main_face([tiny]))

    def test_piecewise_expression(self):
        shots = [{"start": 0, "end": 23.59, "cx": 0.38}, {"start": 23.59, "end": 31.4, "cx": 0.735}, {"start": 31.4, "end": 40, "cx": 0.4}]
        expr = piecewise_crop_ratio_expr(shots, lambda cx: cx)
        self.assertEqual(expr, "if(lt(t,23.590),0.3800,if(lt(t,31.400),0.7350,0.4000))")
        self.assertIsNone(piecewise_crop_ratio_expr([], lambda cx: cx))

    def test_remap_onto_jump_cut_timeline(self):
        shots = [{"start": 0.0, "end": 10.0, "cx": 0.3}, {"start": 10.0, "end": 20.0, "cx": 0.7}]
        # keep 2..6 and 8..14 -> new timeline: 0..4 (shot1), 4..6 (shot1), 6..10 (shot2)
        out = remap_shots(shots, [(2.0, 6.0), (8.0, 14.0)])
        self.assertEqual([(s["start"], s["end"], s["cx"]) for s in out], [(0.0, 6.0, 0.3), (6.0, 10.0, 0.7)])
        self.assertEqual(remap_shots(shots, None), shots)


if __name__ == "__main__":
    unittest.main()
