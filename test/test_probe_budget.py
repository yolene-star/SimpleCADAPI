"""Bound disposable trials without changing the model acceptance rules."""

from unittest.mock import Mock, patch

import pytest

from simplecadapi.editor.local_agent import LocalTools
from simplecadapi.editor.probe_budget import EXHAUSTED, ProbeBudget

ASSEMBLY = "assembly-product-build"
TRIAL = "scratch/fixture.py"


def write(budget, step, path=TRIAL, workflow=ASSEMBLY):
    return budget.execute(
        workflow, step, "write_file", {"path": path, "content": f"x = {step}"}
    )


def test_six_distinct_probe_requests_across_files_and_model_errors(tmp_path):
    tools = LocalTools(tmp_path)
    budget = ProbeBudget(tools)
    assert "6" in budget.guidance(ASSEMBLY)
    shared = {"ok": False, "error": "bad sketch"}
    for step in range(2, 8):
        result = write(budget, step)
        assert "written" in result
        assert "probe_budget" in result
        run = {"path": TRIAL, "component_only": True}
        # A batched write and run cost one request. Feedback must not leak into
        # the worker result (potentially shared with the component cache).
        with patch.object(tools, "execute", return_value=shared):
            feedback = budget.execute(ASSEMBLY, step, "run_model", run)
        assert feedback["error"] == shared["error"]
        assert "probe_budget" in feedback and "probe_budget" not in shared
    assert write(budget, 8, "scratch/new.py")["code"] == EXHAUSTED
    assert not (tmp_path / "scratch/new.py").exists()
    assert budget.execute(ASSEMBLY, 9, "run_model", run)["code"] == EXHAUSTED
    edit = {"path": TRIAL, "old": "7", "new": "9"}
    assert budget.execute(ASSEMBLY, 9, "edit_file", edit)["code"] == EXHAUSTED
    assert budget.execute(ASSEMBLY, 10, "read_file", {"path": TRIAL}) == "x = 7"
    assert "written" in write(budget, 11, "parts/seat.py")


def test_reserve_also_applies_after_many_read_only_requests(tmp_path):
    tools = LocalTools(tmp_path)
    budget = ProbeBudget(tools)
    result = write(budget, 20)
    assert result["probe_budget"].startswith("0 ")
    assert write(budget, 21)["code"] == EXHAUSTED
    assert write(budget, 32, "scratch/new.py")["code"] == EXHAUSTED
    assert "written" in write(ProbeBudget(tools), 2)
    assert write(ProbeBudget(tools, limit=24), 13)["code"] == EXHAUSTED


@pytest.mark.parametrize("workflow", [None, "single-part-modeling", "repair"])
def test_non_assembly_tools_are_unmodified(tmp_path, workflow):
    budget = ProbeBudget(LocalTools(tmp_path))
    assert budget.guidance(workflow) is None
    assert write(budget, 32, workflow=workflow).keys() == {"written"}


def test_delivery_and_preexisting_sources_are_not_disposable(tmp_path):
    tools = LocalTools(tmp_path)
    budget = ProbeBudget(tools)
    write(budget, 2)
    tools.scratch.unused([TRIAL])
    for path in ("scratch/owned.py", "probe.py"):
        (tmp_path / path).write_text("x = 1", encoding="utf-8")
        tools.execute("read_file", {"path": path})
        assert write(budget, 25, path).keys() == {"written"}
    assert write(budget, 30).keys() == {"written"}
    for path in ("parts/probe.py", "scratchpad/box.py", "scratch/notes.md"):
        assert write(budget, 31, path).keys() == {"written"}


def test_restored_probes_do_not_block_whole_model_or_regular_components(tmp_path):
    tools = LocalTools(tmp_path)
    budget = ProbeBudget(tools)
    tools.scratch.wrote(TRIAL, created=True)
    tools.scratch.wrote("probe.py", created=True)
    tools.scratch.run("probe.py", True)
    tools.execute = Mock(return_value={"ok": True})
    for path in (TRIAL, "probe.py"):
        trial = {"path": path, "component_only": True}
        assert budget.execute(ASSEMBLY, 32, "run_model", trial)["code"] == EXHAUSTED
        tools.execute.assert_not_called()
    for path, component in (
        (TRIAL, False),
        ("probe.py", False),
        ("parts/seat.py", True),
    ):
        args = {"path": path, "component_only": component}
        assert budget.execute(ASSEMBLY, 32, "run_model", args) == {"ok": True}
        tools.execute.assert_called_with("run_model", args)


def test_syntax_failure_does_not_mark_a_missing_file_as_temporary(tmp_path):
    tools = LocalTools(tmp_path)
    budget = ProbeBudget(tools)
    with pytest.raises(SyntaxError):
        budget.execute(ASSEMBLY, 9, "write_file", {"path": TRIAL, "content": "x = ]"})
    assert tools.scratch.is_trial(TRIAL, created=True)
    assert not tools.scratch.is_trial(TRIAL)
    assert not (tmp_path / TRIAL).exists()
