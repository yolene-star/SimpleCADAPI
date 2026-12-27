import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_model_acceptance import route
from test_notebook_runtime import cell, notebook_text

from simplecadapi.editor.direct_chat import DirectChat
from simplecadapi.editor.local_agent import LocalTools, completion
from simplecadapi.editor.physpace import CloudError


class LocalAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tools = LocalTools(self.root)

    def test_file_scope_and_existing_source_protection(self):
        for path in ("../escape.py", ".sca-editor/key.md", "secrets.env", ".git/config", "nested/../../outside.py"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.tools.path(path)
        (self.root / "original.py").write_text("x = 1", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.tools.execute("write_file", {"path": "original.py", "content": "x = 2"})
        self.assertEqual(self.tools.execute("read_file", {"path": "original.py"}), "x = 1")
        self.tools.execute("write_file", {"path": "original.py", "content": "x = 2"})
        self.assertEqual((self.root / "original.py").read_text(), "x = 2")
        with self.assertRaises(SyntaxError):
            self.tools.execute("write_file", {"path": "original.py", "content": "invalid ("})
        self.assertEqual((self.root / "original.py").read_text(), "x = 2")

    def test_edit_requires_read_and_a_unique_match(self):
        source = self.root / "piece.py"
        source.write_text("x = 1\ny = 1\n", encoding="utf-8")
        args = {"path": "piece.py", "old": "x = 1", "new": "x = 2"}
        with self.assertRaises(ValueError):
            self.tools.execute("edit_file", args)
        self.tools.execute("read_file", {"path": "piece.py"})
        with self.assertRaises(ValueError):
            self.tools.execute("edit_file", dict(args, old="1"))
        self.tools.execute("edit_file", args)
        self.assertEqual(source.read_text(), "x = 2\ny = 1\n")

    def test_real_tool_round_trip_without_a_provider(self):
        client = DirectChat(self.root, "https://example.com/v1", "test-model", "fixture-key")
        thread = client.execute("create", {"title": "Test"})["id"]
        replies = iter([
            route(),
            {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "write-1", "type": "function", "function": {"name": "write_file", "arguments": json.dumps({"path": "agent.py", "content": "generated_by_agent = True\n"})}}
            ]}}]},
            {"choices": [{"message": {"role": "assistant", "content": "Source written."}}]},
        ])
        client._agent_request = lambda body: next(replies)
        chunks = list(client.stream({"thread": thread, "client_message_id": "request-1", "text": "Create source", "agent_mode": True}))
        self.assertTrue((self.root / "agent.py").is_file())
        self.assertTrue(chunks[-1]["done"])
        self.assertTrue(any("tool" in c for c in chunks))
        actions = chunks[-1]["items"][-1]["parts"][1:3]
        self.assertEqual(
            [(a["content"]["name"], a["state"]) for a in actions],
            [("read_skill", "completed"), ("write_file", "completed")],
        )

    def test_retries_only_incomplete_completions(self):
        client = DirectChat(self.root, "https://example.com/v1", "test-model", "fixture-key")
        thread = client.execute("create", {"title": "Retry"})["id"]
        body = {
            "thread": thread,
            "client_message_id": "first",
            "text": "Check",
            "agent_mode": True,
        }
        client._agent_request = Mock(side_effect=[
            CloudError("INCOMPLETE_RESPONSE"),
            {"choices": [{"message": {"role": "assistant", "content": "Ready"}}]},
        ])
        self.assertTrue(list(client.stream(body))[-1]["done"])
        self.assertEqual(client._agent_request.call_count, 2)
        for code, attempts in [("INCOMPLETE_RESPONSE", 3), ("HTTP 401", 1)]:
            client._agent_request = Mock(side_effect=CloudError(code))
            with self.assertRaisesRegex(CloudError, code):
                list(client.stream(dict(body, client_message_id="next")))
            self.assertEqual(client._agent_request.call_count, attempts)

    @patch.dict("os.environ", PYTHONPATH="")
    def test_runs_authored_notebook_and_only_opens_a_valid_result(self):
        opened = []
        tools = LocalTools(self.root, opened.append)
        source = notebook_text(cell('''
            panel = scad.make_part_rpart(part_id=scad.notebook_id(), body=scad.make_box_rsolid(10,20,5))
            scad.set_render_appearance(panel, finish="brushed")
        ''', returns="panel"), table='id = "panel"')
        tools.execute("write_file", {"path": "panel.py", "content": source})
        result = tools.execute("run_model", {"path": "panel.py"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(opened, ["panel.py"])

        tools.execute("write_file", {"path": "broken.py", "content": "raise ValueError('bad model')"})
        self.assertFalse(tools.execute("run_model", {"path": "broken.py"})["ok"])
        self.assertEqual(opened, ["panel.py"])

    def test_collects_streamed_tool_arguments_and_rejects_incomplete_stream(self):
        events = [
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "read_file", "arguments": '{"path":'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '"part.py"}'}}]}, "finish_reason": "tool_calls"}]},
        ]
        source = "".join("data: " + json.dumps(e) + "\n\n" for e in events).encode() + b"data: [DONE]\n\n"
        call = completion(io.BytesIO(source))["choices"][0]["message"]["tool_calls"][0]
        self.assertEqual(json.loads(call["function"]["arguments"]), {"path": "part.py"})
        with self.assertRaises(CloudError):
            completion(io.BytesIO(("data: " + json.dumps(events[0]) + "\n\n").encode()))
