"""Server tests using a fake engine, so no model is needed."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from nova import config
from nova.engine import Engine, EngineError, OllamaEngine
from nova.server import NovaServer, build_prompt, history_budget
from nova.store import Store


class FakeEngine(Engine):
    model = "fake"

    def __init__(self):
        self.chunks = ["Hello", " there"]
        self.fail = False
        self.prompts = []

    def status(self):
        return {"ready": True, "model": self.model, "detail": "test"}

    def stream_chat(self, messages):
        self.prompts.append(messages)
        yield from self.chunks
        if self.fail:
            raise EngineError("model broke")


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = FakeEngine()
        self.server = NovaServer(("127.0.0.1", 0), self.engine, Store(Path(self.tmp.name)))
        self.server.RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        all_headers = {"Content-Type": "application/json"}
        all_headers.update(headers or {})
        conn.request(method, path, None if body is None else json.dumps(body), all_headers)
        response = conn.getresponse()
        data = response.read().decode()
        conn.close()
        return response.status, data

    def new_chat(self):
        return json.loads(self.request("POST", "/api/conversations", {})[1])["id"]

    def chat(self, cid, message):
        status, data = self.request(
            "POST", "/api/chat", {"conversation_id": cid, "message": message})
        return status, [json.loads(line) for line in data.splitlines()]

    def saved(self, cid):
        return json.loads(self.request("GET", "/api/conversations/" + cid)[1])

    def test_serves_ui_and_status(self):
        for path in ("/", "/app.js", "/style.css", "/api/status"):
            self.assertEqual(self.request("GET", path)[0], 200, path)

    def test_streams_and_saves_reply(self):
        cid = self.new_chat()
        status, events = self.chat(cid, "Hi")
        self.assertEqual(status, 200)
        self.assertEqual([e["type"] for e in events], ["delta", "delta", "done"])
        saved = self.saved(cid)
        self.assertEqual(saved["title"], "Hi")
        self.assertEqual(saved["messages"][1]["content"], "Hello there")
        self.assertTrue(saved["messages"][1]["complete"])

    def test_follow_up_includes_history(self):
        cid = self.new_chat()
        self.chat(cid, "first")
        self.chat(cid, "second")
        self.assertEqual([m["role"] for m in self.engine.prompts[-1]],
                         ["system", "user", "assistant", "user"])

    def test_failure_keeps_partial_reply(self):
        self.engine.fail = True
        cid = self.new_chat()
        events = self.chat(cid, "Hi")[1]
        self.assertEqual(events[-1], {"type": "error", "message": "model broke"})
        self.assertFalse(self.saved(cid)["messages"][1]["complete"])

    def test_failure_with_no_reply_saves_nothing(self):
        self.engine.fail, self.engine.chunks = True, []
        cid = self.new_chat()
        self.assertEqual(self.chat(cid, "Hi")[1][-1]["type"], "error")
        self.assertEqual(self.saved(cid)["messages"], [])
        # The lock was released, so the next message is accepted.
        self.engine.fail, self.engine.chunks = False, ["ok"]
        self.assertEqual(self.chat(cid, "again")[1][-1]["type"], "done")

    def test_busy_returns_409(self):
        cid = self.new_chat()
        with self.server.generating:
            status = self.request(
                "POST", "/api/chat", {"conversation_id": cid, "message": "Hi"})[0]
        self.assertEqual(status, 409)

    def test_rejects_bad_input(self):
        cid = self.new_chat()
        for message, expected in (("  ", 400), ("x" * (config.MAX_MESSAGE_CHARS + 1), 400)):
            status = self.request(
                "POST", "/api/chat", {"conversation_id": cid, "message": message})[0]
            self.assertEqual(status, expected)
        self.assertEqual(self.request(
            "POST", "/api/chat", {"conversation_id": "../etc", "message": "Hi"})[0], 404)
        self.assertEqual(self.request("POST", "/api/chat", [1])[0], 400)

    def test_rejects_other_sites(self):
        self.assertEqual(self.request(
            "GET", "/api/conversations", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request(
            "POST", "/api/conversations", {}, {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.request(
            "POST", "/api/conversations", {}, {"Content-Type": "text/plain"})[0], 415)

    def test_rename_and_delete(self):
        cid = self.new_chat()
        path = "/api/conversations/" + cid
        self.assertEqual(self.request("PATCH", path, {"title": "Trip"})[0], 200)
        self.assertEqual(self.saved(cid)["title"], "Trip")
        self.assertEqual(self.request("DELETE", path)[0], 200)
        self.assertEqual(self.request("GET", path)[0], 404)


class UnitTest(unittest.TestCase):
    def test_old_history_is_dropped_in_pairs(self):
        big = "x" * int(history_budget() * 3.5 / 3)
        history = [{"role": r, "content": big} for r in ("user", "assistant")] * 3
        prompt, dropped = build_prompt(history, "now")
        self.assertEqual([m["role"] for m in prompt], ["system", "user", "assistant", "user"])
        self.assertEqual(dropped, 4)

    def test_engine_refuses_remote_server(self):
        with self.assertRaises(ValueError):
            OllamaEngine("https://api.example.com", "m", 1, 1)

    def test_engine_refuses_cloud_model(self):
        for name in ("qwen3.5:cloud", "qwen3.5:397b-cloud"):
            with self.assertRaises(ValueError):
                OllamaEngine("http://127.0.0.1:11434", name, 1, 1)

    def test_unreachable_engine_reports_not_ready(self):
        engine = OllamaEngine("http://127.0.0.1:1", "m", 1, 1)
        self.assertFalse(engine.status()["ready"])
        with self.assertRaises(EngineError):
            list(engine.stream_chat([]))


if __name__ == "__main__":
    unittest.main()
