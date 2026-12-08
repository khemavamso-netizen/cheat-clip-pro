import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "mcp_server.py"
spec = importlib.util.spec_from_file_location("cheatclip_mcp", SCRIPT)
mcp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mcp)


class TestMcpProtocol(unittest.TestCase):
    def test_initialize_and_list(self):
        init = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("tools", init["result"]["capabilities"])
        self.assertIsNone(mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        tools = {t["name"] for t in mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
        self.assertEqual(tools, {"app_status", "analyze_video", "render_clips", "render_status"})

    def test_unknown_method_and_tool(self):
        self.assertEqual(mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"})["error"]["code"], -32601)
        self.assertEqual(mcp.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "x"}})["error"]["code"], -32602)

    def test_tool_errors_are_reported_as_results(self):
        res = mcp.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "render_clips", "arguments": {"video_id": "zzz"}}})
        self.assertTrue(res["result"]["isError"])
        self.assertIn("analyze_video first", res["result"]["content"][0]["text"])

    def test_analyze_then_render_uses_cached_result(self):
        events = [b'data: {"step": 1}\n', b'data: {"done": true, "result": {"video_id": "abc", "title": "T", "clips": [{"title": "c1", "start_time": 1, "end_time": 20}], "transcript": [{"start": 0, "end": 2, "text": "x"}]}}\n']
        sent = {}

        class Resp:
            def __init__(self, lines=None, body=b""):
                self.lines, self.body = lines or [], body
            def __iter__(self):
                return iter(self.lines)
            def read(self):
                return self.body
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def fake(method, path, body=None, timeout=30.0):
            sent[path] = body
            if path == "/api/analyze":
                return Resp(events)
            return Resp(body=b'{"batch_id": "batch_1", "total_clips": 1}')

        with mock.patch.object(mcp, "_request", side_effect=fake):
            out = mcp.tool_analyze_video({"url": "https://youtu.be/abc", "provider": "ninerouter", "model": "cc/x"})
            self.assertEqual(out["clips"][0]["title"], "c1")
            self.assertEqual(sent["/api/analyze"]["custom_model"], "cc/x")
            r = mcp.tool_render_clips({"video_id": "abc", "subtitle_source": "captions"})
        self.assertEqual(r["batch_id"], "batch_1")
        self.assertEqual(sent["/api/render-batch"]["settings"]["subtitle_source"], "captions")
        self.assertEqual(len(sent["/api/render-batch"]["transcript"]), 1)

    def test_stdio_roundtrip(self):
        msgs = "\n".join(json.dumps(m) for m in [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]) + "\n"
        out = subprocess.run([sys.executable, str(SCRIPT)], input=msgs, capture_output=True, text=True, timeout=20)
        replies = [json.loads(line) for line in out.stdout.splitlines() if line.strip()]
        self.assertEqual([r["id"] for r in replies], [1, 2])


if __name__ == "__main__":
    unittest.main()
