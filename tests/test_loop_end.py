import os
import shutil
import subprocess
import tempfile
import unittest

from backend.video.loop_end import apply_loop_ending, loop_filter

HAS_FFMPEG = shutil.which("ffmpeg") is not None


class TestLoopFilter(unittest.TestCase):
    def test_offset_keeps_length(self):
        g = loop_filter(10.0, 0.4)
        self.assertIn("offset=9.600", g)
        self.assertIn("afade=t=out", g)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg missing")
class TestLoopEnding(unittest.TestCase):
    def test_render(self):
        d = tempfile.mkdtemp()
        try:
            src = os.path.join(d, "c.mp4")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=180x320:rate=30:duration=4",
                            "-f", "lavfi", "-i", "sine=f=440:d=4", "-shortest", "-c:v", "libx264", "-c:a", "aac", src], check=True)
            self.assertTrue(apply_loop_ending(src, 4.0))
            dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
                                       stdout=subprocess.PIPE, text=True).stdout)
            self.assertAlmostEqual(dur, 4.0, delta=0.15)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
