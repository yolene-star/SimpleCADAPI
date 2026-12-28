"""Solver feedback distinguishes conflicting and insufficient constraints."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import test_isolated_drafts as drafts
from test_isolated_drafts import write
from test_model_acceptance import outcome, reply, route
from test_model_worker import RUN, source
from test_plate_requirements import send

from simplecadapi.editor import model_worker
from simplecadapi.editor.local_agent import notebook_error

isolated = drafts.isolated
HEADER = "simplecadapi.errors.SimpleCADError: Operation: sketch_solve\n"
CONFLICT = (
    HEADER
    + """What happened: Sketch solve failed with status 'conflicting' (backend scad-native); the solver named 1 failing constraint(s): dx_d(distance_x(a, b = 7))
Measurements:
- constraint count: 10
- conflicting constraints: 1
- solver DOF at failure: 0
Evidence:
  symbols: a=point, b=point
"""
)


def under(dof, count, loose=0):
    return (
        HEADER
        + f"""What happened: Sketch solve succeeded geometrically but {dof} degrees of freedom remain; a fully constrained result was required
Measurements:
- remaining DOF: {dof}
- constraint count: {count}
- unconstrained entities: {loose}
Evidence:
  symbols: l_left=line, l_right=line
"""
    )


def test_conflict_is_not_underconstraint_or_zero_dof():
    result = notebook_error(CONFLICT)
    assert result["code"] == "sketch_conflict"
    assert result["sketch"]["conflicts"] == ["dx_d"]
    assert "remaining_dof" not in result["sketch"]
    assert "dx_d" in result["diagnostic"]
    assert result["error"] == CONFLICT


@pytest.mark.parametrize("dof,loose", [(2, 2), (1, 0)])
def test_solver_hints_keep_constraints(dof, loose):
    result = notebook_error(under(dof, 12, loose))
    assert result["code"] == "sketch_underconstrained"
    assert result["sketch"]["remaining_dof"] == dof
    assert result["sketch"]["unreferenced"] == loose
    assert ("l_left" in result["diagnostic"]) == bool(loose)
    assert "require_fully_constrained=True" in result["diagnostic"]


@pytest.mark.parametrize(
    "detail",
    [
        "remaining DOF: 4",
        HEADER + "unknown error",
        CONFLICT + HEADER + "unknown",
        under(2, 12).replace("remaining DOF: 2", "remaining DOF: 1"),
    ],
)
def test_unconfirmed_solver_error_is_preserved(detail):
    assert notebook_error(detail) == {"ok": False, "error": detail}


def test_repeat_failure_reaches_agent_and_final_evidence(isolated, monkeypatch):
    client, thread, _ = isolated
    errors = [under(2, 10, 2), under(2, 12)]
    monkeypatch.setattr(
        model_worker,
        "execute",
        Mock(
            side_effect=[
                (SimpleNamespace(returncode=1, stderr=s, stdout=""), None)
                for s in errors
            ]
        ),
    )
    client._agent_request = Mock(
        side_effect=[
            route("assembly-product-build"),
            reply(write(source()), RUN),
            reply(RUN),
            reply(text="OK"),
        ]
    )
    parts = send(client, thread, "新建装配体并检查干涉", "repeat")
    evidence = outcome(parts)
    assert evidence["status"] == "failed"
    assert evidence["failed_run"]["sketch"]["stalled"] is True
    assert "自由度" in parts[0]["content"]["text"]
    assert (
        "自由度" in client._agent_request.call_args.args[0]["messages"][-1]["content"]
    )
