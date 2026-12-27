"""Per-turn optimizations must preserve provider history, failures and delivery checks."""

import copy
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_model_acceptance import reply
from test_model_worker import source
from test_plate_requirements import send, setup

from simplecadapi.editor import model_worker, task_trace, tool_efficiency
from simplecadapi.editor.local_agent import LocalTools
from simplecadapi.editor.tool_efficiency import compact_messages


@pytest.fixture(autouse=True)
def defaults(monkeypatch):
    monkeypatch.delenv("SCA_AGENT_EFFICIENCY", raising=False)


def exchange(name, arguments, result):
    # Different provider rounds may recycle the same call id.
    assistant = reply((name, arguments))["choices"][0]["message"]
    return [
        assistant,
        {"role": "tool", "tool_call_id": "0", "content": json.dumps(result)},
    ]


def test_only_compact_identical_successes_within_a_project_revision(monkeypatch):
    doc = "operation(x)\n" * 100
    read = exchange("read_file", {"path": "A.py"}, doc)
    sibling = exchange("read_file", {"path": "B.py"}, doc)
    changed = exchange("read_file", {"path": "A.py"}, doc + "changed")
    write = exchange("edit_file", {"path": "B.py"}, {"written": "B.py"})
    api = exchange("api_reference", {"name": "A"}, doc)
    failed = exchange("read_file", {"path": "A.py"}, {"ok": False, "error": doc})
    run = exchange("run_model", {"path": "A.py"}, {"ok": True, "report": doc})
    messages = (
        read
        + sibling
        + changed
        + read
        + write
        + read
        + api
        + failed * 2
        + run * 2
        + api
    )
    snapshot = copy.deepcopy(messages)
    compact = compact_messages(messages)
    assert messages == snapshot
    assert len(compact) == len(snapshot)
    assert [i for i, (a, b) in enumerate(zip(compact, snapshot)) if a != b] == [1, 13]
    assert len(json.dumps(compact)) < len(json.dumps(messages)) - len(doc)
    assert compact[-1]["content"] == api[-1]["content"]
    monkeypatch.setenv("SCA_AGENT_EFFICIENCY", "0")
    assert compact_messages(messages) == snapshot


def test_compact_overlapping_batch_entries_and_single_sdk_names():
    left, right, shared = ("left" * 60, "right" * 60, "shared" * 60)
    batch = exchange(
        "api_reference",
        {"names": ["left", "shared", "right"]},
        {"left": left, "shared": shared, "right": right},
    )
    single = exchange("api_reference", {"name": "scad.shared"}, shared)
    next_batch = exchange(
        "api_reference",
        {"names": ["right", "simplecadapi.shared"]},
        {"right": right, "simplecadapi.shared": shared},
    )
    failed = exchange("api_reference", {"name": "left"}, {"ok": False, "error": left})
    complete = exchange("api_reference", {"name": "left", "full": True}, left + "more")
    history = batch + single + next_batch + failed * 2 + complete
    snapshot = copy.deepcopy(history)
    compact = compact_messages(history)
    assert history == snapshot
    assert compact[4:] == snapshot[4:]
    assert compact[::2] == snapshot[::2]
    old = json.loads(compact[1]["content"])
    assert old["left"] == left
    assert "later" in old["shared"] and "later" in old["right"]
    assert "later" in compact[3]["content"]
    assert compact_messages(compact) == compact


def test_batched_duplicate_preserves_unrelated_and_unparseable_lookups():
    matches = [f"make_{n}" for n in range(24)]
    batch = exchange(
        "api_reference", {"names": ["a", "b"]}, {"a": matches, "b": matches}
    )
    malformed = exchange("api_reference", {"name": "b"}, matches)
    malformed[0]["tool_calls"][0]["function"]["arguments"] = "{"
    history = batch + malformed + exchange("api_reference", {"name": "a"}, matches)
    compact = compact_messages(history)
    assert compact[2:] == history[2:]
    first = json.loads(compact[1]["content"])
    assert first["b"] == matches and "later" in first["a"]


def test_compact_only_outbound_messages_and_preserve_tool_trace(tmp_path):
    client, thread = setup(tmp_path)
    call = ("api_reference", {"name": "add_component_rassembly"})
    responses = [reply(call), reply(call), reply(text="说明")]
    for response in responses:
        response["usage"] = {
            "prompt_tokens": 12,
            "completion_tokens": 3,
            "total_tokens": 15,
        }
    client._agent_request = Mock(side_effect=responses)
    send(client, thread, "如何使用这个函数？", "msg")
    requests = client._agent_request.call_args_list
    second, third = [
        [m["content"] for m in c.args[0]["messages"] if m["role"] == "tool"]
        for c in requests[1:]
    ]
    assert len(second) == 1 and len(third) == 2
    assert len(third[0]) < len(second[0]) and third[1] == second[0]
    print(
        "two identical API queries, response characters",
        2 * len(second[0]),
        "->",
        sum(map(len, third)),
    )
    events = task_trace.read(
        tmp_path, next(task_trace.directory(tmp_path).glob("*.jsonl")).stem
    )
    actual = [t["result"] for t in events if t["event"] == "tool"]
    assert (
        len(actual) == 2
        and actual[0] == actual[1]
        and "add_component_rassembly" in actual[0]
    )
    assert (
        sum(t["usage"]["total_tokens"] for t in events if t["event"] == "provider")
        == 45
    )


def accepted(root, path, targets):
    report = {"checks": [], "sources": [path.name], "step_valid": True}
    return SimpleNamespace(
        returncode=0, stdout="SCA_ACCEPTANCE " + json.dumps(report)
    ), b"step"


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    monkeypatch.setattr(tool_efficiency, "_image_id", lambda: "image-1")
    worker = Mock(side_effect=accepted)
    monkeypatch.setattr(model_worker, "execute", worker)
    for name in ["panel.py", "other.py"]:
        (tmp_path / name).write_text(source())
    return LocalTools(tmp_path), worker


PART = {"path": "panel.py", "component_only": True}


def test_only_successful_component_is_reused(session, tmp_path):
    tools, worker = session
    result = tools.execute("run_model", PART)
    assert not result["cache_hit"]
    result["report"]["checks"].append({"ok": False})
    hit = tools.execute("run_model", PART)
    assert hit["cache_hit"] and hit["report"]["checks"] == []
    assert worker.call_count == 1
    assert not list(tmp_path.rglob("*.step"))
    for _ in range(2):
        whole = tools.execute("run_model", {"path": "panel.py"})
        assert whole["ok"] and not whole.get("cache_hit")
        assert (tmp_path / whole["report"]["step"]).exists()
    assert worker.call_count == 3
    tools.execute("run_model", PART)
    LocalTools(tmp_path).execute("run_model", PART)
    assert worker.call_count == 5


def test_source_targets_poses_path_and_container_changes(
    session, tmp_path, monkeypatch
):
    tools, worker = session
    tools.execute("run_model", PART)
    args = dict(PART, path="other.py")
    tools.execute("run_model", args)
    (tmp_path / "panel.py").write_text(source() + "\n# changed\n")
    tools.execute("run_model", args)
    args["poses"] = [{"feed": 40}]
    tools.execute("run_model", args)
    args["poses"][0]["feed"] = 41
    tools.execute("run_model", args)
    tools.targets["height"] = 80
    tools.execute("run_model", args)
    monkeypatch.setattr(tool_efficiency, "_image_id", lambda: "image-2")
    tools.execute("run_model", args)
    monkeypatch.setenv("DOCKER_CONTEXT", "different")
    tools.execute("run_model", args)
    monkeypatch.setenv("SCA_AGENT_EFFICIENCY", "0")
    tools.execute("run_model", args)
    assert worker.call_count == 9


def test_unknown_environment_and_failures_are_not_cached(session, monkeypatch):
    tools, worker = session
    worker.side_effect = [
        (SimpleNamespace(returncode=1, stdout="", stderr="oops"), None),
        (SimpleNamespace(returncode=1, stdout="", stderr="oops"), None),
    ]
    for _ in range(2):
        assert not tools.execute("run_model", PART)["ok"]
    worker.side_effect = accepted
    monkeypatch.setattr(tool_efficiency, "_image_id", lambda: None)
    for _ in range(2):
        assert tools.execute("run_model", PART)["ok"]
    assert worker.call_count == 4


def test_recheck_source_after_inspecting_container(session, tmp_path, monkeypatch):
    tools, worker = session
    tools.execute("run_model", PART)

    def changed_during_inspection():
        (tmp_path / "other.py").write_text(source() + "\n# edited\n")
        return "image-1"

    monkeypatch.setattr(tool_efficiency, "_image_id", changed_during_inspection)
    with pytest.raises(ValueError, match="Project changed"):
        tools.execute("run_model", PART)
    assert worker.call_count == 1


def test_large_report_and_image_change_during_build_are_not_cached(
    session, monkeypatch
):
    tools, worker = session

    def large(*args):
        result, step = accepted(*args)
        result.stdout = result.stdout.replace("panel.py", "x" * (256 * 1024))
        return result, step

    worker.side_effect = large
    for _ in range(2):
        assert not tools.execute("run_model", PART)["cache_hit"]
    worker.side_effect = accepted
    monkeypatch.setattr(
        tool_efficiency, "_image_id", Mock(side_effect=["v1", "v2", "v1", "v1"])
    )
    for _ in range(2):
        assert not tools.execute("run_model", PART)["cache_hit"]
    assert worker.call_count == 4


@pytest.mark.skipif(
    os.getenv("SCA_TEST_DOCKER") != "1", reason="requires Docker worker"
)
def test_real_image_and_worker_component_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    worker = Mock(wraps=model_worker.execute)
    monkeypatch.setattr(model_worker, "execute", worker)
    (tmp_path / "panel.py").write_text(source())
    tools = LocalTools(tmp_path)
    start = time.monotonic()
    original = tools.execute("run_model", PART)
    built = time.monotonic()
    assert original["ok"] and not original["cache_hit"]
    cached = tools.execute("run_model", PART)
    reused = time.monotonic()
    assert cached["cache_hit"] and cached["report"] == original["report"]
    assert worker.call_count == 1
    final = tools.execute("run_model", {"path": "panel.py"})
    assert worker.call_count == 2
    print(
        f"component {built - start:.3f}s, repeat {reused - built:.3f}s, worker runs {worker.call_count}/3"
    )
    assert not final.get("cache_hit")
    assert (
        (tmp_path / final["report"]["step"]).read_bytes().startswith(b"ISO-10303-21;")
    )
