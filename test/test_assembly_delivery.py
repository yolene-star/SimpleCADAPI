"""End-of-turn behavior with a whole product and a separate dependency."""

import json
from unittest.mock import Mock

import pytest
import test_isolated_drafts as drafts
from industrial_cases import PROMPTS
from test_isolated_drafts import edit, fake_worker, write
from test_model_acceptance import outcome, reply, route
from test_model_worker import RUN, source
from test_plate_requirements import send

from simplecadapi.editor import model_worker
from tools.bench_suite import verify_snapshot

isolated = drafts.isolated
PART = ("run_model", {"path": "seat.py", "component_only": True})
ASSEMBLY = "assembly-product-build"


def assembly_worker(monkeypatch, *, dependency=True, **fields):
    def execute(root, path, targets):
        result, step = fake_worker(root, path, targets)
        report = json.loads(result.stdout.removeprefix("SCA_ACCEPTANCE "))
        if path.name == "panel.py":
            if dependency:
                report["sources"].append("seat.py")
            report.update(
                checks=[{"feature": "interference", "ok": True}],
                coverage={"status": "full", "unverified": []},
                placement={"has_motion": False},
                instances=5,
            )
            report.update(fields)
        result.stdout = "SCA_ACCEPTANCE " + json.dumps(report)
        return result, step + path.name.encode()

    monkeypatch.setattr(model_worker, "execute", execute)


def create():
    return reply(write(source()), write(source(), "seat.py"), RUN)


@pytest.mark.parametrize("at_limit", [False, True])
def test_verified_dependency_check_preserves_whole(
    isolated, tmp_path, monkeypatch, at_limit
):
    client, thread, history = isolated
    assembly_worker(monkeypatch)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            create(),
            reply(PART),
            reply(write("done", "docs/result.md")),
            reply(text="OK"),
        ]
    )
    if at_limit:
        client.remaining_attempts = lambda: 4 - client._agent_request.call_count
    evidence = outcome(send(client, thread, "新建装配体并检查干涉", "recheck"))
    assert evidence["status"] == "checked"
    assert bool(evidence.get("finished_at_limit")) == at_limit
    assert evidence["entry"] == "panel.py" and evidence["rechecked_components"] == [
        "seat.py"
    ]
    assert verify_snapshot(tmp_path, evidence)
    assert (
        (tmp_path / evidence["directory"] / evidence["step"])
        .read_bytes()
        .endswith(b"panel.py")
    )
    assert (history / "current").exists()


@pytest.mark.parametrize(
    "extra",
    [
        edit("10,20,5", "11,20,5"),
        ("run_model", {"path": "missing.py", "component_only": True}),
        ("run_model", {"path": "missing.py"}),
    ],
)
def test_recheck_cannot_clear_failure_or_edit(isolated, monkeypatch, extra):
    client, thread, history = isolated
    assembly_worker(monkeypatch)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            create(),
            reply(extra, PART),
            reply(text="OK"),
        ]
    )
    result = outcome(send(client, thread, "新建装配体并检查干涉", "dirty"))
    assert result["status"] == "failed" and "checkpoint" in result
    assert not (history / "current").exists()


def test_unrelated_component_is_not_a_dependency(isolated, monkeypatch, tmp_path):
    client, thread, history = isolated
    assembly_worker(monkeypatch, dependency=False)
    (tmp_path / "seat.py").write_text(source(), "utf8")
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source()), RUN),
            reply(PART),
            reply(text="OK"),
        ]
    )
    assert (
        outcome(send(client, thread, "新建装配体并检查干涉", "other"))["status"]
        == "failed"
    )
    assert not (history / "current").exists()


def complete_checks():
    return [
        {"feature": "instances", "ok": True, "actual": 5},
        {"feature": "seat.spacing_x", "ok": True, "actual": 160},
        {"feature": "interference", "ok": True, "actual": 0, "pair": ["shaft", "seat"]},
    ]


@pytest.mark.parametrize("enabled,expected", [("0", 5), ("1", 2), (None, 2)])
def test_local_summary_skips_only_post_acceptance_requests(
    isolated, monkeypatch, tmp_path, enabled, expected
):
    client, thread, _ = isolated
    if enabled is None:
        monkeypatch.delenv("SCA_AGENT_AUTO_DELIVERY", raising=False)
    else:
        monkeypatch.setenv("SCA_AGENT_AUTO_DELIVERY", enabled)
    assembly_worker(monkeypatch, checks=complete_checks())
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            create(),
            reply(PART),
            reply(write("done", "docs/result.md")),
            reply(text="OK"),
        ]
    )
    parts = send(client, thread, PROMPTS["ucp"][0], "finish")
    evidence = outcome(parts)
    assert client._agent_request.call_count == expected
    assert evidence["status"] == "checked" and verify_snapshot(tmp_path, evidence)
    assert evidence.get("auto_delivered", False) == (expected == 2)
    if expected == 2:
        assert "160 mm" in parts[0]["content"]["text"]
        assert "5 件" in parts[0]["content"]["text"]


@pytest.mark.parametrize(
    "fields,suffix",
    [
        ({"coverage": {"status": "partial", "unverified": ["孔位"]}}, ""),
        ({"coverage": {"status": "full", "unverified": ["轴线"]}}, ""),
        ({"placement": {"has_motion": True}}, ""),
        ({"placement": {"has_motion": False, "step_matches_static": False}}, ""),
        ({"checks": complete_checks()[:-1]}, ""),
        ({"checks": complete_checks()[1:]}, ""),
        ({}, "另外撰写设计报告。"),
        ({}, "再做一次运动预览。"),
    ],
)
def test_unresolved_requests_keep_model_control(isolated, monkeypatch, fields, suffix):
    client, thread, _ = isolated
    assembly_worker(monkeypatch, **{"checks": complete_checks(), **fields})
    client._agent_request = Mock(
        side_effect=[route(ASSEMBLY), create(), reply(text="OK")]
    )
    evidence = outcome(send(client, thread, PROMPTS["ucp"][0] + suffix, "partial"))
    assert client._agent_request.call_count == 3
    assert "auto_delivered" not in evidence


def test_finish_never_skips_tail_of_current_batch(isolated, monkeypatch):
    client, thread, history = isolated
    assembly_worker(monkeypatch, checks=complete_checks())
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(
                write(source()),
                write(source(), "seat.py"),
                RUN,
                edit("10,20,5", "12,20,5"),
            ),
            reply(text="OK"),
        ]
    )
    evidence = outcome(send(client, thread, PROMPTS["ucp"][0], "tail"))
    assert evidence["status"] == "failed" and not (history / "current").exists()
    assert client._agent_request.call_count == 3
