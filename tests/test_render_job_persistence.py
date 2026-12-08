import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.schemas.render import RenderBatchRequest, RenderSettingsModel
from backend.services import render_service as rs


def _request(**kw):
    return RenderBatchRequest(
        video_url="https://www.youtube.com/watch?v=BgKpSJoqs9Q", video_id="BgKpSJoqs9Q",
        clips=[{"start_time": 1.0, "end_time": 20.0, "title": "A"}],
        settings=RenderSettingsModel(), **kw,
    )


class TestRenderJobPersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(rs, "BATCH_REQUEST_DIR", Path(self.tmp.name))
        self.patch.start()
        rs.BATCH_REQUESTS.clear()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()
        rs.BATCH_REQUESTS.clear()

    def test_request_survives_restart_without_cookies(self):
        rs.remember_batch_request("batch_1", _request(cookies="SID=secret"))
        on_disk = json.loads((Path(self.tmp.name) / "batch_1.json").read_text())
        self.assertNotIn("cookies", on_disk)
        rs.BATCH_REQUESTS.clear()  # simulate a restart
        req = rs.restore_batch_request("batch_1")
        self.assertIsNotNone(req)
        self.assertEqual(req.video_id, "BgKpSJoqs9Q")
        self.assertIsNone(req.cookies)

    def test_missing_or_unsafe_ids_return_none(self):
        self.assertIsNone(rs.restore_batch_request("nope"))
        self.assertIsNone(rs.restore_batch_request("../etc/passwd"))

    def test_in_flight_clips_become_retryable(self):
        batch = {"clips": [{"status": "completed"}, {"status": "rendering"}, {"status": "pending"}]}
        self.assertEqual(rs.mark_interrupted_clips(batch), 2)
        self.assertEqual([c["status"] for c in batch["clips"]], ["completed", "error", "error"])
        self.assertIn("Retry", batch["clips"][1]["error_message"])


if __name__ == "__main__":
    unittest.main()
