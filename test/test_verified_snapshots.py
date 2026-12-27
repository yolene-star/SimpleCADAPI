"""Snapshots of intermediate assemblies never replace a failed final result."""

import json
from unittest.mock import Mock

import pytest
import test_isolated_drafts as drafts
from test_isolated_drafts import LIST, READ, edit, fake_worker, write
from test_model_acceptance import outcome, reply, route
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
            route(),
            reply(write(source()), RUN),
            reply(text="Done"),
            route(),
            reply(
                READ,
                edit("10,20,5", "11,20,5"),
                RUN,
                edit("11,20,5", "12,20,5"),
                RUN,
                edit("12,20,5", "13,20,5"),
                ("run_model", {"path": "panel.py", "component_only": True}),
            ),
            *[reply(LIST)] * 30,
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
            route(),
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
            route(),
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


def _failed(client, thread):
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source()), RUN, edit("10,20,5", "13,20,5")),
            reply(text="Done"),
        ]
    )
    result = outcome(send(client, thread, "新建总高 5 mm 的支架", "start"))
    assert result["status"] == "failed"
    return result["checkpoint"]


@pytest.mark.parametrize("command", ["继续", "恢复已验证版本", "把宽度改为 12 mm"])
def test_restart_prefers_verified_version(isolated, tmp_path, command):
    client, thread, history = isolated
    saved = _failed(client, thread)
    client = client.for_workspace(tmp_path)
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(LIST, READ, edit("10,20,5", "12,20,5"), RUN),
            reply(text="Done"),
        ]
    )
    parts = send(client, thread, command, "resume")
    assert drafts.returned(parts, "list_files") == ["panel.py"]
    assert drafts.returned(parts, "read_file") == source()
    result = outcome(parts)
    assert result["resumed_from"]["revision"] == saved["revision"]
    assert result["status"] == "built"
    assert "12,20,5" in (tmp_path / result["directory"] / "panel.py").read_text()
    assert (tmp_path / saved["directory"] / "panel.py").read_text() == source()
    assert not (history / "checkpoint.json").exists()
    assert not (history / "draft.json").exists()


@pytest.mark.parametrize("damage", ["source", "step", "base", "manifest", "thread"])
def test_automatic_recovery_requires_an_intact_checkpoint(isolated, tmp_path, damage):
    client, thread, history = isolated
    saved = _failed(client, thread)
    folder = tmp_path / saved["directory"]
    pending = history / "checkpoint.json"
    if damage == "base":
        (tmp_path / "changed.py").write_text("x=1")
    elif damage == "thread":
        import hashlib

        thread = client.execute("create", {"title": "second"})["id"]
        other = history.parent / hashlib.sha256(thread.encode()).hexdigest()
        other.mkdir()
        (other / pending.name).write_bytes(pending.read_bytes())
    elif damage == "manifest":
        manifest = json.loads(pending.read_bytes())
        manifest["record"]["placement"] = {"static": {"bad": [1, 2, 3]}}
        pending.write_text(json.dumps(manifest))
    else:
        (folder / ("panel.py" if damage == "source" else saved["step"])).write_bytes(
            b"bad"
        )
    client._agent_request.reset_mock()
    assert "无法恢复" in send(client, thread, "继续", "bad")[0]["content"]["text"]
    client._agent_request.assert_not_called()
    assert not (history / "current").exists()


def test_plain_question_does_not_resume_and_explicit_draft_wins(isolated):
    client, thread, history = isolated
    _failed(client, thread)
    client._agent_request = Mock(
        side_effect=[reply(LIST), reply(text="说明"), reply(READ), reply(text="检查")]
    )
    question = send(client, thread, "如何修改总高？", "question")
    assert drafts.returned(question, "list_files") == []
    manual = send(client, thread, "恢复失败草稿", "manual")
    assert "13,20,5" in drafts.returned(manual, "read_file")
    client._agent_request.reset_mock()
    send(client, thread, "丢弃已验证版本", "dismiss")
    client._agent_request.assert_not_called()
    assert not (history / "checkpoint.json").exists()
    assert (history / "draft.json").exists()


def test_first_failure_continues_draft_without_claiming_a_measured_baseline(isolated):
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source())),
            reply(text="Done"),
            route(),
            reply(READ, edit("10,20,5", "12,20,5"), RUN),
            reply(text="Done"),
        ]
    )
    send(client, thread, "新建支架", "first")
    resumed = send(client, thread, "把支架宽度改为 12 mm", "second")
    assert drafts.returned(resumed, "read_file") == source()
    report = outcome(resumed)
    assert report["resumed_from"] == {"kind": "draft"}
    assert "placement" not in report and (history / "current").exists()


def test_retry_checks_motion_from_the_original_start_not_the_saved_end(
    isolated, monkeypatch
):
    client, thread, _ = isolated
    previous_positions = []

    def measure(root, path, targets):
        result, step = fake_worker(root, path, targets)
        if "placement_change" in targets:
            change = targets["placement_change"]
            previous_positions.append(change["previous"]["slide"][0])
            assert change["offsets"] == {"rail": 0, "slide": 40}
        x = 40 if previous_positions else 0
        record = json.loads(result.stdout.removeprefix("SCA_ACCEPTANCE "))
        record["placement"] = {
            "static": {
                "rail": [-100, 0, 0, 100, 1, 1, 200, 802],
                "slide": [x, 0, 1, x + 10, 2, 3, 40, 88],
            }
        }
        if "placement_change" in targets:
            record["placement"].update(
                static_match=True, step_matches_static=True, step_match=True
            )
            record["checks"] = [{"feature": "step_position", "ok": True}]
        result.stdout = "SCA_ACCEPTANCE " + json.dumps(record)
        return result, step

    monkeypatch.setattr(model_worker, "execute", measure)
    client._agent_request = Mock(
        side_effect=[
            route("assembly-product-build"),
            reply(write(source()), RUN),
            reply(text="Done"),
            route("assembly-product-build"),
            reply(READ, edit("10,20,5", "11,20,5"), RUN, edit("11,20,5", "13,20,5")),
            reply(text="Done"),
            route("assembly-product-build"),
            reply(RUN),
            reply(text="Done"),
        ]
    )
    send(client, thread, "新建导轨", "initial")
    send(client, thread, "导轨不动，滑块沿 +X 平移40 mm", "move")
    report = outcome(send(client, thread, "恢复已验证版本", "resume"))
    assert report["status"] == "checked" and previous_positions == [0, 0]


def test_verified_probe_stays_disposable_in_a_restored_draft(isolated, tmp_path):
    client, thread, _ = isolated
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(
                write(source(), "probe.py"),
                ("run_model", {"path": "probe.py", "component_only": True}),
                write(source()),
            ),
            reply(text="Done"),
            route(),
            reply(RUN),
            reply(text="Done"),
        ]
    )
    send(client, thread, "新建支架", "start")
    report = outcome(send(client, thread, "继续", "resume"))
    assert report["status"] == "built" and report["resumed_from"]["kind"] == "draft"
    assert set(model_worker.sources(tmp_path / report["directory"])) == {"panel.py"}


def test_another_project_supersedes_the_automatic_resume_target(isolated):
    client, thread, history = isolated
    _failed(client, thread)
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(source(), "different.py")),
            reply(text="Done"),
            reply(LIST),
            reply(text="OK"),
        ]
    )
    send(client, thread, "从头新建另一项目", "start2")
    assert not (history / "checkpoint.json").exists()
    parts = send(client, thread, "把宽度改到 20 mm", "resume")
    assert drafts.returned(parts, "list_files") == ["different.py"]
