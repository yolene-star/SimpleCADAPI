import json
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from simplecadapi.editor.direct_chat import DirectChat
from simplecadapi.editor.local_agent import LocalTools, completion
from simplecadapi.editor.physpace import CloudError
from test_notebook_runtime import cell, notebook_text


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
        self.assertEqual(chunks[-1]["items"][-1]["parts"][1]["state"], "completed")

    def test_retries_only_incomplete_completions(self):
        client = DirectChat(self.root, "https://example.com/v1", "test-model", "fixture-key")
        thread = client.execute("create", {"title": "Retry"})["id"]
        body = dict(thread=thread, client_message_id="first", text="Check", agent_mode=True)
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


def _reply(*calls, text=""):
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [
            {"id": str(i), "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            for i, (name, args) in enumerate(calls)
        ]
    return {"choices": [{"message": message}]}


def _task(root):
    client = DirectChat(root, "https://example.com/v1", "fixture", "fixture")
    thread = client.execute("create", {"title": "test"})["id"]
    return client, dict(thread=thread, client_message_id="task", agent_mode=True, text="Build")


def test_repeated_api_queries_are_cached_and_bounded(tmp_path):
    import pytest
    client, body = _task(tmp_path)
    query = ("api_reference", {"name": "no_such_function"})
    client._agent_request = Mock(return_value=_reply(query))
    with patch.object(LocalTools, "execute", return_value=[]) as execute:
        with pytest.raises(CloudError, match="AGENT_REPEATED_QUERY"):
            list(client.stream(body))
        execute.assert_called_once()
    assert client._agent_request.call_count == 4
    assert client.execute("messages", body)["checkpoint"]["id"] == "task"


def test_automatic_continuation_keeps_complete_tool_pairs(tmp_path):
    client, body = _task(tmp_path)
    client._agent_request = Mock(side_effect=[_reply(("list_files", {}), text="milestone")] * 32 + [_reply(text="ok")])
    events = list(client.stream(body))
    assert any(json.loads(e["progress"])["phase"] == "continue" for e in events if "progress" in e)
    messages = client._agent_request.call_args.args[0]["messages"]
    assert messages[1]["content"].startswith("Build")
    assert "milestone" in messages[1]["content"]
    assert [m["role"] for m in messages[2:]] == ["assistant", "tool"] * 8
    assert len(events[-1]["items"][1]["parts"]) == 33


def test_limit_then_resume_after_restart(tmp_path):
    import pytest
    client, body = _task(tmp_path)
    client._agent_request = Mock(return_value=_reply(("list_files", {})))
    with patch("simplecadapi.editor.local_agent.ROUNDS_PER_STAGE", 1):
        with pytest.raises(CloudError, match="AGENT_STEP_LIMIT"):
            list(client.stream(body))
    assert client._agent_request.call_count == 3
    resumed = client.for_workspace(tmp_path)
    resumed._agent_request = Mock(return_value=_reply(text="ok"))
    with pytest.raises(CloudError, match="AGENT_TASK_CHANGED"):
        list(resumed.stream(dict(body, text="different", resume=True)))
    assert list(resumed.stream(dict(body, resume=True)))[-1]["done"]
    assert resumed._agent_request.call_args.args[0]["messages"][-1]["role"] == "tool"
    assert "checkpoint" not in resumed.execute("messages", body)
    assert list(resumed.stream(body)) == [{"done": True}]
    resumed._agent_request.assert_called_once()


def test_resume_mid_batch_skips_completed_edits_and_protects_changed_files(tmp_path):
    client, body = _task(tmp_path)
    client._agent_request = Mock(return_value=_reply(
        ("write_file", {"path": "part.py", "content": "x=1"}),
        ("edit_file", {"path": "part.py", "old": "x=1", "new": "x=2"}),
    ))
    stream = client.stream(body)
    for chunk in stream:
        if "tool" in chunk and json.loads(chunk["tool"])["state"] == "completed":
            break
    stream.close()
    path = tmp_path / "part.py"
    assert path.read_text() == "x=1"
    path.write_text("x=1 # changed")
    resumed = client.for_workspace(tmp_path)
    resumed._agent_request = Mock(return_value=_reply(text="review"))
    events = list(resumed.stream(body))
    assert path.read_text() == "x=1 # changed"
    assert [p["state"] for p in events[-1]["items"][1]["parts"][1:]] == ["completed", "failed"]


def test_transient_retries_do_not_reexecute_tools(tmp_path):
    client, body = _task(tmp_path)
    client._agent_request = Mock(side_effect=[
        _reply(("list_files", {})), CloudError("HTTP 429"), CloudError("HTTP 503"), _reply(text="ok")
    ])
    with patch.object(LocalTools, "execute", return_value=[]) as execute, patch("simplecadapi.editor.local_agent.time.sleep") as sleep:
        assert list(client.stream(body))[-1]["done"]
        execute.assert_called_once()
        assert [c.args[0] for c in sleep.call_args_list] == [1, 2]


def test_plan_requires_real_entry_rebuild_after_dependent_edits(tmp_path):
    client, body = _task(tmp_path)
    spec = dict(entry="main.py", stages=[dict(label="Support", files=["support.py"])],
                checks=[dict(kind="size", node="node/panel", axis=[1, 0, 0], value=10)])
    source = notebook_text(cell("""
        panel = scad.make_part_rpart(part_id=scad.notebook_id(), body=scad.make_box_rsolid(10,20,5))
    """, returns="panel"), table='id = "panel"')
    run = ("run_model", {"path": "main.py"})
    client._agent_request = Mock(side_effect=[
        _reply(("plan_model", spec)),
        _reply(("write_file", dict(path="support.py", content="x=1")),
               ("write_file", dict(path="main.py", content=source.replace("(10,20,5)", "(14,20,5)")))),
        _reply(run),
        _reply(text="premature"),
        _reply(("edit_file", dict(path="main.py", old="14,20,5", new="10,20,5"))),
        _reply(run),
        _reply(("edit_file", dict(path="support.py", old="x=1", new="x=2"))),
        _reply(text="premature"),
        _reply(run),
        _reply(text="validated"),
    ])
    events = list(client.stream(body))
    runs = [json.loads(e["tool"]) for e in events if "tool" in e]
    assert any(r.get("stage") == "Support" for r in runs)
    results = [json.loads(r["text"]) for r in runs if r["name"] == "run_model" and "text" in r]
    assert [r["ok"] for r in results] == [False, True, True]
    assert results[0]["failures"][0]["actual"] == 14
    assert results[0]["failures"][0]["expected"] == 10
    assert [e["text"] for e in events if "text" in e] == ["validated\n"]


def test_unchanged_failed_model_not_run_twice(tmp_path):
    import pytest
    client, body = _task(tmp_path)
    client._agent_request = Mock(return_value=_reply(("run_model", {"path": "main.py"})))
    with patch.object(LocalTools, "execute", return_value={"ok": False, "error": "NameError: name '_a' is not defined"}) as execute:
        with pytest.raises(CloudError, match="AGENT_REPAIR_LIMIT"):
            list(client.stream(body))
        execute.assert_called_once()
    assert "cell-local" in client._agent_request.call_args_list[1].args[0]["messages"][0]["content"]


def test_geometry_world_axes_and_misalignment():
    from types import SimpleNamespace
    import numpy as np
    from simplecadapi.editor.agent_geometry import Geometry

    def node(name, x):
        frame = SimpleNamespace(origin=[x, 0, 0], x_axis=[0, 1, 0], y_axis=[-1, 0, 0], z_axis=[0, 0, 1])
        return SimpleNamespace(node_id=name, part_key="mesh", placement=frame)

    mesh = SimpleNamespace(positions=np.array([[0, 0, 0], [.010, .030, -.020]]))
    geo = Geometry(SimpleNamespace(nodes=[node("a", 0), node("b", 5)], parts={"mesh": mesh}, motion=None))
    assert geo.measure(dict(kind="size", node="a", axis=[1,0,0], value=20), {})["ok"]
    for kind in ("coaxial", "inside"):
        result = geo.measure(dict(kind=kind, node="a", other="b", axis=[1,0,0], other_axis=[1,0,0]), {})
        assert not result["ok"] and result["actual"] == 5
    assert geo.measure(dict(kind="coaxial", node="a", other="b", point=[0,-5,0], other_axis=[0,0,1]), {})["ok"]


def test_oversized_response_retries_with_smaller_budget(tmp_path):
    client, body = _task(tmp_path)
    client._agent_request = Mock(side_effect=[CloudError("RESPONSE_TOO_LARGE"), _reply(text="ok")])
    assert list(client.stream(body))[-1]["done"]
    assert client._agent_request.call_args.args[0]["max_tokens"] == 4096
