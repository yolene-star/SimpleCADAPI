"""Read-only regression against the archived, independently verified STEP."""

from pathlib import Path

import pytest
from industrial_cases import ALTERNATES, PROMPTS

from simplecadapi.editor.model_acceptance import requirements
from simplecadapi.editor.shaft_drawing import measure
from simplecadapi.versioning.geometry import _native, _solids

PROMPT = PROMPTS["ucp"][0]
STEPS = Path(__file__).resolve().parents[1] / "docs/evidence/infra/preflight"


def inspect(path, prompt):
    spec = requirements(prompt)["assembly"]
    checks = {}

    def check(key, actual, expected, tolerance=0, **detail):
        checks.setdefault(key, []).append(
            actual is not None and abs(actual - expected) <= tolerance
        )

    measure(
        _solids(_native.import_step(path, require_valid=True)._native_wrapped),
        spec,
        check,
    )
    return checks


@pytest.mark.parametrize("prompt", [PROMPT, ALTERNATES["ucp"]])
def test_archived_shafts(prompt):
    steps = list(STEPS.glob("ucp-*.step"))
    assert len(steps) >= 5
    for step in steps:
        checks = inspect(step, prompt)
        assert sum(map(len, checks.values())) == 19
        assert all(all(verdicts) for verdicts in checks.values())


@pytest.mark.parametrize(
    "old,new,feature",
    [
        ("Z=36.5", "Z=36.6", "seat.inner_axis_error"),
        ("实心轴半径12.4", "实心轴半径12.3", "shaft.outer_axis_error"),
        ("内半径12.5", "内半径12.6", "sleeve.inner_axis_error"),
        ("环座宽23", "环座宽22", "seat.outer_axis_error"),
        ("140×13", "140×12", "seat.volume_mm3"),
        ("±80", "±85", "seat.step_bounds"),
    ],
)
def test_wrong_drawing_cannot_pass(old, new, feature):
    checks = inspect(STEPS / "ucp-3-0.checkpoint.step", PROMPT.replace(old, new))
    assert not any(checks[feature])


@pytest.mark.parametrize(
    "prompt",
    [
        PROMPT + "另外增加润滑孔。",
        PROMPT + "轴线 Y=0、Z=37。",
        PROMPT.replace("共5件", "共6件"),
        PROMPT.replace("单位 mm", "单位 cm"),
        PROMPT.replace("环座宽23，", ""),
        PROMPT.replace("两端半圆", "两端方形"),
    ],
)
def test_partial_drawings_remain_partial(prompt):
    spec = requirements(prompt)["assembly"]
    assert "shaft_drawing" not in spec and "轴线" in spec["unverified"]


def test_timeout_then_resume_at_limit_in_docker(tmp_path, monkeypatch):
    import os
    from unittest.mock import Mock

    from industrial_cases import notebooks
    from industrial_oracle import check_step
    from test_isolated_drafts import LIST, write
    from test_model_acceptance import outcome, reply, route
    from test_plate_requirements import send, setup

    from simplecadapi.editor.response_stream import ResponseError
    from tools.bench_suite import verify_snapshot

    if os.getenv("SCA_TEST_DOCKER") != "1":
        pytest.skip("requires real Docker worker")
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    # Keep the scripted 32nd response to test the limit fallback.
    monkeypatch.setenv("SCA_AGENT_AUTO_DELIVERY", "0")
    client, thread = setup(tmp_path)
    select = route("assembly-product-build")
    client._agent_request = Mock(
        side_effect=[
            select,
            reply(write("# trial", "scratch/probe.py")),
            ResponseError("CONNECTION_TIMEOUT", None, "first_event"),
        ]
    )
    failed = outcome(send(client, thread, PROMPT, "initial"))
    assert failed["failed_run"]["phase"] == "first_event"
    assert client._agent_request.call_count == 3

    # The original four files are private. Exercise the same last two
    # responses using the shipped drawing and a different implementation.
    client._agent_request = Mock(
        side_effect=[
            select,
            reply(*(write(code, path) for path, code in notebooks("ucp").items())),
            *[reply(LIST)] * 28,
            reply(("run_model", {"path": "main.py", "interference": True})),
            reply(write("summary", "report.md")),
        ]
    )
    evidence = outcome(send(client, thread, "继续", "retry"))
    assert client._agent_request.call_count == 32
    assert evidence["resumed_from"]["kind"] == "draft"
    assert evidence["status"] == "checked" and evidence["finished_at_limit"]
    assert evidence["coverage"] == {"status": "full", "unverified": []}
    assert verify_snapshot(tmp_path, evidence)
    folder = tmp_path / evidence["directory"]
    assert not (folder / "scratch/probe.py").exists()
    check_step(folder / evidence["step"], "ucp", 1)


def test_drawing_is_parameterized_without_product_name():
    from industrial_cases import PREFIX, SUFFIX

    prompt = PROMPT.removeprefix(PREFIX).removesuffix(SUFFIX).split("。", 1)[1]
    prompt = "装配体。检查干涉。单位毫米。" + prompt
    prompt = prompt.replace("±80", "±95").replace("−130到130", "-165到145")
    prompt = prompt.replace("半径12.4", "半径11.5")
    spec = requirements(prompt)["assembly"]
    assert spec["shaft_drawing"]["radius"] == 11.5
    assert spec["shaft_drawing"]["length"] == 310
    assert spec["shaft_drawing"]["center"] == [-10, 0, 36.5]
    assert spec["groups"][0]["centers"]["x"] == [-95, 95]
