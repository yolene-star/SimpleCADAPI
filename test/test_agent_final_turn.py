"""Regression tests for the last provider response in an isolated assembly task."""

import json
from unittest.mock import Mock

import pytest
import test_isolated_drafts as drafts
from industrial_cases import PROMPTS
from test_isolated_drafts import LIST, edit, fake_worker, write
from test_model_acceptance import outcome, reply, route
from test_model_worker import RUN, source
from test_plate_requirements import send

from simplecadapi.editor import model_worker
from tools.bench_suite import verify_snapshot

isolated = drafts.isolated
ASSEMBLY = "assembly-product-build"


def _worker(monkeypatch, **fields):
    def execute(root, path, targets):
        result, step = fake_worker(root, path, targets)
        report = json.loads(result.stdout.removeprefix("SCA_ACCEPTANCE "))
        report["checks"] = [{"feature": "interference", "ok": True}]
        report.update(fields)
        result.stdout = "SCA_ACCEPTANCE " + json.dumps(report)
        return result, step

    worker = Mock(side_effect=execute)
    monkeypatch.setattr(model_worker, "execute", worker)
    return worker


def _finish(isolated, final, prompt="新建装配体并检查干涉"):
    client, thread, _ = isolated
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source())),
            *[reply(LIST)] * 29,
            final,
        ]
    )
    parts = send(client, thread, prompt, "last")
    assert client._agent_request.call_count == 32
    return outcome(parts)


def test_last_whole_run_publishes_exact_snapshot(isolated, monkeypatch, tmp_path):
    _worker(monkeypatch)
    result = _finish(isolated, reply(RUN))
    assert result["status"] == "checked" and result["finished_at_limit"]
    assert verify_snapshot(tmp_path, result)
    history = isolated[2]
    assert history / (history / "current").read_text() == tmp_path / result["directory"]
    assert not (history / "checkpoint.json").exists()


@pytest.mark.parametrize(
    "last,fields",
    [
        (reply(RUN, edit("10,20,5", "11,20,5")), {}),
        (reply(RUN, LIST), {}),
        (reply(RUN, ("run_model", {"path": "panel.py", "component_only": True})), {}),
        (reply(RUN), {"checks": []}),
        (
            reply(RUN),
            {
                "checks": [
                    {"feature": "interference", "ok": False, "actual": 3, "expected": 0}
                ]
            },
        ),
        (reply(RUN), {"coverage": {"status": "partial", "unverified": ["孔位"]}}),
    ],
)
def test_no_automatic_promotion_of_incomplete_work(isolated, monkeypatch, last, fields):
    _worker(monkeypatch, **fields)
    result = _finish(isolated, last)
    assert result["status"] == "failed" and "32" in result["reason"]
    assert "step" not in result and not (isolated[2] / "current").exists()


def test_last_collision_check_cannot_certify_unknown_move(isolated, monkeypatch):
    _worker(monkeypatch)
    result = _finish(isolated, reply(RUN), "滑块沿 +X 平移40 mm，导出末态 STEP")
    assert result["status"] == "failed" and "step" not in result
    assert "checkpoint" not in result
    assert result["failed_run"]["code"] == "UNVERIFIED_POSITION"


def test_late_trial_blocked_while_real_part_and_assembly_can_run(isolated, monkeypatch):
    client, thread, _ = isolated
    worker = _worker(monkeypatch)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            *[reply(LIST)] * 27,
            reply(write(source(), "scratch/trial.py")),
            reply(
                write(source()),
                ("run_model", {"path": "panel.py", "component_only": True}),
            ),
            reply(RUN),
            reply(text="Done"),
        ]
    )
    parts = send(client, thread, "新建装配体", "probes")
    assert drafts.returned(parts, "write_file")["code"] == "PROBE_BUDGET_EXHAUSTED"
    assert worker.call_count == 2
    assert outcome(parts)["status"] == "checked"


@pytest.mark.parametrize("explicit", [False, True])
def test_retry_of_unchanged_draft_keeps_the_move(isolated, monkeypatch, explicit):
    worker = _worker(monkeypatch)
    client, thread, history = isolated
    initial, move = PROMPTS["hsr"]
    if explicit:
        move = "恢复失败草稿，" + move
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source())),
            reply(text="Done"),
            route(ASSEMBLY),
            reply(RUN),
            reply(text="Done"),
            route(ASSEMBLY),
            reply(RUN),
            reply(text="Done"),
        ]
    )
    send(client, thread, initial, "draft")
    for i, prompt in enumerate((move, "继续")):
        result = outcome(send(client, thread, prompt, f"edit-{i}"))
        assert result["failed_run"]["code"] == "UNVERIFIED_POSITION"
        assert "checkpoint" not in result and not (history / "current").exists()
        targets = worker.call_args.args[2]
        assert "assembly" not in targets  # Original centers are no longer the goal.
        drawing = targets["placement_change"]["drawing"]
        assert sorted(t["offset"] for t in drawing) == [0] * 2 + [40] * 21


def test_adjacent_failed_plan_supplies_drawing_but_never_crosses_new_task(
    isolated, monkeypatch
):
    worker = _worker(monkeypatch)
    client, thread, history = isolated
    initial, move = PROMPTS["bnf"]
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write("# 计划", "BUILD_PLAN.md")),
            *[reply(LIST)] * 30,
            route(ASSEMBLY),
            reply(write(source()), RUN),
            reply(text="Done"),
            route(ASSEMBLY),
            reply(write(source()), RUN),
            reply(text="Done"),
        ]
    )
    assert outcome(send(client, thread, initial, "plan"))["status"] == "failed"
    assert not (history / "draft.json").exists()
    send(client, thread, move, "edit")
    assert len(worker.call_args.args[2]["placement_change"]["drawing"]) == 8
    send(client, thread, "另建一个模型。" + move, "new")
    assert "placement_change" not in worker.call_args.args[2]


@pytest.mark.parametrize("step,left,want", [
    (1, None, 32), (1, 31, 31), (31, 1, 1), (32, 8, 1), (3, 0, 0)
])
def test_effective_budget(step, left, want):
    from simplecadapi.editor.local_agent import remaining_requests
    assert remaining_requests(step, left) == want


@pytest.mark.parametrize("count", [0, 1, 31])
def test_external_limit(isolated, monkeypatch, count):
    client, thread, history = isolated
    _worker(monkeypatch)
    client._agent_request = Mock(side_effect=[
        route(ASSEMBLY), reply(write(source())), *[reply(LIST)] * 28, reply(RUN),
    ])
    client.remaining_attempts = lambda: count - client._agent_request.call_count
    parts = send(client, thread, "新建装配体", "limited")
    assert client._agent_request.call_count == count
    result = outcome(parts)
    if count == 31:
        assert result["finished_at_limit"] and result["status"] == "checked"
        assert "1 request left" in str(client._agent_request.call_args)
    else:
        assert result["status"] == "failed"
        assert not (history / "current").exists()


def test_retry_debits_last_attempt(isolated, monkeypatch):
    from simplecadapi.editor.physpace import CloudError

    client, thread, _ = isolated
    _worker(monkeypatch)
    client._agent_request = Mock(side_effect=[
        route(ASSEMBLY), reply(write(source())), CloudError("INCOMPLETE_RESPONSE"), reply(RUN)
    ])
    client.remaining_attempts = lambda: 4 - client._agent_request.call_count
    result = outcome(send(client, thread, "新建装配体", "retry"))
    assert result["finished_at_limit"]
    assert client._agent_request.call_count == 4
    assert "1 request left" in str(client._agent_request.call_args)


def test_retry_cannot_overrun_and_promote(isolated, monkeypatch):
    from simplecadapi.editor.physpace import CloudError

    client, thread, history = isolated
    _worker(monkeypatch)
    client._agent_request = Mock(side_effect=[
        route(ASSEMBLY), reply(write(source())), reply(RUN), CloudError("INCOMPLETE_RESPONSE")
    ])
    client.remaining_attempts = lambda: 4 - client._agent_request.call_count
    result = outcome(send(client, thread, "新建装配体", "exhausted"))
    assert client._agent_request.call_count == 4
    assert result["status"] == "failed" and not (history / "current").exists()
    assert "delivery_guidance" in str(client._agent_request.call_args)


def test_final_report_leaves_whole_run_intact(isolated, monkeypatch):
    _worker(monkeypatch)
    result = _finish(isolated, reply(RUN, write("summary", "report.md")))
    assert result["status"] == "checked" and result["finished_at_limit"]


def test_timeout_preserves_draft_and_original_drawing_without_retry(
    isolated, monkeypatch
):
    from simplecadapi.editor.response_stream import ResponseError

    client, thread, history = isolated
    worker = _worker(monkeypatch)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source())),
            ResponseError("CONNECTION_TIMEOUT", None),
            route(ASSEMBLY),
            reply(RUN),
            reply(text="Done"),
        ]
    )
    first = outcome(send(client, thread, PROMPTS["ucp"][0], "initial"))
    assert (
        first["status"] == "failed"
        and first["failed_run"]["code"] == "CONNECTION_TIMEOUT"
    )
    assert client._agent_request.call_count == 3
    assert (history / "draft.json").exists() and not (history / "current").exists()
    second = outcome(send(client, thread, "继续", "retry"))
    assert second["resumed_from"]["kind"] == "draft"
    assert worker.call_args.args[2]["assembly"]["instances"] == 5
    assert "shaft_drawing" in worker.call_args.args[2]["assembly"]


@pytest.mark.parametrize(
    "last",
    [
        reply(RUN, edit("10,20,5", "11,20,5"), write("summary", "report.md")),
        reply(
            RUN,
            ("run_model", {"path": "panel.py", "component_only": True}),
            write("summary", "report.md"),
        ),
    ],
)
def test_notes_cannot_hide_stale_or_component_run(isolated, monkeypatch, last):
    _worker(monkeypatch)
    result = _finish(isolated, last)
    assert result["status"] == "failed" and "step" not in result


def test_timeout_after_success_keeps_checkpoint_only(isolated, monkeypatch):
    from simplecadapi.editor.response_stream import ResponseError

    client, thread, history = isolated
    _worker(monkeypatch)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source()), RUN),
            ResponseError("CONNECTION_TIMEOUT", None, "stream"),
        ]
    )
    result = outcome(send(client, thread, "新建装配体", "timeout"))
    assert result["status"] == "failed" and "checkpoint" in result
    assert not (history / "current").exists()
    assert client._agent_request.call_count == 3
