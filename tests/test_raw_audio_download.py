import asyncio
import os
import shutil
import subprocess
import tempfile
import unittest

from backend.services import download_service as ds


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class RawAudioDownloadTest(unittest.TestCase):
    def test_finish_converts_to_mp3(self):
        with tempfile.TemporaryDirectory() as tmp:
            mp4 = os.path.join(tmp, "vid_raw_1.mp4")
            subprocess.run([
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-shortest", "-c:v", "libx264", "-c:a", "aac", mp4,
            ], check=True)
            ds.raw_download_jobs["t1"] = {"status": "downloading"}
            try:
                asyncio.run(ds._finish_raw_download("t1", mp4, "vid_raw_1.mp4", "My Talk (Audio)", True))
                job = ds.raw_download_jobs["t1"]
                self.assertEqual(job["status"], "ready")
                self.assertEqual(job["filename"], "My Talk (Audio).mp3")
                self.assertTrue(job["download_url"].startswith("/api/download-rendered/vid_raw_1.mp3?"))
                self.assertTrue(os.path.exists(os.path.join(tmp, "vid_raw_1.mp3")))
                self.assertFalse(os.path.exists(mp4))
            finally:
                ds.raw_download_jobs.pop("t1", None)

    def test_finish_keeps_mp4_for_video(self):
        ds.raw_download_jobs["t2"] = {"status": "downloading"}
        try:
            asyncio.run(ds._finish_raw_download("t2", "/nonexistent.mp4", "x_raw.mp4", "Talk (Full Video)", False))
            self.assertEqual(ds.raw_download_jobs["t2"]["filename"], "Talk (Full Video).mp4")
        finally:
            ds.raw_download_jobs.pop("t2", None)


if __name__ == "__main__":
    unittest.main()
