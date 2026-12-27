"""Failure recovery through a DirectChat thread, without an external provider."""

import hashlib
import json
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_model_acceptance import outcome, reply, route
from test_model_worker import RUN, source
from test_plate_requirements import send, setup

from simplecadapi.editor import model_worker, task_trace
from simplecadapi.editor.physpace import CloudError

READ = ("read_file", {"path": "panel.py"})
LIST = ("list_files", {})


def write(value, path="panel.py"):
    return "write_file", {"path": path, "content": value}


def edit(old, new):
    return "edit_file", {"path": "panel.py", "old": old, "new": new}


def returned(parts, name):
    for part in parts[1:]:
        if part["content"]["name"] == name:
            return json.loads(part["content"]["text"])
    raise AssertionError(name)


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    client, thread = setup(tmp_path)
    key = hashlib.sha256(thread.encode()).hexdigest()
    return client, thread, tmp_path / ".sca-editor" / "isolated" / key


def fake_worker(root, path, targets):
    report = {"sources": [path.name], "checks": [], "step_valid": True}
    result = SimpleNamespace(
        returncode=0, stdout="SCA_ACCEPTANCE " + json.dumps(report), stderr=""
    )
    return result, b"ISO-10303-21;fixture"


def test_explicit_restore_only_same_thread(isolated, tmp_path, monkeypatch):
    monkeypatch.setattr(model_worker, "execute", fake_worker)
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source()), write("ignored", "readme.md")),
            reply(text="Done"),
        ]
    )
    failed = send(client, thread, "建模一个支架", "first")
    assert outcome(failed)["status"] == "failed"
    assert "恢复失败草稿" in failed[0]["content"]["text"]
    draft = history / "draft.json"
    assert list(json.loads(draft.read_text())["files"]) == ["panel.py"]
    assert not (history / "current").exists()
    assert not (tmp_path / "panel.py").exists()

    client = client.for_workspace(tmp_path)
    client._agent_request = Mock(side_effect=[reply(LIST), reply(text="暂不处理")])
    other = client.execute("create", {"title": "Other"})["id"]
    assert "没有" in send(client, other, "恢复失败草稿", "other")[0]["content"]["text"]
    client._agent_request.assert_not_called()
    regular = send(client, thread, "如何恢复失败草稿？", "regular")
    assert returned(regular, "list_files") == []

    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(READ, edit("10,20,5", "11,20,5"), RUN),
            reply(text="Done"),
        ]
    )
    done = send(client, thread, "恢复失败草稿，继续修复支架", "fix")
    first_prompt = client._agent_request.call_args_list[0].args[0]["messages"]
    assert any(
        "继续修复支架" in item["content"]
        for item in first_prompt
        if item["role"] == "user"
    )
    assert returned(done, "read_file") == source()
    result = outcome(done)
    assert result["status"] == "built"
    revision = (history / "current").read_text()
    assert tmp_path / result["directory"] == history / revision
    assert "11,20,5" in (history / revision / "panel.py").read_text()
    assert not draft.exists()
    events = task_trace.read(tmp_path, revision)
    assert any(e["event"] == "draft" and e["action"] == "restored" for e in events)


def test_last_success_and_discard(isolated, monkeypatch):
    monkeypatch.setattr(model_worker, "execute", fake_worker)
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source()), RUN),
            reply(text="Done"),
            route(),
            reply(READ, edit("10,20,5", "12,20,5")),
            reply(text="Done"),
            reply(READ),
            reply(text="仅查看"),
            route(),
            reply(READ, edit("12,20,5", "13,20,5")),
            reply(text="Done"),
        ]
    )
    assert outcome(send(client, thread, "新建支架", "one"))["status"] == "built"
    pointer = history / "current"
    previous = pointer.read_text()
    assert outcome(send(client, thread, "加宽", "two"))["status"] == "failed"
    assert returned(send(client, thread, "查看", "three"), "read_file") == source()
    assert outcome(send(client, thread, "恢复失败草稿", "four"))["status"] == "failed"
    assert pointer.read_text() == previous
    assert (history / previous / "panel.py").read_text() == source()
    assert "丢弃" in send(client, thread, "丢弃失败草稿", "five")[0]["content"]["text"]
    assert not (history / "draft.json").exists()
    assert "没有" in send(client, thread, "恢复失败草稿", "six")[0]["content"]["text"]
    assert client._agent_request.call_count == 11
    assert pointer.read_text() == previous


def test_restored_edits_must_be_included(isolated, monkeypatch):
    monkeypatch.setattr(model_worker, "execute", fake_worker)
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source()), write("x=1", "parts/arm.py")),
            reply(text="Done"),
            route(),
            reply(RUN),
            reply(text="Done"),
        ]
    )
    send(client, thread, "新建支架", "one")
    result = send(client, thread, "恢复失败草稿", "two")
    assert returned(result, "run_model")["missing"] == ["parts/arm.py"]
    assert outcome(result)["status"] == "failed"
    assert not (history / "current").exists()


def test_limit_keeps_original_measurement_targets(isolated, monkeypatch):
    worker = Mock(side_effect=fake_worker)
    monkeypatch.setattr(model_worker, "execute", worker)
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source())),
            *[reply(LIST)] * 30,
            route(),
            reply(RUN),
            reply(text="Done"),
        ]
    )
    failed = send(client, thread, "创建总高5 mm的支架", "one")
    assert "32" in outcome(failed)["reason"]
    assert client._agent_request.call_count == 32
    assert not (history / "current").exists()
    send(client, thread, "恢复失败草稿", "two")
    assert worker.call_args.args[2]["height"] == 5


@pytest.mark.parametrize(
    "bad",
    ["different_base", "other_thread", "../escape.py", ".private.py", "copy.step"],
)
def test_unsafe_or_stale_snapshot_not_loaded(isolated, tmp_path, bad):
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[route(), reply(write(source())), reply(text="Done")]
    )
    send(client, thread, "新建支架", "one")
    if bad == "different_base":
        (tmp_path / "new.py").write_text("changed=True")
    elif bad == "other_thread":
        thread = client.execute("create", {"title": "Other"})["id"]
        other = history.parent / hashlib.sha256(thread.encode()).hexdigest()
        other.mkdir()
        (other / "draft.json").write_bytes((history / "draft.json").read_bytes())
    else:
        path = history / "draft.json"
        state = json.loads(path.read_bytes())
        state["files"][bad] = state["files"].pop("panel.py")
        path.write_text(json.dumps(state))
    assert (
        "无法恢复" in send(client, thread, "恢复失败草稿", "two")[0]["content"]["text"]
    )
    assert not (history / "escape.py").exists()
    assert client._agent_request.call_count == 3


def test_interrupted_generation_and_unchanged_base(isolated):
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source())),
            *[CloudError("INCOMPLETE_RESPONSE")] * 3,
        ]
    )
    with pytest.raises(CloudError, match="INCOMPLETE_RESPONSE"):
        send(client, thread, "新建支架", "one")
    assert (history / "draft.json").exists() and not (history / "current").exists()
    client._agent_request = Mock(side_effect=[reply(READ), reply(text="仅查看")])
    assert "中断" in send(client, thread, "恢复失败草稿", "retry")[0]["content"]["text"]
    client._agent_request.assert_not_called()
    parts = send(client, thread, "恢复失败草稿，帮我检查支架", "two")
    assert returned(parts, "read_file") == source()


@pytest.mark.skipif(
    os.getenv("SCA_TEST_DOCKER") != "1", reason="requires Docker worker"
)
def test_repaired_draft_real_worker(isolated, tmp_path):
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source().replace("10,20,5", "-1,20,5")), RUN),
            reply(text="Done"),
            route(),
            reply(READ, edit("-1,20,5", "10,20,5"), RUN),
            reply(text="Done"),
        ]
    )
    assert outcome(send(client, thread, "新建支架", "one"))["status"] == "failed"
    result = outcome(send(client, thread, "恢复失败草稿", "two"))
    assert result["status"] == "built"
    folder = tmp_path / result["directory"]
    assert (folder / result["step"]).read_bytes().startswith(b"ISO-10303-21;")
    assert (folder / "panel.py").read_text() == source()
    assert not (history / "draft.json").exists()
