"""Snapshots of intermediate assemblies never replace a failed final result."""

import json
from unittest.mock import Mock

import pytest
import test_isolated_drafts as drafts
from test_isolated_drafts import LIST, READ, edit, fake_worker, write
from test_model_acceptance import outcome, reply
from test_model_worker import RUN, source
from test_plate_requirements import send

from simplecadapi.editor import model_worker
from simplecadapi.editor.local_agent import source_revision
from simplecadapi.editor.physpace import CloudError
from tools.bench_suite import verify_snapshot

isolated = drafts.isolated


@pytest.fixture(autouse=True)
def worker(monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EFFICIENCY", "0")
    monkeypatch.setattr(model_worker, "execute", fake_worker)


def test_final_failure_keeps_newest_verified_build_and_separate_draft(
    isolated, tmp_path
):
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            reply(write(source()), RUN),
            reply(text="Done"),
            reply(
                READ,
                edit("10,20,5", "11,20,5"),
                RUN,
                edit("11,20,5", "12,20,5"),
                RUN,
                edit("12,20,5", "13,20,5"),
                ("run_model", {"path": "panel.py", "component_only": True}),
            ),
            *[reply(LIST)] * 31,
        ]
    )
    old = outcome(send(client, thread, "新建支架", "start"))
    failed = outcome(send(client, thread, "修改支架", "fail"))
    assert failed["status"] == "failed" and "32" in failed["reason"]
    assert "directory" not in failed and "step" not in failed
    assert verify_snapshot(tmp_path, old)
    assert (history / "current").read_text() == (tmp_path / old["directory"]).name
    saved = failed["checkpoint"]
    assert verify_snapshot(tmp_path, saved)
    folder = tmp_path / saved["directory"]
    assert source_revision(folder) == saved["revision"] == failed["revision"]
    assert "12,20,5" in (folder / "panel.py").read_text()
    assert len(list(folder.rglob("*.step"))) == 1
    assert (history / "draft.json").exists()
    assert not list(history.glob("tmp*"))


def test_interruption_saves_a_verified_copy_without_promotion(isolated, tmp_path):
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            reply(write(source()), RUN, edit("10,20,5", "12,20,5")),
            *[CloudError("INCOMPLETE_RESPONSE")] * 3,
        ]
    )
    with pytest.raises(CloudError, match="INCOMPLETE_RESPONSE"):
        send(client, thread, "新建支架", "interrupt")
    saved = json.loads((history / "checkpoint.json").read_bytes())["record"]
    assert verify_snapshot(tmp_path, saved)
    assert (tmp_path / saved["directory"] / "panel.py").read_text() == source()
    assert not (history / "current").exists()


def test_component_cannot_create_verified_copy(isolated):
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            reply(
                write(source()),
                ("run_model", {"path": "panel.py", "component_only": True}),
            ),
            reply(text="Done"),
        ]
    )
    failed = outcome(send(client, thread, "新建支架", "component"))
    assert "checkpoint" not in failed and "step" not in failed
    assert not (history / "checkpoint.json").exists()
