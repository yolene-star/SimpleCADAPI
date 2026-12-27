"""Exercise the actual bundled skill and the provider boundary without network I/O."""

import json
import os
from unittest.mock import Mock

import pytest
from test_model_acceptance import reply
from test_model_worker import source
from test_plate_requirements import send, setup

from simplecadapi.editor import task_trace
from simplecadapi.editor.local_agent import LocalTools
from simplecadapi.editor.modeling_skill import ModelingSkill
from simplecadapi.skill.lint import ALWAYS_READ


def _names(payload):
    return {tool["function"]["name"] for tool in payload["tools"]}


def _results(payload):
    return [
        json.loads(m["content"]) for m in payload["messages"] if m["role"] == "tool"
    ]


def test_model_selects_upstream_route_before_any_edit(tmp_path):
    client, thread = setup(tmp_path)
    write = ("write_file", {"path": "brief.md", "content": "assembly"})
    route = ("read_skill", {"workflow": "assembly-product-build"})
    client._agent_request = Mock(
        side_effect=[
            reply(route, write),
            reply(
                (
                    "read_skill",
                    {
                        "pages": [
                            "discipline/assembly-positioning.md",
                            "discipline/failure-and-repair.md",
                        ]
                    },
                )
            ),
            reply(text="已检查装配要求"),
        ]
    )
    send(client, thread, "检查轴承装配需要哪些步骤", "first")
    first, second, last = [
        call.args[0] for call in client._agent_request.call_args_list
    ]
    initial = first["messages"][0]["content"]
    assert first["messages"][0]["role"] == "system"
    assert "SimpleCAD SDK Skill" in initial and "Mode: unattended" in initial
    assert all(p in initial for p in ALWAYS_READ)
    assert "R1. Refine before you model" in initial
    assert "skill:if" not in initial and "tail -n +1" not in initial
    assert "Workflow: Assembly and Product Build" not in initial
    assert "read_skill" in _names(first)
    assert not _names(first).intersection({"write_file", "edit_file", "run_model"})
    assert {"write_file", "edit_file", "run_model"} <= _names(second)
    docs, rejected = _results(second)
    assert rejected["ok"] is False and not (tmp_path / "brief.md").exists()
    pages = docs["pages"]
    assert set(pages) == {
        "references/workflows/assembly-product-build.md",
        "references/domains/assembly-and-product.md",
        "references/domains/requirement-refinement.md",
        "references/discipline/assembly-positioning.md",
    }
    assert (
        "Validate positioning"
        in pages["references/workflows/assembly-product-build.md"]
    )
    more = _results(last)[-1]
    assert list(more["pages"]) == ["references/discipline/failure-and-repair.md"]
    assert more["already_read"] == ["references/discipline/assembly-positioning.md"]
    assert last["messages"][0] == first["messages"][0]
    (log,) = task_trace.directory(tmp_path).glob("*.jsonl")
    events = task_trace.read(tmp_path, log.stem)
    assert any(e["event"] == "skill" and e["mode"] == "unattended" for e in events)
    recorded = [e["result"] for e in events if e.get("name") == "read_skill"]
    assert set(recorded[0]["pages"]) == set(pages)
    assert "Validate positioning" not in log.read_text(encoding="utf8")


def test_no_route_state_or_skill_override_leaks_between_turns(tmp_path):
    (tmp_path / "SKILL.md").write_text("fake skill", encoding="utf8")
    client, thread = setup(tmp_path)
    client._agent_request = Mock(
        side_effect=[
            reply(("read_skill", {"workflow": "single-part-modeling"})),
            reply(("write_file", {"path": "BUILD_PLAN.md", "content": "plan"})),
            reply(text="已保存计划"),
            reply(("read_skill", {"workflow": "bogus"})),
            reply(("read_skill", {"pages": ["../SKILL.md"]})),
            reply(("run_model", {"path": "any.py"})),
            reply(text="已停止"),
        ]
    )
    send(client, thread, "准备零件建模计划", "first")
    assert (tmp_path / "BUILD_PLAN.md").read_text() == "plan"
    send(client, thread, "重新检查", "second")
    calls = [c.args[0] for c in client._agent_request.call_args_list]
    assert "fake skill" not in json.dumps(calls)
    assert "Role 3" in json.dumps(_results(calls[1]))
    assert all("write_file" not in _names(c) for c in calls[3:])
    assert all(r["ok"] is False for r in _results(calls[-1]))
    assert "read_skill" in _results(calls[-1])[-1]["error"]


def test_read_only_chat_does_not_load_modeling_skill(tmp_path):
    client, thread = setup(tmp_path)
    client._generate = Mock(return_value=iter([{"text": "OK"}]))
    list(
        client.stream({"thread": thread, "text": "hello", "client_message_id": "read"})
    )
    client._agent_request.assert_not_called()
    client._generate.assert_called_once()


def test_nested_workflow_by_page_supplies_its_own_read_now_set():
    skill = ModelingSkill()
    assembly = skill.read({"workflow": "assembly-product-build"})
    part = skill.read({"pages": ["workflows/single-part-modeling.md"]})
    assert skill.selected == "assembly-product-build"
    assert (
        "references/workflows/single-part-modeling/requirements-template.md"
        in part["pages"]
    )
    assert set(part["already_read"]) == {"references/domains/requirement-refinement.md"}
    assert not assembly["pages"].keys() & part["pages"].keys()
    assert not skill.read({"workflow": "single-part-modeling"})["pages"]


def test_all_upstream_workflows_and_generated_pages_are_readable():
    routes = ModelingSkill().routes
    assert {
        "assembly-product-build",
        "single-part-modeling",
        "drawing-reconstruction",
        "engineering-drawing",
        "export-and-translation",
        "scan-reconstruction",
        "step-reconstruction",
    } <= set(routes)
    for route, required in routes.items():
        batch = ModelingSkill().read({"workflow": route})
        assert set(batch["pages"]) == set(required)
        assert all("<!-- skill:" not in text for text in batch["pages"].values())
    docs = ModelingSkill().read(
        {
            "pages": [
                "docs/api/make_box_rsolid.md",
                "references/docs/api/make_box_rsolid.md",
            ]
        }
    )
    assert len(docs["pages"]) == 1
    assert "bottom_face_center" in next(iter(docs["pages"].values()))


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"pages": "SKILL.md"},
        {"pages": [None]},
        {"pages": []},
        {"pages": ["SKILL.md"] * 9},
        {"workflow": []},
        {"workflow": "nonexistent"},
        {"path": "SKILL.md"},
        {"workflow": "single-part-modeling", "pages": ["../SKILL.md"]},
        {"pages": ["workflows/single-part-modeling.md", "C:/work/project.md"]},
        {"pages": ["references/../../README.md"]},
    ],
)
def test_unknown_or_malformed_reads_are_atomic(args):
    skill = ModelingSkill()
    with pytest.raises(ValueError):
        skill.read(args)
    assert skill.selected is None
    assert not skill.read({"workflow": "single-part-modeling"})["already_read"]


def test_provider_gets_upstream_repair_page_once_after_failure(tmp_path):
    client, thread = setup(tmp_path)
    run = ("run_model", {"path": "missing.py"})
    client._agent_request = Mock(
        side_effect=[
            reply(("read_skill", {"workflow": "assembly-product-build"})),
            reply(run),
            reply(run),
            reply(text="未执行"),
        ]
    )
    send(client, thread, "运行现有装配", "first")
    payload = client._agent_request.call_args.args[0]
    _, first, second = _results(payload)
    assert not first["ok"] and not second["ok"]
    assert "Discipline: Failure and Repair" in json.dumps(first)
    assert "Discipline: Failure and Repair" not in json.dumps(second)


@pytest.mark.parametrize("mode", ["local", "docker"])
def test_notebook_verifier_feedback_is_distinct_from_host_checks(
    mode, tmp_path, monkeypatch
):
    if mode == "docker" and os.environ.get("SCA_TEST_DOCKER") != "1":
        pytest.skip("requires the real Docker worker")
    monkeypatch.setenv("SCA_AGENT_EXECUTION", mode)
    tools = LocalTools(tmp_path)
    (tmp_path / "panel.py").write_text(
        source(
            'print("not a verifier line")\n'
            'print("PASS volume", scad.make_box_rsolid(10,20,5).get_volume())'
        ),
        encoding="utf8",
    )
    result = tools.execute("run_model", {"path": "panel.py", "component_only": True})
    assert result["ok"], result
    (feedback,) = result["report"]["notebook_checks"]
    assert feedback.startswith("PASS volume ")
    assert float(feedback.split()[-1]) == pytest.approx(1000)
    assert not result["report"]["checks"]


def test_notebook_failure_cannot_be_hidden_by_later_pass_lines(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from simplecadapi.editor import model_worker

    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    (tmp_path / "panel.py").write_text(source(), encoding="utf8")
    output = (
        "private output\nFAIL diameter measured 11 expected 10\n"
        + "PASS reference 4\n" * 80
        + 'SCA_ACCEPTANCE {"sources":["panel.py"],"checks":[]}'
    )
    worker = SimpleNamespace(stdout=output, returncode=0)
    monkeypatch.setattr(model_worker, "execute", lambda *args: (worker, b"step"))
    result = LocalTools(tmp_path).execute("run_model", {"path": "panel.py"})
    assert not result["ok"] and "diameter" in result["error"]
    assert "private output" not in json.dumps(result)
    assert not list(tmp_path.rglob("*.step"))
