"""Only disposable trials can be absent from the published CAD source set."""

from unittest.mock import Mock

import pytest
from test_isolated_drafts import fake_worker, write
from test_model_acceptance import outcome, reply, route
from test_model_worker import RUN, source
from test_plate_requirements import send, setup

from simplecadapi.editor import model_worker
from simplecadapi.editor.local_agent import LocalTools, source_revision
from simplecadapi.editor.scratch import Scratch


def test_probe_is_tied_to_a_component_run_and_the_tested_edit():
    files = Scratch()
    files.wrote("probe.py", created=True)
    assert not files.unused(["main.py"])
    files.run("probe.py", True)
    assert files.unused(["main.py"]) == {"probe.py"}
    files.wrote("probe.py", created=False)
    assert not files.unused(["main.py"])
    files.run("probe.py", True)
    files.run("probe.py", False)
    assert not files.unused(["main.py"])


@pytest.mark.parametrize("name", ["probe.py", "scratch/fixture.py"])
def test_assembly_dependencies_are_retained(name):
    files = Scratch()
    files.wrote(name, created=True)
    files.run(name, True)
    assert not files.unused(["main.py", name])
    files.run(name, True)
    assert not files.unused(["main.py"])


@pytest.mark.parametrize(
    "name,created",
    [
        ("probe.py", False),
        ("scratch/owned.py", False),
        ("parts/probe.py", True),
        ("parts/seat.py", True),
        ("scratchpad/box.py", True),
    ],
)
def test_existing_and_formal_files_remain_required(name, created):
    files = Scratch()
    files.wrote(name, created=created)
    files.run(name, True)
    assert not files.unused(["main.py"])


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    monkeypatch.setenv("SCA_AGENT_EFFICIENCY", "0")
    monkeypatch.setattr(model_worker, "execute", fake_worker)


def test_isolated_delivery_excludes_trials_but_preserves_revision(worker, tmp_path):
    client, thread = setup(tmp_path)
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(
                write(source(), "probe.py"),
                ("run_model", {"path": "probe.py", "component_only": True}),
                write("x = 1", "scratch/hole.py"),
                write(source()),
                RUN,
            ),
            reply(text="Done"),
        ]
    )
    accepted = outcome(send(client, thread, "新建支架", "trial"))
    assert accepted["status"] == "built", accepted
    folder = tmp_path / accepted["directory"]
    assert list(model_worker.sources(folder)) == ["panel.py"]
    assert accepted["revision"] == source_revision(folder)
    assert (folder / accepted["step"]).is_file()


def test_ignored_trial_does_not_hide_an_unreferenced_part(worker, tmp_path):
    tools = LocalTools(tmp_path)
    for name in ("scratch/trial.py", "parts/pin.py", "panel.py"):
        tools.execute(*write(source(), name))
    result = tools.execute(*RUN)
    assert not result["ok"]
    assert result["missing"] == ["parts/pin.py"]


def test_clean_build_rejects_unreported_dependency(worker, tmp_path, monkeypatch):
    def depends_on_trial(root, path, targets):
        result, step = fake_worker(root, path, targets)
        if not (root / "scratch/trial.py").is_file():
            result.returncode = 1
            result.stderr = "Missing required helper"
            return result, None
        return result, step

    monkeypatch.setattr(model_worker, "execute", depends_on_trial)
    tools = LocalTools(tmp_path)
    tools.execute(*write("x = 1", "scratch/trial.py"))
    tools.execute(*write(source()))
    result = tools.execute(*RUN)
    assert not result["ok"]
    assert "Missing required helper" in result["error"]
    assert not list(tmp_path.rglob("*.step"))
    assert (tmp_path / "scratch/trial.py").is_file()
