"""A five-turn provider replay with real geometry and isolated chat storage."""

from __future__ import annotations

import math
import os
from unittest.mock import Mock

import pytest
from test_model_acceptance import RUN, WRITE, outcome, reply, route
from test_plate_requirements import send, setup

from simplecadapi.editor.flange_edits import flange_request

INITIAL = "制作法兰，外径100 mm，总高30，厚度10，8×Ø11通孔，PCD 84.5，中心孔 Ø30"
READ = ("read_file", {"path": "custom.py"})
ORIGINAL = "bolt_holes = scad.cut_rsolid(center_bore, _tools)"
WITH_HOLE = (
    ORIGINAL
    + """
    _tool = scad.make_cylinder_rsolid(radius=2.,height=FLANGE_T+10.,bottom_face_center=(35.,14.,-5.))
    bolt_holes = scad.cut_rsolid(bolt_holes, _tool)"""
)


def edit(old, new):
    return ("edit_file", {"path": "custom.py", "old": old, "new": new})


def test_five_turns(tmp_path):
    client, thread = setup(tmp_path)
    turns = [
        (INITIAL, [WRITE]),
        (
            "厚度改为12毫米，保留其余尺寸",
            [READ, edit('"flange_t", 10.0', '"flange_t", 12.0')],
        ),
        ("在(35,14)增加直径4的通孔", [READ, edit(ORIGINAL, WITH_HOLE)]),
        ("删除刚才增加的通孔，其余不变", [READ, edit(WITH_HOLE, ORIGINAL)]),
        ("保持8孔，将分布圆修改为82毫米", [READ, edit("84.5,", "82.0,")]),
    ]
    volumes = []
    for i, (prompt, ops) in enumerate(turns, 1):
        client = client.for_workspace(tmp_path)
        client._agent_request = Mock(
            side_effect=[route(), reply(*ops, RUN), reply(text="Done")]
        )
        evidence = outcome(send(client, thread, prompt, str(i)))
        assert evidence["status"] == "checked", evidence
        checks = evidence["checks"]
        assert all(c["ok"] for c in checks)
        for key, expected, n in [
            ("count", 8, 1),
            ("bore", 30, 1),
            ("diameter", 100, 1),
            ("height", 30, 1),
            ("pcd", 82 if i == 5 else 84.5, 8),
            ("hole_diameter", 11, 8),
            ("flange_thickness", 10 if i == 1 else 12, 8),
        ]:
            assert [
                c["actual"] for c in checks if c["feature"] == key
            ] == pytest.approx([expected] * n)
        assert ("extra_hole" in evidence["flange"]) == (i == 3)
        if i > 1:
            assert len([c for c in checks if c["feature"] == "retained_position"]) == 8
        volumes.append(evidence["volume"])
    assert volumes[1] - volumes[2] == pytest.approx(48 * math.pi, abs=0.001)
    assert volumes[1] == pytest.approx(volumes[3], abs=0.001)
    assert volumes[3] == pytest.approx(volumes[4], abs=0.001)

    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(READ, edit('"bore_d", 30.0', '"bore_d", 34.0'), RUN),
            reply(text="Done"),
        ]
    )
    failed = outcome(send(client, thread, "保持原尺寸，只修改注释", "6"))
    assert failed["status"] == "failed"
    assert failed["failed_run"]["failures"][0]["feature"] == "bore"


def test_no_history():
    assert flange_request([], "厚度改为12毫米") is None
    assert flange_request([], INITIAL)["count"] == 8


def test_rotated_ring_rejected():
    from simplecadapi.editor.flange_edits import ring_checks

    evidence = []
    angles = [i * math.pi / 4 for i in range(8)]
    ring = [(41 * math.cos(a + 0.1), 41 * math.sin(a + 0.1), 11, True) for a in angles]
    ring_checks(
        None,
        ring,
        {"angles": angles, "pcd": 82},
        lambda key, actual, expected, **kw: evidence.append(actual),
        (0, 0),
    )
    assert len(evidence) == 8 and min(evidence) > 4


@pytest.mark.parametrize(
    "isolated",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                os.getenv("SCA_TEST_DOCKER") != "1", reason="requires Docker worker"
            ),
        ),
    ],
)
def test_benchmark_replay(tmp_path, monkeypatch, isolated):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker" if isolated else "local")
    from tools.bench_flange import run

    client, _ = setup(tmp_path / "workspace")
    operations = [
        [WRITE],
        [READ, edit('"flange_t", 10.0', '"flange_t", 12.0')],
        [READ, edit(ORIGINAL, WITH_HOLE)],
        [READ, edit(WITH_HOLE, ORIGINAL)],
        [READ, edit("84.5,", "82.0,")],
    ]
    client._agent_request = Mock(
        side_effect=[
            r
            for ops in operations
            for r in (route(), reply(*ops, RUN), reply(text="Done"))
        ]
    )
    summary = run(client, tmp_path, mode="scripted")
    assert all((tmp_path / f"v{i}" / "trace.json").is_file() for i in range(1, 6))
    assert summary["passed"] == 5, [r["errors"] for r in summary["turns"]]
    assert all(
        (tmp_path / f"v{i}" / "delivery" / "model.step").is_file() for i in range(1, 6)
    )


def test_failed_first_turn_keeps_user_dimensions(tmp_path):
    from tools.bench_flange import PROMPTS

    client, thread = setup(tmp_path)
    client._agent_request = Mock(side_effect=[reply(text="Done")])
    first = outcome(send(client, thread, PROMPTS[0], "first"))
    assert first["status"] == "failed" and "flange" not in first
    assert "angles" not in first["pending_flange"]
    rows = client.execute("messages", {"thread": thread})["items"]
    second = flange_request(rows, PROMPTS[1])
    assert second["diameter"] == 100 and second["flange_thickness"] == 12
    client._agent_request = Mock(side_effect=[reply(text="Done")])
    assert outcome(send(client, thread, PROMPTS[1], "second"))["status"] == "failed"
    rows = client.execute("messages", {"thread": thread})["items"]
    third = flange_request(rows, PROMPTS[2])
    assert third["extra_hole"] == [35, 14, 4]
    assert third["diameter"] == 100 and third["bore"] == 30 and third["count"] == 8
    assert third["flange_thickness"] == 12 and third["pcd"] == 84.5
    assert flange_request(rows, "创建齿轮，保持厚度") is None
