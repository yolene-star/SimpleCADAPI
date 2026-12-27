"""Exercise the actual local Agent context without paid provider requests."""

import copy
import json
from unittest.mock import Mock

import pytest
from test_model_acceptance import reply, route
from test_modeling_skill import _results
from test_plate_requirements import send, setup
from test_tool_efficiency import exchange

from simplecadapi.editor import task_trace
from simplecadapi.editor.modeling_skill import REPAIR, ModelingSkill
from simplecadapi.editor.tool_efficiency import compact_messages

ASSEMBLY = "assembly-product-build"
NESTED = "single-part-modeling"
GUIDE = "references/docs/guides/notebook-runtime.md"
SOLID = "references/docs/core/solid.md"
SMALL = "references/docs/api/make_box_rsolid.md"
EXTRA = {"pages": [GUIDE, SOLID, SMALL, REPAIR]}
LIST = ("list_files", {})


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.delenv("SCA_AGENT_EFFICIENCY", raising=False)


def test_reopen_older_page_and_keep_workflow_and_evidence(tmp_path):
    client, thread = setup(tmp_path)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(("read_skill", EXTRA)),
            reply(LIST),
            reply(LIST),
            reply(("read_skill", {"pages": [GUIDE, "missing.md"]})),
            reply(("read_skill", {"pages": [GUIDE, SMALL], "full": True})),
            reply(text="OK"),
        ]
    )
    send(client, thread, "检查装配流程", "context")
    requests = [c.args[0] for c in client._agent_request.call_args_list]
    assert len(requests) == 7
    first = _results(requests[2])
    assert set(first[1]["pages"]) == set(EXTRA["pages"])
    assert _results(requests[3])[1] == first[1]
    old = _results(requests[4])
    assert old[0] == first[0]
    assert old[1]["pages"][REPAIR] == first[1]["pages"][REPAIR]
    assert old[1]["pages"][SMALL] == first[1]["pages"][SMALL]
    assert set(old[1]["folded"]) == {GUIDE, SOLID}
    assert "Project layout" in old[1]["folded"][GUIDE]
    assert "/// script" not in old[1]["folded"][GUIDE]
    assert "read_skill" in old[1]["reopen"]
    last = _results(requests[-1])
    assert last[-2]["ok"] is False
    assert last[-1]["already_read"] == [SMALL]
    assert last[-1]["pages"] == {GUIDE: first[1]["pages"][GUIDE]}
    assert GUIDE not in last[1]["pages"]
    assert all(r["messages"][0] == requests[0]["messages"][0] for r in requests)
    (log,) = task_trace.directory(tmp_path).glob("*.jsonl")
    events = task_trace.read(tmp_path, log.stem)
    assert "Notebook Runtime and Product Build Workflow" not in log.read_text(
        encoding="utf8"
    )
    assert [
        e["result"]["pages"]
        for e in events
        if e.get("name") == "read_skill" and "pages" in e["result"]
    ][-1] == [GUIDE]
    usage = [e["skill_context"] for e in events if e["event"] == "provider"]
    assert usage[2]["saved_chars"] == 0
    assert usage[4]["saved_chars"] == len(
        json.dumps(first[1], ensure_ascii=False)
    ) - len(json.dumps(old[1], ensure_ascii=False))


def test_full_nested_batch_then_fold_only_older_supplements():
    skill = ModelingSkill()
    turns = []
    for workflow in (ASSEMBLY, NESTED):
        args = {"workflow": workflow}
        turns += exchange("read_skill", args, skill.read(args))
    original = copy.deepcopy(turns)
    assert compact_messages(turns, skill=skill) == turns
    turns += exchange("read_skill", EXTRA, skill.read(EXTRA))
    turns += exchange(*LIST, [])
    snapshot = copy.deepcopy(turns)
    reduced = compact_messages(turns, skill=skill)
    assert turns == snapshot and turns[:4] == original
    assert reduced[:2] == turns[:2] and reduced[4:] == turns[4:]
    nested = json.loads(reduced[3]["content"])
    assert "references/workflows/single-part-modeling.md" in nested["pages"]
    assert nested["folded"]
    assert set(skill.read({"workflow": NESTED})["summarized"]) == set(nested["folded"])
    reread = skill.read({"workflow": NESTED, "full": True})
    assert set(reread["pages"]) == set(nested["folded"])
    assert set(reread["pages"]) | set(reread["already_read"]) == set(
        skill.routes[NESTED]
    )


def test_new_workflow_reopens_its_previously_folded_required_pages():
    skill = ModelingSkill()
    args = {"pages": ["discipline/requirement-and-cad-brief.md", GUIDE, SOLID]}
    initial = skill.read(args)
    history = exchange("read_skill", args, initial) + exchange(*LIST, []) * 2
    compact_messages(history, skill=skill)
    path = "references/discipline/requirement-and-cad-brief.md"
    assert path in skill.read(args)["summarized"]
    batch = skill.read({"workflow": NESTED})
    assert batch["pages"][path] == initial["pages"][path]


def test_small_history_and_disabled_mode_are_lossless(monkeypatch):
    skill = ModelingSkill()
    args = {"pages": [GUIDE]}
    history = exchange("read_skill", args, skill.read(args)) + exchange(*LIST, []) * 3
    assert compact_messages(history, skill=skill) == history
    monkeypatch.setenv("SCA_AGENT_EFFICIENCY", "0")
    history += (
        exchange("read_skill", EXTRA, skill.read(EXTRA)) + exchange(*LIST, []) * 3
    )
    assert compact_messages(history, skill=skill) == history
    assert not skill.read(EXTRA)["pages"]


def test_repeat_before_expiry_renews_page_and_does_not_duplicate_it():
    skill = ModelingSkill()
    first = skill.read(EXTRA)
    history = exchange("read_skill", EXTRA, first) + exchange(*LIST, [])
    args = {"pages": [SOLID]}
    repeated = skill.read(args)
    assert repeated["already_read"] == [SOLID] and not repeated["pages"]
    history += exchange("read_skill", args, repeated)
    visible = compact_messages(history, skill=skill)
    early = json.loads(visible[1]["content"])
    assert early["pages"][SOLID] == first["pages"][SOLID]
    assert set(early["folded"]) == {GUIDE}
    history += exchange(*LIST, []) * 2
    later = compact_messages(history, skill=skill)
    assert SOLID in json.loads(later[1]["content"])["folded"]
    assert skill.read(dict(args, full=True))["pages"] == {SOLID: first["pages"][SOLID]}


def test_default_rereads_keep_archived_pages_short_and_can_restore_one():
    design = "references/discipline/notebook-cell-design.md"
    feature = "references/discipline/feature-tree-convention.md"
    skill = ModelingSkill()
    route_args = {"workflow": ASSEMBLY}
    history = exchange("read_skill", route_args, skill.read(route_args))
    args = {"pages": [design, feature, GUIDE]}
    first = skill.read(args)
    history += exchange("read_skill", args, first) + exchange(*LIST, []) * 2
    for _ in range(5):
        projected = compact_messages(history, skill=skill)
        folded = json.loads(projected[3]["content"])["folded"]
        assert set(folded) == set(args["pages"])
        assert "one defining cell" in folded[design]
        result = skill.read(args)
        assert result["pages"] == {} and not result["already_read"]
        assert result["summarized"] == args["pages"]
        assert "full=true" in result["reopen"]
        assert len(json.dumps(result)) < 512
        history += exchange("read_skill", args, result)

    # A new page still arrives in full even if requested in a mixed batch.
    mixed = {"pages": [design, SOLID, SMALL]}
    batch = skill.read(mixed)
    assert batch["summarized"] == [design]
    assert set(batch["pages"]) == {SOLID, SMALL}
    history += exchange("read_skill", mixed, batch)
    compact_messages(history, skill=skill)
    restore = {"pages": [design, SMALL], "full": True}
    reopened = skill.read(restore)
    assert reopened["already_read"] == [SMALL]
    assert reopened["pages"] == {design: first["pages"][design]}
    history += exchange("read_skill", restore, reopened)
    sent = compact_messages(history, skill=skill)
    assert json.loads(sent[-1]["content"])["pages"] == reopened["pages"]
    assert not skill.read(restore)["pages"]
    assert not skill.read(args)["pages"]


def test_bad_batch_suggests_real_paths_without_consuming_or_selecting():
    skill = ModelingSkill()
    with pytest.raises(ValueError) as exc:
        skill.read(
            {
                "workflow": ASSEMBLY,
                "pages": [
                    "core/assembly.md",
                    SOLID,
                    "docs/core/Placement.md",
                    "unlisted.md",
                ],
            }
        )
    assert "docs/api/Assembly.md" in str(exc.value)
    assert "docs/api/make_placement_rplacement.md" in str(exc.value)
    assert "unlisted.md" in str(exc.value)
    assert skill.selected is None
    assert set(skill.read({"pages": [SOLID]})["pages"]) == {SOLID}
    with pytest.raises(ValueError) as exc:
        skill.read({"pages": ["../../local/private.md"]})
    assert "local/private" not in str(exc.value)


def test_full_is_a_boolean_modifier_only():
    skill = ModelingSkill()
    with pytest.raises(ValueError):
        skill.read({"full": True})
    with pytest.raises(TypeError):
        skill.read({"pages": [GUIDE], "full": 1})


def test_only_the_sdk_tool_can_supply_pages_and_repair_record_is_unchanged():
    skill = ModelingSkill()
    first = skill.read(EXTRA)
    failed = {"ok": False, "error": "missing notebook", "skill_pages": first["pages"]}
    messages = (
        exchange("read_file", {"path": "plan.md"}, first)
        + exchange("read_skill", {}, {"ok": False, "error": "missing", **first})
        + exchange("run_model", {"path": "main.py"}, failed)
        + exchange(*LIST, []) * 4
    )
    assert compact_messages(messages, skill=skill) == messages
    assert not skill.read(EXTRA)["pages"]


def test_multiple_page_calls_in_one_provider_round_stay_together():
    skill = ModelingSkill()
    args = [{"pages": [path]} for path in (SOLID, GUIDE)]
    assistant = reply(*[("read_skill", opt) for opt in args])["choices"][0]["message"]
    assistant["reasoning_content"] = "retained"
    messages = [assistant]
    for index, opt in enumerate(args):
        messages.append(
            {
                "role": "tool",
                "tool_call_id": str(index),
                "content": json.dumps(skill.read(opt), ensure_ascii=False),
            }
        )
    messages += exchange(*LIST, [])
    assert compact_messages(messages, skill=skill) == messages
    messages += exchange(*LIST, [])
    folded = compact_messages(messages, skill=skill)
    assert folded[0] == assistant
    assert SOLID in json.loads(folded[1]["content"])["folded"]
    assert GUIDE in json.loads(folded[2]["content"])["folded"]
    assert compact_messages(messages, skill=skill) == folded
