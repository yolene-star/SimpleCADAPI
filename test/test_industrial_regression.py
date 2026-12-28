"""Offline BNF/UCP/HSR regression. See docs/industrial-regression.zh-CN.md."""

import os
from unittest.mock import Mock

import pytest
from industrial_cases import ALTERNATES, EDITS, PROMPTS, notebooks
from industrial_oracle import check_step
from test_model_acceptance import outcome, reply, route
from test_plate_requirements import send, setup

from simplecadapi.editor import task_trace
from simplecadapi.editor.flange_edits import flange_request
from simplecadapi.editor.model_acceptance import requirements
from simplecadapi.editor.plate_requirements import plate_request
from simplecadapi.versioning.geometry import check
from tools.bench_suite import verify_snapshot

# Enforce the measured failure, so a syntax, tool or Docker error cannot pass.
_DEFECTS = {
    "bnf": ("instances", 7, 8),
    "ucp": ("seat.spacing_x", 100, 160),
    "hsr": ("table.center_x", 10, 0),
}
_COUNTS = {"bnf": 8, "ucp": 5, "hsr": 23}
_FEATURES = {
    "bnf": {"nut.pcd", "nut.holes", "nut.bore"},
    "ucp": {"seat.spacing_x", "sleeve.bore", "sleeve.diameter"},
    "hsr": {"rail.spacing_y", "table.center_x", "table.holes"},
}
_ENTRY = {"path": "main.py"}


@pytest.mark.parametrize("case", PROMPTS)
def test_equivalent_wording_keeps_the_same_assembly_targets(case):
    initial, _ = PROMPTS[case]
    alternate = ALTERNATES[case]
    assert initial != alternate
    expected = requirements(initial)["assembly"]
    assert expected["instances"] == _COUNTS[case]
    assert expected["groups"]
    for prompt in (initial, alternate):
        assert plate_request([], prompt) is None
        assert flange_request([], prompt) is None
        targets = requirements(prompt)
        assert targets["interference"]
        assert "tolerance" not in targets
        assert targets["assembly"]["groups"] == expected["groups"]
        assert targets["assembly"]["instances"] == _COUNTS[case]


@pytest.fixture
def execution(monkeypatch):
    if os.environ.get("SCA_TEST_DOCKER") == "1":
        mode = "docker"
    elif os.environ.get("SCA_TEST_INDUSTRIAL") == "1":
        mode = "local"
    else:
        pytest.skip(
            "Set SCA_TEST_DOCKER=1 or SCA_TEST_INDUSTRIAL=1 for real CAD execution"
        )
    monkeypatch.setenv("SCA_AGENT_EXECUTION", mode)
    return mode


def _turn(client, thread, text, case, turn, *, faulty=False):
    if turn == 1:
        files = notebooks(case, faulty=faulty)
        calls = [
            ("write_file", {"path": path, "content": content})
            for path, content in files.items()
        ]
    else:
        old, new = EDITS[case]
        calls = [
            ("read_file", _ENTRY),
            ("edit_file", {**_ENTRY, "old": old, "new": new}),
        ]
    client._agent_request = Mock(
        side_effect=[
            route("assembly-product-build"),
            reply(*calls, ("run_model", _ENTRY)),
            reply(text="Done"),
        ]
    )
    logs = task_trace.directory(client.root)
    before = set(logs.glob("*.jsonl"))
    parts = send(client, thread, text, str(turn))
    automatic = (
        os.getenv("SCA_AGENT_EXECUTION") == "docker"
        and os.getenv("SCA_AGENT_AUTO_DELIVERY", "1") == "1"
        and case == "ucp" and turn == 1 and not faulty
    )
    assert client._agent_request.call_count == (2 if automatic else 3)
    assert outcome(parts).get("auto_delivered", False) == automatic
    # The chat's short tool preview can end mid-JSON. Use the actual run record.
    (log,) = set(logs.glob("*.jsonl")) - before
    (result,) = [
        event["result"]
        for event in task_trace.read(client.root, log.stem)
        if event.get("name") == "run_model"
    ]
    return result, outcome(parts)


@pytest.mark.parametrize("case", PROMPTS)
@pytest.mark.parametrize("wording", ["original", "alternate"])
def test_delivery_and_modification(tmp_path, execution, case, wording):
    client, thread = setup(tmp_path)
    prompts = PROMPTS[case] if wording == "original" else [ALTERNATES[case]]
    previous_revision = None
    for turn, text in enumerate(prompts, start=1):
        result, evidence = _turn(client, thread, text, case, turn)
        assert result["ok"] and not result["component_only"], result
        assert evidence["status"] == "checked"
        assert evidence["revision"] != previous_revision
        previous_revision = evidence["revision"]
        assert result["report"]["instances"] == _COUNTS[case]
        assert all(c["ok"] for c in evidence["checks"])
        features = {c["feature"] for c in evidence["checks"]}
        assert "interference" in features
        if turn == 1:
            assert "instances" in features
            assert _FEATURES[case].issubset(features)
        else:
            assert evidence["placement"]["static_match"]
            positions = {
                c["node"]
                for c in evidence["checks"]
                if c["feature"] == "static_position_error"
            }
            assert positions == set(result["report"]["nodes"])
        if execution == "docker":
            assert verify_snapshot(tmp_path, evidence)
            step = tmp_path / evidence["directory"] / evidence["step"]
        else:
            # Local mode opens the notebook instead of publishing a STEP.
            # Exercise the standard delivery path on the same authored files.
            output = tmp_path / f"export-{turn}"
            assert check(tmp_path / evidence["entry"], output)["step_valid"]
            step = output / "model.step"
        check_step(step, case, turn)


@pytest.mark.parametrize("case", PROMPTS)
def test_reject_non_interfering_wrong_geometry(tmp_path, execution, case):
    client, thread = setup(tmp_path)
    result, evidence = _turn(client, thread, PROMPTS[case][0], case, 1, faulty=True)
    assert not result["ok"] and result["error"] == "Geometry mismatch", result
    assert evidence["status"] == "failed"
    assert "step" not in evidence
    checks = [c for c in result["report"]["checks"] if c["feature"] == "interference"]
    assert checks and all(c["ok"] for c in checks)
    feature, actual, expected = _DEFECTS[case]
    assert any(
        c["feature"] == feature
        and c["actual"] == pytest.approx(actual)
        and c["expected"] == pytest.approx(expected)
        for c in result["failures"]
    ), result["failures"]


def test_fix_partially_blocked_slots(tmp_path, execution):
    client, thread = setup(tmp_path)
    files = notebooks("ucp")
    before = "bottom_face_center=(0, _y, -1)"
    wrong = "bottom_face_center=(0, _y, 0.5)"
    seat, = [key for key, code in files.items() if before in code]
    files[seat] = files[seat].replace(before, wrong)
    writes = [("write_file", {"path": k, "content": v}) for k, v in files.items()]
    client._agent_request = Mock(side_effect=[
        route("assembly-product-build"),
        reply(*writes, ("run_model", _ENTRY)),
        reply(("edit_file", {"path":seat, "old":wrong, "new":before}),
              ("run_model", _ENTRY)),
        reply(text="Done")
    ])
    evidence = outcome(send(client, thread, PROMPTS["ucp"][0], "repair"))
    log, = task_trace.directory(tmp_path).glob("*.jsonl")
    runs = [e["result"] for e in task_trace.read(tmp_path, log.stem)
            if e.get("name") == "run_model"]
    assert len(runs)==2 and not runs[0]["ok"] and runs[1]["ok"]
    assert any(c["feature"].startswith("seat.slot") and not c["ok"]
               for c in runs[0]["report"]["checks"])
    assert evidence["status"] == "checked"
    if execution == "docker":
        check_step(tmp_path / evidence["directory"] / evidence["step"], "ucp", 1)
