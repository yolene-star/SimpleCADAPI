"""Regression checks for notebook advice, against the real model-tool boundary."""

from unittest.mock import Mock

import pytest
from test_isolated_drafts import write
from test_model_acceptance import reply, route
from test_modeling_skill import _results
from test_notebook_runtime import cell, notebook_text
from test_plate_requirements import send, setup

from simplecadapi.editor.assembly_progress import AssemblyProgress
from simplecadapi.editor.local_agent import LocalTools, notebook_error


@pytest.fixture
def tools(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    return LocalTools(tmp_path)


def save(tools, *cells):
    src = notebook_text(*cells, table='id="unit"')
    saved = tools.execute("write_file", {"path": "unit.py", "content": src})
    assert saved["written"] == "unit.py"
    assert (tools.root / "unit.py").read_text(encoding="utf-8") == src
    return saved


def notes(saved):
    return {note["code"]: note for note in saved.get("modeling_notes", [])}


NEW = "stage = scad.make_assembly_rassembly(assembly_id=scad.notebook_id())"
ADD = (
    "result = scad.add_component_rassembly(stage, "
    "scad.make_part_rpart('cube', scad.make_box_rsolid(1, 1, 1)), 'base', "
    "scad.make_placement_rplacement(origin=(0, 0, 0)))"
)
SOLVE = "result = scad.solve_assembly_constraints_rassembly(assembly=stage)"
CHECK = "print(result)"


def test_direct_ocp_import_does_not_hide_existing_conflicts(tools):
    saved = save(tools, cell("from OCP.Bnd import Bnd_Box\nx = 2"), cell("x = 3"))
    assert saved["preflight"]["code"] == "duplicate_definition"
    tip = notes(saved)["worker_dependency"]
    assert "get_volume" in tip["diagnostic"]
    assert (
        "from OCP" in (tools.root / "unit.py").read_text().splitlines()[tip["line"] - 1]
    )
    changed = tools.execute(
        "edit_file",
        {
            "path": "unit.py",
            "old": "from OCP.Bnd import Bnd_Box",
            "new": "import math as _math",
        },
    )
    assert "modeling_notes" not in changed
    assert changed["preflight"]["code"] == "duplicate_definition"


@pytest.mark.parametrize(
    "body",
    [
        "import math as OCP",
        "import OCPkit",
        "print('import OCP')",
        "try:\n    import OCP\nexcept ImportError:\n    pass",
        "def optional():\n    import OCP",
    ],
)
def test_no_claim_for_optional_or_lookalike_imports(tools, body):
    assert not notes(save(tools, cell(body)))


def test_ocp_is_optional_on_host_and_switch_disables_advice(tools, monkeypatch):
    book = cell("import OCP as kernel")
    assert "worker_dependency" in notes(save(tools, book))
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    assert not notes(save(tools, book))
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "0")
    assert not notes(save(tools, cell(NEW + "\n" + ADD), book))


def test_detect_public_intermediate_even_if_not_returned(tools):
    saved = save(tools, cell(NEW + "\n" + ADD, returns="result"))
    tip = notes(saved)["ambiguous_assembly"]
    assert {item["name"] for item in tip["candidates"]} == {"stage", "result"}
    assert "same cell" in tip["diagnostic"]
    fixed = tools.execute(
        "edit_file", {"path": "unit.py", "old": ADD, "new": ADD + "\n    del stage"}
    )
    assert not notes(fixed)


def test_a_verifier_can_consume_the_only_final_result(tools):
    start, end = (
        cell(NEW, returns="stage"),
        cell(ADD, reads="stage", returns="result"),
    )
    assert not notes(save(tools, start, end))
    # The user's checks must survive. Move the check into the cell that produces
    # the final result or give the verified object one unread public alias.
    risk = save(tools, start, end, cell(CHECK, reads="result"))
    assert "ambiguous_assembly" in notes(risk)
    assert not notes(
        save(tools, start, cell(ADD + "\n" + CHECK, reads="stage", returns="result"))
    )
    assert not notes(
        save(
            tools,
            start,
            end,
            cell(CHECK + "\nverified = result", reads="result", returns="verified"),
        )
    )


def test_private_aliases_and_mutable_presentation_do_not_add_products(tools):
    compose = NEW.replace("stage", "_stage") + "\n" + ADD.replace("stage", "_stage")
    present = "preview = scad.set_inspection_motion(result, joints=[])"
    assert not notes(
        save(tools, cell(compose + "\n" + present), cell("print(preview)"))
    )
    assert not notes(save(tools, cell(NEW + "\n" + ADD.replace("result", "stage"))))
    assert not notes(
        save(
            tools,
            cell(NEW),
            cell(ADD).replace("@app.cell", "@app.cell(disabled=True)"),
        )
    )
    assert not notes(save(tools, cell("if x:\n    " + NEW + "\n    " + ADD)))


def test_runtime_error_still_reaches_the_model_with_repair_advice(monkeypatch):
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    detail = "ProductNotFoundError: a.py: several top-level values have the notebook id 'unit' and none is the only one no other cell reads: stage, result"
    result = notebook_error(detail)
    assert not result["ok"] and result["error"] == detail
    assert "same cell" in result["diagnostic"]
    dep = notebook_error("ModuleNotFoundError: No module named 'OCP'")
    assert "get_volume" in dep["diagnostic"]
    assert "diagnostic" not in notebook_error("ProductNotFoundError: no top-level Part")
    assert "diagnostic" not in notebook_error(
        "ModuleNotFoundError: No module named 'custom'"
    )


def test_no_matching_product_has_a_distinct_runtime_fix(monkeypatch):
    detail = "ProductNotFoundError: unit.py: no top-level Part or Assembly has the notebook id 'unit'"
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    result = notebook_error(detail)
    assert not result["ok"] and result["error"] == detail
    assert "scad.notebook_id()" in result["diagnostic"]
    assert "intermediate" not in result["diagnostic"]
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "0")
    assert notebook_error(detail) == {"ok": False, "error": detail}


def test_scene_diagnostic_preserves_checks_and_limits_scope(monkeypatch):
    from simplecadapi.editor.assembly_guidance import guidance

    error = "ProductSceneError: entity feature output does not resolve"
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    result = notebook_error(error)
    assert result["error"] == error and not result["ok"]
    assert "cut_rsolid" in result["diagnostic"]
    assert "get_area" in result["diagnostic"]
    assert "Keep required checks" in result["diagnostic"]
    assert "measure a cut" not in guidance(docker=True)
    assert "diagnostic" not in notebook_error("ProductSceneError: unknown graph")
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "0")
    assert notebook_error(error) == {"ok": False, "error": error}


def test_active_assembly_receives_one_plan_with_feedback_before_execution(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    client, thread = setup(tmp_path)
    client._agent_request = Mock(
        side_effect=[
            route("assembly-product-build"),
            reply(write(notebook_text(cell(NEW + "\n" + ADD)))),
            reply(text="not executed"),
        ]
    )
    send(client, thread, "创建一套参数化装配体并验证整机", "test")
    _, plan, feedback = [x.args[0] for x in client._agent_request.call_args_list]
    tips = _results(plan)[-1]["assembly_guidance"]
    assert "OCP" in tips and "component_only" in tips
    assert "16" in _results(plan)[-1]["assembly_progress"]
    assert "ambiguous_assembly" in notes(_results(feedback)[-1])
    assert "assembly_guidance" not in _results(feedback)[-1]


@pytest.mark.parametrize(
    "prompt,workflow",
    [
        ("只解释装配步骤，不修改文件", "assembly-product-build"),
        ("创建一个轴", "single-part-modeling"),
    ],
)
def test_no_extra_pacing_for_other_intents(tmp_path, monkeypatch, prompt, workflow):
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    client, thread = setup(tmp_path)
    client._agent_request = Mock(side_effect=[route(workflow), reply(text="ok")])
    send(client, thread, prompt, "info")
    latest = _results(client._agent_request.call_args_list[-1].args[0])[-1]
    assert "assembly_guidance" not in latest and "assembly_progress" not in latest


def test_a_batch_with_a_failed_part_still_requires_repair(tools):
    progress = AssemblyProgress("创建一套装配体", None, 32)
    progress.observe(3, "write_file", {}, {"written": "a.py"}, tools)
    for path, ok in [("a.py", False), ("b.py", True)]:
        progress.observe(
            4, "run_model", {"path": path, "component_only": True}, {"ok": ok}, tools
        )
    messages = [{"content": "{}"}]
    progress.prepare("assembly-product-build", 5, messages, [])
    assert "failing component" in messages[-1]["content"]
    progress.observe(
        5, "run_model", {"path": "a.py", "component_only": True}, {"ok": True}, tools
    )
    messages = [{"content": "{}"}]
    progress.prepare("assembly-product-build", 6, messages, [])
    assert "remaining part checks" in messages[-1]["content"]


def test_legacy_timing_and_advice_can_be_restored(tools, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "0")
    progress = AssemblyProgress("创建一套装配体", None, 32)
    assert progress.guidance("assembly-product-build") is None
    messages = [{"content": "{}"}]
    progress.prepare("assembly-product-build", 5, messages, [])
    assert "request 20." in messages[-1]["content"]
    assert "Save real source" not in messages[-1]["content"]


def test_experiment_requires_explicit_opt_in(tools, monkeypatch):
    monkeypatch.delenv("SCA_AGENT_ASSEMBLY_HINTS")
    progress = AssemblyProgress("创建一套装配体", None, 32)
    assert progress.guidance("assembly-product-build") is None
    assert not notes(save(tools, cell(NEW + "\n" + ADD), cell("import OCP")))


def test_auxiliary_assembly_with_another_id_is_not_a_candidate(tools):
    helper = NEW.replace("scad.notebook_id()", "'helper'")
    actual = NEW.replace("stage", "product")
    assert not notes(save(tools, cell(helper + "\n" + ADD + "\n" + actual)))


def test_motion_fallback_preserves_the_final_unread_output(tools):
    start = cell(NEW, returns="stage")
    end = cell(ADD, reads="stage", returns="result")
    motion = cell(
        "_view = scad.set_inspection_motion(result, joints=[])\n"
        "moving = _view if _view is not None else result",
        reads="result",
        returns="moving",
    )
    assert not notes(
        save(tools, start, end, motion, cell("final = moving", reads="moving"))
    )
    # An alias of one product must not hide a different public output.
    assert "ambiguous_assembly" in notes(save(tools, cell(NEW + "\n" + ADD), motion))


def test_reminder_reserves_the_final_reply_without_removing_tools(tools):
    progress = AssemblyProgress("创建一套装配体", None, 32)
    progress.observe(25, "write_file", {}, {"written": "unit.py"}, tools)
    messages = [{"content": "{}"}]
    available = [{"function": {"name": "run_model"}}]
    progress.prepare("assembly-product-build", 31, messages, available)
    assert "final reply" in messages[-1]["content"]
    assert "unverified" in messages[-1]["content"]
    assert len(available) == 1
    progress.observe(31, "run_model", {"path": "unit.py"}, {"ok": True}, tools)
    assert progress.prepare("assembly-product-build", 32, messages, available) is None


def test_unconstrained_solve_preserves_identity_even_with_an_unread_alias(tools):
    assert not notes(save(tools, cell(NEW + "\n" + SOLVE)))
    assembled = NEW + "\n" + ADD.replace("result", "stage") + "\nplaced = stage"
    solved = SOLVE.replace("stage", "placed")
    assert not notes(
        save(tools, cell(assembled, returns="placed"), cell(solved, reads="placed"))
    )


@pytest.mark.parametrize("inside_loop", [False, True])
def test_constraint_changes_solve_identity(tools, inside_loop):
    line = "stage = scad.add_fixed_constraint_rassembly(assembly=stage, **_mate)"
    if inside_loop:
        line = "for _mate in _mates:\n    " + line
    saved = save(tools, cell(NEW + "\n" + line + "\n" + SOLVE))
    assert "ambiguous_assembly" in notes(saved)


def test_constraints_on_a_different_chain_do_not_affect_identity(tools):
    side = NEW.replace("stage", "_side")
    add = "_side = scad.add_fixed_constraint_rassembly(assembly=_side, **_mate)"
    assert not notes(save(tools, cell(f"{NEW}\n{side}\n{add}\n{SOLVE}")))


@pytest.mark.parametrize(
    "args",
    [
        'connector_a="seat.axis", connector_b="shaft.axis"',
        'connector_a=ref, connector_b=("shaft","axis")',
        '("seat", "axis"), ref',
    ],
)
def test_connector_literals_get_an_actionable_note(tools, args):
    op = f"result = scad.add_fixed_constraint_rassembly(assembly, 'id', {args})"
    advice = notes(save(tools, cell(op)))["connector_ref"]
    assert "make_connector_ref_rconnectorref" in advice["diagnostic"]
    assert (
        "add_fixed_constraint_rassembly"
        in (tools.root / "unit.py").read_text().splitlines()[advice["line"] - 1]
    )


@pytest.mark.parametrize(
    "op",
    [
        "scad.add_fixed_constraint_rassembly(a, 'id', left, right)",
        "scad.add_fixed_constraint_rassembly(a, 'id', scad.ConnectorRef('a','b'), right)",
        "other.add_fixed_constraint_rassembly(a, 'id', 'a.b', 'c.d')",
        "scad.make_placement_rplacement((1,2,3))",
    ],
)
def test_connector_note_excludes_valid_and_unrelated_calls(tools, op):
    assert not notes(save(tools, cell("result = " + op)))


def test_connector_runtime_hint_is_opt_in(tools, monkeypatch):
    detail = "TypeError: connector_b must be a ConnectorRef"
    assert "make_connector_ref_rconnectorref" in notebook_error(detail)["diagnostic"]
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "0")
    assert "diagnostic" not in notebook_error(detail)
    op = "result = scad.add_fixed_constraint_rassembly(a, 'id', 'a.b', 'c.d')"
    assert not notes(save(tools, cell(op)))


@pytest.mark.parametrize(
    "expr", ["tuple(stage.component_ids)", "stage.grounded_component_ids()"]
)
def test_component_accessor_notes_follow_live_sdk(tools, expr):
    import simplecadapi as scad

    obj = scad.make_assembly_rassembly("unit")
    assert tuple(obj.component_ids()) == tuple(obj.grounded_component_ids) == ()
    note = notes(save(tools, cell(NEW + "\nids = " + expr)))["assembly_ids"]
    assert "component_ids()" in note["diagnostic"]
    assert "grounded_component_ids is a tuple" in note["diagnostic"]
    assert not notes(
        save(
            tools,
            cell(
                NEW
                + "\nids = tuple(stage.component_ids())\nfixed = stage.grounded_component_ids"
            ),
        )
    )


def test_invalid_revision_surfaces_on_write_without_rewriting(tools, monkeypatch):
    src = notebook_text(cell("value = 2"), table='id = "unit"\nrevision = 2')
    output = tools.execute("write_file", {"path": "unit.py", "content": src})
    issue = notes(output)["revision_invalid"]
    assert "revision = 2" in src.splitlines()[issue["line"] - 1]
    assert (tools.root / "unit.py").read_text(encoding="utf8") == src
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "0")
    assert not notes(tools.execute("write_file", {"path": "second.py", "content": src}))
