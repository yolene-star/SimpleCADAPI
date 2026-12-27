"""Closed-loop geometry and the isolated repair evidence contract."""

import json
import math
import os
from unittest.mock import Mock

import pytest
from test_model_acceptance import reply, route
from test_plate_requirements import setup

from tools.bench_linkage_poses import ANGLES, joint_centers, linkage, prepare
from tools.bench_repair import PROMPT, same_design, verify
from tools.bench_suite import run_task


@pytest.mark.parametrize("angle", ANGLES)
def test_closed_pose(angle):
    p = joint_centers(angle)
    for ends, spacing, _ in linkage.LINKS.values():
        assert math.dist(p[ends[0]], p[ends[1]]) == pytest.approx(spacing)
    assert math.degrees(math.atan2(p["b"][1], p["b"][0])) == pytest.approx(angle)
    assert p["c"][1] > 0


def test_repair_source_check(tmp_path):
    prepare(tmp_path / "base", None, legacy=True)
    assert not same_design(tmp_path / "base")
    prepare(tmp_path / "fixed", 0)
    assert same_design(tmp_path / "fixed")
    entry = tmp_path / "fixed" / "four_bar_linkage.py"
    expression = entry.read_text(encoding="utf8").replace(
        "LAYER_PITCH = 4.3",
        "AXIAL_CLEARANCE = 0.3\n    LAYER_PITCH = BAR_THICKNESS + AXIAL_CLEARANCE",
    )
    entry.write_bytes(expression.encode())
    assert same_design(tmp_path / "fixed")
    entry.write_bytes(
        expression.replace("AXIAL_CLEARANCE = 0.3", "AXIAL_CLEARANCE = 0.4").encode()
    )
    assert not same_design(tmp_path / "fixed")
    entry.write_bytes(expression.encode())
    (tmp_path / "fixed" / "extra.py").write_text("raise RuntimeError()")
    assert not same_design(tmp_path / "fixed")


@pytest.mark.skipif(
    os.getenv("SCA_TEST_DOCKER") != "1", reason="requires Docker worker"
)
def test_scripted_isolated_repair(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    root = tmp_path / "workspace"
    prepare(root, None, legacy=True)
    client, _ = setup(root)
    entry = {"path": "four_bar_linkage.py"}
    run = ("run_model", entry)
    client._agent_request = Mock(
        side_effect=[
            route("assembly-product-build"),
            reply(("read_file", entry), run),
            reply(
                (
                    "edit_file",
                    dict(entry, old="LAYER_PITCH = 0.0", new="LAYER_PITCH = 4.3"),
                ),
                run,
            ),
            reply(text="Done"),
        ]
    )
    (row,) = run_task(client, tmp_path, "linkage", prompts=(PROMPT,))
    events = json.loads((tmp_path / "v1/trace.json").read_text(encoding="utf8"))[
        "events"
    ]
    assert verify(tmp_path, row, events)
    assert not verify(tmp_path, row, [])
    assert not same_design(root)


def test_archived_positions_and_contacts():
    from tools.bench_linkage_poses import check_pose

    evidence = linkage.ROOT / "docs/evidence/linkage/poses.json"
    results = json.loads(evidence.read_text(encoding="utf8"))
    assert set(results) == {"coplanar", *map(str, ANGLES)}
    collisions = [
        c for c in results["coplanar"]["interference"] if c["relation"] == "overlap"
    ]
    assert len(collisions) == 14
    for angle in ANGLES:
        data = results[str(angle)]
        check_pose(data, angle)
        assert data["layer_gap"] == 0.3
        for name, (_, spacing, _) in linkage.LINKS.items():
            link = data["links"][name]
            assert link["spacing"] == spacing
            assert len(link["ends"]) == 2
            for end in link["ends"].values():
                assert end["axis_error"] == 0 and end["radial_gap"] == 0.05
    sample = results["0"]
    next(c for c in sample["interference"] if c["relation"] == "contact")[
        "relation"
    ] = "clear"
    with pytest.raises(ValueError, match="contacts"):
        check_pose(sample, 0)
