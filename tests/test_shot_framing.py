"""Per-shot speaker framing (pure helpers; no video decoding)."""
import unittest

from backend.video.shot_framing import (
    MIN_FACE_W, build_shots, choose_speakers, snap_positions, pick_main_face, piecewise_crop_ratio_expr, remap_shots,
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


class TestActiveSpeaker(unittest.TestCase):
    def test_follows_the_talking_person_with_hold(self):
        L, R = 0, 1
        talk = lambda who: {L: 9.0, R: 1.0} if who == L else {L: 1.0, R: 9.0}
        windows = [talk(L)] * 6 + [talk(R)] * 6
        self.assertEqual(choose_speakers(windows, min_hold_windows=3), [L] * 6 + [R] * 6)

    def test_short_blip_does_not_flip_the_crop(self):
        L, R = 0, 1
        windows = [{L: 9.0, R: 1.0}] * 5 + [{L: 1.0, R: 9.0}] + [{L: 9.0, R: 1.0}] * 5
        self.assertEqual(set(choose_speakers(windows, min_hold_windows=3)), {L})

    def test_undecided_windows_keep_current_speaker(self):
        windows = [{0: 1.0, 1: 9.0}] * 4 + [{0: 5.0, 1: 5.2}] * 4 + [{}] * 2
        self.assertEqual(choose_speakers(windows, min_hold_windows=3), [1] * 10)


class TestSnap(unittest.TestCase):
    def test_same_camera_gets_one_position_and_merges(self):
        shots = [{"start": 0, "end": 5, "cx": 0.75, "cy": 0.3}, {"start": 5, "end": 6, "cx": 0.29, "cy": 0.3},
                 {"start": 6, "end": 7, "cx": 0.30, "cy": 0.3}, {"start": 7, "end": 9, "cx": 0.74, "cy": 0.3}]
        out = snap_positions(shots)
        self.assertEqual([s["cx"] for s in out], [0.75, 0.29, 0.75])
        self.assertEqual((out[1]["start"], out[1]["end"]), (5, 7))


def _eval_expr(expr, t):
    import math
    env = {"lt": lambda a, b: a < b, "cos": math.cos, "PI": math.pi, "t": t}
    env["if"] = None
    return eval(expr.replace("if(", "_if("), {"_if": lambda c, a, b: a if c else b, **env})


class TestEasedPan(unittest.TestCase):
    def test_speaker_switch_glides_camera_cut_jumps(self):
        shots = [{"start": 0, "end": 4, "cx": 0.3}, {"start": 4, "end": 8, "cx": 0.7, "ease": True},
                 {"start": 8, "end": 12, "cx": 0.3}]
        expr = piecewise_crop_ratio_expr(shots, lambda cx: cx)
        self.assertAlmostEqual(_eval_expr(expr, 3.9), 0.3)
        self.assertAlmostEqual(_eval_expr(expr, 4.2), 0.5, places=3)   # halfway through the glide
        self.assertAlmostEqual(_eval_expr(expr, 5.0), 0.7)
        self.assertAlmostEqual(_eval_expr(expr, 8.01), 0.3)            # hard cut stays a cut


class TestSplitAndSpeakers(unittest.TestCase):
    def test_wants_split_only_for_back_and_forth_two_shots(self):
        from backend.video.shot_framing import wants_split
        self.assertTrue(wants_split([0, 0, 1, 1, 0, 0], 2, 6.0))
        self.assertFalse(wants_split([0, 0, 0, 1, 1, 1], 2, 6.0))   # one hand-over: follow the speaker
        self.assertFalse(wants_split([0, 1, 0, 1], 3, 6.0))         # three people: never split
        self.assertFalse(wants_split([0, 1, 0, 1], 2, 1.0))         # too short to be worth it
        self.assertTrue(wants_split([None, None], 2, 6.0))          # reaction shot

    def test_split_enable_and_crop_exprs(self):
        from backend.video.shot_framing import split_crop_exprs, split_enable_expr
        shots = [{"start": 0, "end": 3, "cx": 0.5}, {"start": 3, "end": 6, "cx": 0.5,
                 "split": {"top": {"cx": 0.3, "cy": 0.3}, "bottom": {"cx": 0.7, "cy": 0.32}}}]
        self.assertEqual(split_enable_expr(shots), "between(t,3.000,5.999)")
        x, y = split_crop_exprs(shots, "bottom")
        self.assertAlmostEqual(_eval_expr(x, 4.0), 0.7)
        self.assertAlmostEqual(_eval_expr(y, 4.0), 0.32)
        self.assertIsNone(split_enable_expr(shots[:1]))

    def test_recolor_captions_by_speaker(self):
        import os, tempfile
        from backend.video.shot_framing import recolor_ass_by_speaker
        from backend.video_engine import generate_ass_file
        words = [{"word": f"kata{i}", "start": i * 0.5, "end": i * 0.5 + 0.4} for i in range(16)]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.ass")
            generate_ass_file(words, "viral_pop", "Montserrat", p, duration_seconds=8)
            shots = [{"start": 0, "end": 4, "cx": 0.3, "speaker": 0}, {"start": 4, "end": 8, "cx": 0.7, "speaker": 1}]
            self.assertGreater(recolor_ass_by_speaker(p, shots), 0)
            txt = open(p, encoding="utf-8").read()
            late = [l for l in txt.splitlines() if l.startswith("Dialogue: 0,0:00:05")]
            self.assertTrue(any("\\c&H00F8BD38\\3c" in l for l in late))      # #38BDF8 in ASS BGR
            early = [l for l in txt.splitlines() if l.startswith("Dialogue: 0,0:00:01")]
            self.assertFalse(any("F8BD38" in l for l in early))
            self.assertEqual(recolor_ass_by_speaker(p, shots[:1]), 0)


class TestIdentities(unittest.TestCase):
    def test_faces_beat_clothes(self):
        import numpy as np
        from backend.video.shot_framing import cluster_identities
        a = np.zeros(128, np.float32); a[0] = 1.0
        b = np.zeros(128, np.float32); b[1] = 1.0
        a2 = a.copy(); a2[2] = 0.3; a2 /= np.linalg.norm(a2)          # same face, other lighting
        red = np.zeros(72, np.float32); red[0] = 1.0
        blue = np.zeros(72, np.float32); blue[40] = 1.0
        # same person in a red and a blue outfit -> one id; a different face in red -> another id
        ids = cluster_identities([a, a2, b, None], [red, blue, red, blue], [5, 5, 5, 2])
        self.assertEqual(ids[0], ids[1])
        self.assertNotEqual(ids[0], ids[2])
        self.assertEqual(ids[3], ids[1])                              # no face: clothes fallback
        self.assertEqual(ids[0], 0)


class TestStackedTiles(unittest.TestCase):
    def test_three_tile_exprs_and_enable(self):
        from backend.video.shot_framing import tile_crop_exprs, tiles_enable_expr
        shots = [{"start": 0, "end": 4, "cx": 0.7},
                 {"start": 4, "end": 9, "cx": 0.5, "tiles": [{"cx": 0.2, "cy": 0.3}, {"cx": 0.5, "cy": 0.32}, {"cx": 0.8, "cy": 0.31}]}]
        self.assertEqual(tiles_enable_expr(shots, 3), "between(t,4.000,8.999)")
        self.assertIsNone(tiles_enable_expr(shots, 2))
        x, y = tile_crop_exprs(shots, 3, 2)
        self.assertAlmostEqual(_eval_expr(x, 6.0), 0.8)
        self.assertAlmostEqual(_eval_expr(y, 6.0), 0.31)

    def test_filtergraph_builds_three_stack(self):
        from backend.video.filtergraph import build_ffmpeg_filtergraph
        shots = [{"start": 0, "end": 4, "cx": 0.7},
                 {"start": 4, "end": 9, "cx": 0.5, "tiles": [{"cx": 0.2, "cy": 0.3}, {"cx": 0.5, "cy": 0.3}, {"cx": 0.8, "cy": 0.3}]}]
        fc, _ = build_ffmpeg_filtergraph("9:16", "none", streamer_preset="three_speaker",
                                         face_box={"cx": 0.5, "cy": 0.35, "found": True, "shots": shots})
        self.assertIn("vstack=inputs=3", fc)
        self.assertIn("scale=1080:640", fc)


class TestFourGrid(unittest.TestCase):
    def test_four_people_grid(self):
        from backend.video.filtergraph import build_ffmpeg_filtergraph
        tiles = [{"cx": x, "cy": 0.3} for x in (0.15, 0.4, 0.6, 0.85)]
        shots = [{"start": 0, "end": 3, "cx": 0.5}, {"start": 3, "end": 8, "cx": 0.5, "tiles": tiles}]
        fc, _ = build_ffmpeg_filtergraph("9:16", "none", streamer_preset="four_speaker",
                                         face_box={"cx": 0.5, "cy": 0.35, "found": True, "shots": shots})
        self.assertIn("xstack=inputs=4:layout=0_0|540_0|0_960|540_960", fc)
        self.assertIn("scale=540:960", fc)


if __name__ == "__main__":
    unittest.main()
