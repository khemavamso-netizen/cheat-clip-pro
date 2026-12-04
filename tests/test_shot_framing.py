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


class TestLayoutOverrides(unittest.TestCase):
    def test_single_split_and_auto(self):
        from backend.video.shot_framing import apply_layout_overrides
        shots = [
            {"start": 0, "end": 5, "cx": 0.53, "cy": 0.36, "split": {"top": {"cx": 0.32, "cy": 0.36}, "bottom": {"cx": 0.74, "cy": 0.36}},
             "tiles": [{"cx": 0.32, "cy": 0.36}, {"cx": 0.74, "cy": 0.36}]},
            {"start": 5, "end": 9, "cx": 0.57, "cy": 0.38},
            {"start": 9, "end": 12, "cx": 0.32, "cy": 0.4},
        ]
        out = apply_layout_overrides(shots, [{"start": 0, "end": 5, "mode": "single", "cx": 0.74},
                                             {"start": 9, "end": 12, "mode": "split"}])
        self.assertNotIn("split", out[0])
        self.assertEqual(out[0]["cx"], 0.74)
        self.assertEqual(out[1], shots[1])
        self.assertEqual(out[2]["split"]["top"]["cx"], 0.32)
        self.assertEqual(out[2]["split"]["bottom"]["cx"], 0.74)

    def test_layout_change_cuts(self):
        from backend.video.shot_framing import layout_change_cuts
        wide = ("wide", 3)
        host = ("faces", (2,))
        samples = [(i * 0.5, wide) for i in range(6)] + [(3 + i * 0.5, host) for i in range(8)] + [(7.0, wide)] + [(7.5 + i * 0.5, host) for i in range(4)]
        self.assertEqual(layout_change_cuts(samples), [2.8])

    def test_smart_tile_count_follows_head_count(self):
        from backend.video.shot_framing import smart_tile_people
        self.assertEqual(smart_tile_people([40], 40, 6.0), 0)               # 1 person: normal crop
        self.assertEqual(smart_tile_people([40, 38], 40, 6.0), 2)
        self.assertEqual(smart_tile_people([40, 39, 36], 40, 6.0), 3)
        self.assertEqual(smart_tile_people([40, 40, 40, 40], 40, 6.0), 4)
        self.assertEqual(smart_tile_people([40] * 5, 40, 6.0), 0)           # crowd: follow the speaker
        self.assertEqual(smart_tile_people([40, 10], 40, 6.0), 0)           # someone walking through
        self.assertEqual(smart_tile_people([40, 40], 40, 1.2), 0)           # shot too short to split

    def _faces(self, positions):
        return [{"cx": x, "cy": y, "w": 0.1, "h": 0.15, "conf": 0.9} for x, y in positions]

    def test_smart_split_shot_gets_one_tile_per_person(self):
        from backend.video.shot_framing import _analyse_shot
        three = [(0.2, 0.4), (0.5, 0.4), (0.8, 0.4)]
        samples = [(i * 0.1, self._faces(three), [None] * 3) for i in range(60)]
        out = _analyse_shot(samples, 0.0, 6.0, smart_split=True)
        self.assertEqual(len(out), 1)
        self.assertEqual([t["cx"] for t in out[0]["tiles"]], [0.2, 0.5, 0.8])
        single = [(i * 0.1, self._faces([(0.4, 0.4)]), [None]) for i in range(60)]
        self.assertNotIn("tiles", _analyse_shot(single, 0.0, 6.0, smart_split=True)[0])

    def test_smart_split_video_call_grid_keeps_reading_order(self):
        from backend.video.shot_framing import _analyse_shot
        grid = [(0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)]
        samples = [(i * 0.1, self._faces(grid), [None] * 4) for i in range(60)]
        out = _analyse_shot(samples, 0.0, 6.0, smart_split=True)
        self.assertEqual([(t["cx"], t["cy"]) for t in out[0]["tiles"]], grid)

    def test_tile_upscale_guard(self):
        from backend.video.shot_framing import MAX_TILE_UPSCALE, tile_upscale
        self.assertLess(tile_upscale(2, 1920, 1080), MAX_TILE_UPSCALE)
        self.assertLess(tile_upscale(4, 1920, 1080, grid=True), MAX_TILE_UPSCALE)
        self.assertGreater(tile_upscale(4, 1280, 720, grid=True), MAX_TILE_UPSCALE)
        self.assertGreater(tile_upscale(2, 854, 480), MAX_TILE_UPSCALE)

    def test_blurry_source_follows_speaker_instead_of_tiles(self):
        from backend.video.shot_framing import _analyse_shot
        grid = [(0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)]
        samples = [(i * 0.1, self._faces(grid), [None] * 4) for i in range(60)]
        sharp = _analyse_shot(samples, 0.0, 6.0, smart_split=True, src_w=1920, src_h=1080)
        self.assertTrue(sharp[0].get("grid"))
        soft = _analyse_shot(samples, 0.0, 6.0, smart_split=True, src_w=1280, src_h=720)
        self.assertNotIn("tiles", soft[0])

    def test_grid_tiles_are_cropped_inside_their_cell(self):
        from backend.video_engine import build_ffmpeg_filtergraph
        grid = [{"cx": x, "cy": y} for x, y in [(0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)]]
        shots = [{"start": 0, "end": 3, "cx": 0.5, "cy": 0.4}, {"start": 3, "end": 8, "cx": 0.5, "cy": 0.5, "tiles": grid, "grid": True}]
        fg, _ = build_ffmpeg_filtergraph(aspect_ratio="9:16", background_style="black", face_box={"cx": 0.5, "shots": shots})
        self.assertIn("crop='min(iw*0.476,", fg)
        self.assertIn("xstack=inputs=4", fg)
        shots[1].pop("grid")
        fg, _ = build_ffmpeg_filtergraph(aspect_ratio="9:16", background_style="black", face_box={"cx": 0.5, "shots": shots})
        self.assertNotIn("iw*0.476", fg)

    def test_short_shot_between_splits_keeps_the_split(self):
        from backend.video.shot_framing import bridge_short_tiles
        tiles = [{"cx": 0.3, "cy": 0.4}, {"cx": 0.76, "cy": 0.4}]
        split = {"start": 0, "end": 5, "cx": 0.53, "cy": 0.4, "tiles": tiles, "split": {"top": tiles[0], "bottom": tiles[1]}}
        short = {"start": 5, "end": 6.4, "cx": 0.33, "cy": 0.4, "people": [(0.33, 0.41), (0.75, 0.4)]}
        after = {**split, "start": 6.4, "end": 12}
        out = bridge_short_tiles([split, short, after])
        self.assertEqual(out[1]["tiles"], tiles)
        self.assertNotIn("people", out[1])
        # a different camera (one close-up face somewhere else) stays a single crop
        other = {"start": 5, "end": 6.4, "cx": 0.5, "cy": 0.4, "people": [(0.5, 0.4), (0.9, 0.4)]}
        self.assertNotIn("tiles", bridge_short_tiles([split, other, after])[1])
