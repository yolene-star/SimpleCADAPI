"""Budget handling at the actual DirectChat boundary, with no provider calls."""

import json
from unittest.mock import Mock

import pytest
import test_isolated_drafts as draft
from industrial_cases import PROMPTS
from test_isolated_drafts import LIST, READ, edit, fake_worker, write
from test_model_acceptance import outcome, reply, route
from test_model_worker import RUN, source
from test_modeling_skill import _names
from test_plate_requirements import send

from simplecadapi.editor import model_worker, task_trace

isolated = draft.isolated
ASSEMBLY = "assembly-product-build"
QUERY = ("api_reference", {"name": "make_box_rsolid"})
PAGES = ("read_skill", {"pages": ["docs/guides/notebook-runtime.md"]})
REFS = {"read_skill", "api_reference"}
INITIAL = PROMPTS["hsr"][0]


def _requests(client):
    return [call.args[0] for call in client._agent_request.call_args_list]


def _budget(payload):
    return json.loads(payload["messages"][-1]["content"])["assembly_progress"]


def test_lookup_pause_counts_replies_and_unlocks_repair(
    isolated, monkeypatch, tmp_path
):
    client, thread, _ = isolated
    worker = Mock(side_effect=fake_worker)
    monkeypatch.setattr(model_worker, "execute", worker)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            *[reply(QUERY, PAGES)] * 5,
            reply(
                write(source()),
                ("run_model", {"path": "panel.py", "component_only": True}),
            ),
            reply(("run_model", {"path": "missing.py"})),
            reply(PAGES, edit("10,20,5", "11,20,5")),
            reply(RUN),
            reply(text="done"),
        ]
    )
    result = outcome(send(client, thread, INITIAL, "one"))
    req = _requests(client)
    assert all(REFS <= _names(p) for p in req[:6])
    assert not _names(req[6]) & REFS
    assert {
        "read_file",
        "list_files",
        "write_file",
        "edit_file",
        "run_model",
    } <= _names(req[6])
    assert "26" in _budget(req[6]) and "paused" in _budget(req[6])
    assert "whole" in _budget(req[7]) and "repair" in _budget(req[8]).lower()
    assert all(REFS <= _names(p) for p in req[7:])
    assert result["status"] == "built" and worker.call_count == 2
    (log,) = task_trace.directory(tmp_path).glob("*.jsonl")
    events = task_trace.read(tmp_path, log.stem)
    progress = [e["assembly_progress"] for e in events if e.get("assembly_progress")]
    assert [x["remaining"] for x in progress if x["paused"]] == [26]
    assert all(p["messages"][0] == req[0]["messages"][0] for p in req)


def test_persistent_lookup_no_longer_drops_initial_drawing(isolated, monkeypatch):
    client, thread, history = isolated
    worker = Mock(side_effect=fake_worker)
    monkeypatch.setattr(model_worker, "execute", worker)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            *[reply(QUERY)] * 31,
            route(ASSEMBLY),
            reply(write(source()), RUN),
            reply(text="done"),
        ]
    )
    failed = outcome(send(client, thread, INITIAL, "first"))
    assert failed["status"] == "failed" and "32" in failed["reason"]
    assert client._agent_request.call_count == 32
    assert not (history / "draft.json").exists() and not (history / "current").exists()
    req = _requests(client)
    assert not _names(req[6]) & REFS and REFS <= _names(req[7])
    assert "paused" in req[7]["messages"][-1]["content"]
    assert "1 request" in _budget(req[-1])
    worker.assert_not_called()
    second = outcome(send(client, thread, PROMPTS["hsr"][1], "next"))
    assert second["status"] == "failed"  # fixture provides no position evidence
    assert len(worker.call_args.args[2]["placement_change"]["drawing"]) == 23
    assert _requests(client)[32]["messages"][-3]["content"] == INITIAL


def test_draft_and_exhausted_trials_do_not_claim_a_real_run(isolated, monkeypatch):
    client, thread, _ = isolated
    worker = Mock(side_effect=fake_worker)
    monkeypatch.setattr(model_worker, "execute", worker)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source())),
            reply(text="done"),
            route(ASSEMBLY),
            reply(READ),
            *[reply(LIST)] * 18,
            reply(write(source(), "scratch/test.py")),
            reply(RUN),
            reply(text="done"),
        ]
    )
    send(client, thread, INITIAL, "initial")
    parts = send(client, thread, "继续", "retry")
    req = _requests(client)[3:]
    assert "draft" in _budget(req[1]).lower()
    assert "12 requests" in _budget(req[20]) and "whole" in _budget(req[20])
    assert "whole" in _budget(req[21])
    assert draft.returned(parts, "write_file")["code"] == "PROBE_BUDGET_EXHAUSTED"
    assert worker.call_count == 1


def test_late_lookup_window_and_readonly_results_are_isolated(isolated, monkeypatch):
    client, thread, _ = isolated
    monkeypatch.setattr(model_worker, "execute", fake_worker)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source())),
            *[reply(LIST)] * 16,
            reply(QUERY),
            reply(QUERY),
            reply(READ),
            reply(RUN),
            reply(text="done"),
        ]
    )
    send(client, thread, "做一套装配体，不要倒角", "early")
    requests = _requests(client)
    assert REFS <= _names(requests[19]) and not _names(requests[20]) & REFS
    assert REFS <= _names(requests[21])
    assert "whole" in _budget(requests[21])
    # Only the outgoing most recent tool carries a transient hint. The next
    # request sees the original file result and no hint after the whole run.
    assert json.loads(requests[21]["messages"][-1]["content"])["result"] == source()
    assert json.loads(requests[22]["messages"][-3]["content"]) == source()
    assert "assembly_progress" not in requests[22]["messages"][-1]["content"]


@pytest.mark.parametrize(
    ("workflow", "prompt"),
    [
        ("single-part-modeling", "创建一个零件"),
        (ASSEMBLY, "请解释如何创建装配体，不要建模。"),
        (ASSEMBLY, "How do I build an assembly?"),
        (ASSEMBLY, "只查看装配资料，不修改文件"),
    ],
)
def test_no_assembly_pacing_for_other_tasks(isolated, workflow, prompt):
    client, thread, _ = isolated
    client._agent_request = Mock(
        side_effect=[
            route(workflow),
            *[reply(QUERY)] * 9,
            reply(text="说明"),
        ]
    )
    send(client, thread, prompt, "one")
    requests = _requests(client)
    assert all(REFS <= _names(r) for r in requests)
    assert all(
        "assembly_progress" not in r["messages"][-1]["content"] for r in requests
    )
    assert all(
        json.dumps(p["messages"][0]) == json.dumps(requests[0]["messages"][0])
        for p in requests
    )
