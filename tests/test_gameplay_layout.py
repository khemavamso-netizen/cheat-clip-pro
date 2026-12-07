"""Gameplay + speakers layout (pure helpers and filtergraph)."""
import unittest

from backend.video.gameplay_layout import build_gameplay_graph, cam_grid, remap_windows, ring_windows


class TestGameplayLayout(unittest.TestCase):
    def test_grid_fills_the_half(self):
        for n in (1, 2, 3, 4):
            tiles = cam_grid(n)
            self.assertEqual(len(tiles), n)
            self.assertEqual(sum(w * h for _, _, w, h in tiles), 1080 * 960)

    def test_rings_merge_and_remap(self):
        rings = ring_windows([0, 0, None, 1, 1, 0], 0.5, 2)
        self.assertEqual(rings, [[(0.0, 1.0), (2.5, 3.0)], [(1.5, 2.5)]])
        self.assertEqual(remap_windows([(1.0, 3.0)], [(0.0, 1.5), (2.5, 4.0)]), [(1.0, 1.5), (1.5, 2.0)])

    def test_graph_layout(self):
        cams = [{"cx": 0.1, "cy": 0.8, "w": 0.05, "h": 0.1}, {"cx": 0.9, "cy": 0.8, "w": 0.05, "h": 0.1},
                {"cx": 0.1, "cy": 0.2, "w": 0.05, "h": 0.1}]
        g = build_gameplay_graph(cams, [[(1.0, 2.0)], [], []], cams_on_top=False)
        self.assertIn("xstack=inputs=3:layout=0_0|360_0|720_0", g)
        self.assertIn("[gp_game][gp_cams]vstack", g)
        self.assertIn("color=0x23A55A", g)
        self.assertTrue(g.endswith("[layout_base]"))


if __name__ == "__main__":
    unittest.main()
