"""Regression cases for #12 and #13. Only the provider replies are scripted."""

import json
import math
from pathlib import Path
from unittest.mock import Mock

import pytest

import simplecadapi as scad
from simplecadapi.editor.direct_chat import DirectChat
from simplecadapi.editor.model_acceptance import measure, requirements

PROMPT = "制作法兰盘，外径100，总高30，8×Ø11通孔，PCD 84.5，中心孔 Ø30"
SOURCE = (
    Path(__file__).parents[1] / "examples/flange_plate/flange_plate.py"
).read_text(encoding="utf8")
WRITE = ("write_file", {"path": "custom.py", "content": SOURCE})
RUN = ("run_model", {"path": "custom.py"})


def reply(*calls, text=""):
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": text,
                    "tool_calls": [
                        {
                            "id": str(i),
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                        for i, (name, args) in enumerate(calls)
                    ],
                }
            }
        ]
    }


def route(workflow="single-part-modeling"):
    return reply(("read_skill", {"workflow": workflow}))


def conversation(root, prompt, *responses):
    client = DirectChat(root, "https://example.com/v1", "fixture", "fixture")
    thread = client.execute("create", {"title": "flange"})["id"]
    client._agent_request = Mock(side_effect=responses)
    body = {
        "thread": thread,
        "client_message_id": "a",
        "text": prompt,
        "agent_mode": True,
    }
    chunks = list(client.stream(body))
    saved = client.execute("messages", body)["items"][-1]["parts"]
    assert saved == chunks[-1]["items"][-1]["parts"]
    assert saved[0]["content"]["text"] == "".join(c.get("text", "") for c in chunks)
    return saved


def outcome(parts):
    assert parts[-1]["content"]["name"] == "model_acceptance"
    return json.loads(parts[-1]["content"]["text"])


def test_plain_question(tmp_path):
    parts = conversation(tmp_path, "如何测外径100的法兰？", reply(text="用卡尺"))
    assert len(parts) == 1 and "用卡尺" in parts[0]["content"]["text"]


def test_write_only_never_claims_success(tmp_path):
    parts = conversation(
        tmp_path, PROMPT, route(), reply(WRITE, text="Done"), reply(text="Done")
    )
    assert outcome(parts)["status"] == "failed"
    assert "Done" not in parts[0]["content"]["text"]


def test_failed_run(tmp_path):
    broken = (
        "write_file",
        {"path": "custom.py", "content": SOURCE.replace("84.5,", "120.0,")},
    )
    parts = conversation(
        tmp_path, PROMPT, route(), reply(broken, RUN), reply(text="Done")
    )
    assert outcome(parts)["status"] == "failed"
    assert parts[-2]["state"] == "failed"
    assert "Done" not in parts[0]["content"]["text"]


def test_user_target_cannot_be_dropped(tmp_path):
    parts = conversation(
        tmp_path,
        "Make a flange 200 mm diameter",
        route(),
        reply(WRITE, ("run_model", {"path": "custom.py", "checks": []})),
        reply(text="Done"),
    )
    assert outcome(parts)["status"] == "failed"
    failure = json.loads(parts[-2]["content"]["text"])["failures"][0]
    assert failure["actual"] == pytest.approx(100)
    assert failure["expected"] == 200
    assert "Done" not in parts[0]["content"]["text"]


def test_real_measurements_after_repair(tmp_path):
    wrong = (
        "write_file",
        {"path": "custom.py", "content": SOURCE.replace("84.5,", "82.0,")},
    )
    fix = ("edit_file", {"path": "custom.py", "old": "82.0,", "new": "84.5,"})
    parts = conversation(
        tmp_path,
        PROMPT,
        route(),
        reply(wrong, RUN),
        reply(fix, RUN),
        reply(text="Done"),
    )
    assert [p["state"] for p in parts[1:] if p["content"]["name"] == "run_model"] == [
        "failed",
        "completed",
    ]
    report = outcome(parts)
    assert report["status"] == "checked"
    assert report["entry"] == "custom.py"
    assert all(c["ok"] for c in report["checks"])
    assert {c["feature"] for c in report["checks"]} >= {
        "diameter",
        "height",
        "bore",
        "count",
        "hole_diameter",
        "pcd",
    }


def test_edit_after_run_and_limit(tmp_path):
    change = ("edit_file", {"path": "custom.py", "old": "84.5,", "new": "82.0,"})
    parts = conversation(
        tmp_path,
        PROMPT,
        route(),
        reply(WRITE, RUN, change),
        *[reply(("list_files", {}))] * 30,
    )
    result = outcome(parts)
    assert result["status"] == "failed" and "32" in result["reason"]
    assert result["revision"] and result["entry"] == "custom.py"


def test_numeric_targets():
    assert requirements(PROMPT) == {
        "diameter": 100,
        "height": 30,
        "count": 8,
        "hole_diameter": 11,
        "pcd": 84.5,
        "bore": 30,
    }
    assert requirements("外径 10 cm ±0.05 mm") == {"diameter": 100, "tolerance": 0.05}
    assert requirements("外径100，外径200") == {"diameter": None}


@pytest.mark.parametrize(
    "defect,feature",
    [
        ("offset", "pcd"),
        ("missing", "count"),
        ("blind", "through"),
        ("angle", "pitch_error"),
    ],
)
def test_same_envelope_different_holes(defect, feature):
    def cylinder(r, x=0, y=0, z=0):
        return scad.make_cylinder_rsolid(
            radius=r, height=10, bottom_face_center=(x, y, z), axis=(0, 0, 1)
        )

    body = cylinder(50)
    for i in range(8):
        if i == 0 and defect == "missing":
            continue
        angle = i * math.pi / 4 + (0.03 if i == 0 and defect == "angle" else 0)
        r = 41 if i == 0 and defect == "offset" else 42.25
        z = 1 if i == 0 and defect == "blind" else 0
        body = scad.cut_rsolid(
            body, cylinder(5.5, r * math.cos(angle), r * math.sin(angle), z)
        )
    product = scad.make_part_rpart("plate", body)
    results = measure(product, body._bounds(), requirements("外径100，8×Ø11，PCD 84.5"))
    assert any(c["feature"] == "diameter" and c["ok"] for c in results)
    assert any(c["feature"] == feature and not c["ok"] for c in results)


def test_component_run_cannot_certify_task(tmp_path):
    parts = conversation(
        tmp_path,
        "制作外径200的法兰",
        route(),
        reply(WRITE, ("run_model", {"path": "custom.py", "component_only": True})),
        reply(text="Done"),
    )
    assert parts[-2]["state"] == "completed"
    assert outcome(parts)["status"] == "failed"
    assert "子零件" in parts[0]["content"]["text"]


def test_wrong_entry_cannot_certify_edit(tmp_path):
    (tmp_path / "unrelated.py").write_text(SOURCE, encoding="utf8")
    parts = conversation(
        tmp_path,
        PROMPT,
        route(),
        reply(WRITE, ("run_model", {"path": "unrelated.py"})),
        reply(text="Done"),
    )
    assert outcome(parts)["status"] == "failed"
    assert "未覆盖" in parts[0]["content"]["text"]


def test_external_edit_invalidates_result(tmp_path):
    from simplecadapi.editor.local_agent import (
        LocalTools,
        ModelOutcome,
        source_revision,
    )

    path = tmp_path / "part.py"
    path.write_text("x=1")
    state = ModelOutcome()
    state.record(
        "run_model",
        {},
        {
            "ok": True,
            "revision": source_revision(tmp_path),
            "component_only": False,
            "path": "part.py",
            "report": {"sources": ["part.py"], "checks": []},
        },
    )
    path.write_text("x=2")
    events = list(state.finish(LocalTools(tmp_path), "Done"))
    assert json.loads(events[0]["tool"])["state"] == "failed"
    assert "Done" not in events[-1]["text"]


@pytest.mark.parametrize(
    ("offset", "relation", "volume"),
    [(9, "overlap", 100), (10, "contact", 0), (11, "clear", 0)],
)
def test_static_placement(offset, relation, volume):
    from simplecadapi.editor.model_acceptance import interference
    from simplecadapi.scene.preview import compile_preview
    from simplecadapi.versioning.geometry import inspect_product

    cube = scad.make_part_rpart("cube", scad.make_box_rsolid(10, 10, 10))
    product = scad.make_assembly_rassembly("pair")
    product = scad.add_component_rassembly(
        product, cube, "fixed", scad.identity_placement_rplacement()
    )
    product = scad.ground_component_rassembly(product, "fixed")
    product = scad.add_component_rassembly(
        product, cube, "moving", scad.make_placement_rplacement((offset, 0, 0))
    )
    scene = compile_preview(product)
    (result,) = interference(scene, inspect_product(product, scene)["parts"])
    assert result["relation"] == relation
    assert result["actual"] == pytest.approx(volume)
    assert result["ok"] == (volume == 0)


def test_four_bar_rest_pose(tmp_path):
    from shutil import copy

    from simplecadapi.editor.local_agent import LocalTools

    folder = Path(__file__).parents[1] / "examples/four_bar_linkage"
    for file in folder.glob("*.py"):
        copy(file, tmp_path)
    # Use a separate directory for the legacy pose so both notebooks rebuild independently.
    path = tmp_path / "four_bar_linkage.py"
    original = path.read_text(encoding="utf8")
    path.write_text(
        original.replace("LAYER_PITCH = 4.3", "LAYER_PITCH = 0.0"), encoding="utf8"
    )
    result = LocalTools(tmp_path, prompt="检查四杆机构装配干涉").execute(
        "run_model", {"path": "four_bar_linkage.py"}
    )
    assert not result["ok"], result
    pairs = {
        frozenset(name.split("/")[-1] for name in f["pair"]): f["actual"]
        for f in result["failures"]
    }
    rods = {
        pair for pair in pairs if not any(name.startswith("bolt_") for name in pair)
    }
    assert len(rods) == 5, result
    assert len(pairs) - len(rods) == 9
    assert pairs[frozenset(["ground", "crank"])] == pytest.approx(452.543, abs=0.001)


def test_layered_linkage_geometry(tmp_path):
    from shutil import copy

    from simplecadapi.editor.model_acceptance import _cylinders, interference
    from simplecadapi.runtime import run_notebook
    from simplecadapi.scene.preview import compile_preview
    from simplecadapi.versioning.geometry import check, inspect_product

    folder = Path(__file__).parents[1] / "examples/four_bar_linkage"
    for file in folder.glob("*.py"):
        copy(file, tmp_path)
    path = tmp_path / "four_bar_linkage.py"
    model = run_notebook(path).product
    scene = compile_preview(model)
    geometry = inspect_product(model, scene)
    assert len(geometry["parts"]) == 8
    assert all(pair["ok"] for pair in interference(scene, geometry["parts"]))
    nodes = {n.node_id.split("/")[-1]: n for n in scene.nodes}

    def centers(key, diameter, inner):
        node = nodes[key]
        p = node.placement
        return [
            tuple(p.origin[i] + p.x_axis[i] * x + p.y_axis[i] * y for i in (0, 1))
            for x, y, d, inside, _ in _cylinders(scene.solids[node.part_key])
            if inside == inner and abs(d - diameter) < 1e-6
        ]

    for rod, a, b, spacing in [
        ("ground", "a", "d", 40),
        ("crank", "a", "b", 20),
        ("coupler", "b", "c", 50),
        ("rocker", "d", "c", 35),
    ]:
        holes = centers(rod, 4.1, True)
        assert len(holes) == 2
        assert math.dist(*holes) == pytest.approx(spacing)
        for pivot in (a, b):
            (pin,) = centers("bolt_" + pivot, 4, False)
            assert min(math.dist(pin, h) for h in holes) < 1e-5
    assert check(path, tmp_path / "export")["step_valid"]


def test_no_tools_cannot_claim_to_have_built_flange(tmp_path):
    parts = conversation(tmp_path, PROMPT, reply(text="已生成法兰盘"))
    assert outcome(parts)["status"] == "failed"
    assert "已生成" not in parts[0]["content"]["text"]


def test_pose_and_explicit_fit():
    from simplecadapi.editor.model_acceptance import interference
    from simplecadapi.scene.presentation import set_inspection_motion
    from simplecadapi.scene.preview import compile_preview
    from simplecadapi.versioning.geometry import inspect_product

    cube = scad.make_part_rpart("cube", scad.make_box_rsolid(10, 10, 10))
    assembly = scad.make_assembly_rassembly("pair")
    assembly = scad.add_component_rassembly(
        assembly, cube, "fixed", scad.identity_placement_rplacement()
    )
    assembly = scad.ground_component_rassembly(assembly, "fixed")
    assembly = scad.add_component_rassembly(
        assembly, cube, "slide", scad.make_placement_rplacement((12, 0, 0))
    )
    set_inspection_motion(
        assembly,
        [
            {
                "id": "x",
                "kind": "prismatic",
                "min": 0,
                "rest": 0,
                "max": 4,
                "axis": [-1, 0, 0],
                "targets": ["node/pair/slide"],
            }
        ],
    )
    scene = compile_preview(assembly)
    parts = inspect_product(assembly, scene)["parts"]
    results = [next(interference(scene, parts, pose={"x": x})) for x in (0, 2, 3)]
    assert [r["relation"] for r in results] == ["clear", "contact", "overlap"]
    assert results[-1]["actual"] == pytest.approx(100)
    allowed = requirements("允许过盈(node/pair/fixed,node/pair/slide)")["allowed"]
    result = next(
        interference(scene, parts, pose={"x": 3}, allowed={frozenset(allowed[0])})
    )
    assert result["relation"] == "allowed_fit" and result["ok"]
    with pytest.raises(ValueError, match="out-of-range"):
        list(interference(scene, parts, pose={"x": 5}))


def test_parent_rotation_moves_child_slide():
    from simplecadapi.editor.inspection_motion import joint_matrix

    joints = [
        {
            "id": "turn",
            "kind": "revolute",
            "axis": [0, 0, 1],
            "origin": [1, 0, 0],
            "targets": ["node/arm"],
            "rest": 0,
        },
        {
            "id": "slide",
            "kind": "prismatic",
            "axis": [1, 0, 0],
            "targets": ["node/arm/tip"],
            "rest": 1,
        },
    ]
    matrix = joint_matrix("node/arm/tip", joints, {"turn": 90, "slide": 3})
    assert matrix @ [1, 0, 0, 1] == pytest.approx([1, 2, 0, 1])


def test_unmeasurable_features_keep_location():
    body = scad.translate_shape(scad.make_box_rsolid(100, 100, 30), (12, -7, 0))
    part = scad.make_part_rpart("blank", body)
    checks = measure(part, body._bounds(), requirements(PROMPT))
    missing = {c["feature"]: c for c in checks if c["actual"] is None}
    assert {"diameter", "bore", "pcd", "hole_diameter"} <= missing.keys()
    for row in missing.values():
        assert row["status"] == "unverified" and not row["ok"]
        assert row["reason"] and row["bounds_mm"] == pytest.approx(body._bounds())
        assert row["deviation"] is None
    assert missing["bore"]["center"] == pytest.approx([12, -7])
