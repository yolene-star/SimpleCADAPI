"""The static export and an animated target are separate evidence."""

import json

import pytest
from industrial_cases import EDITS, PROMPTS, notebooks

import simplecadapi as scad
from simplecadapi.editor.model_acceptance import rebuild
from simplecadapi.editor.placement_change import check_placement, placement_request
from simplecadapi.scene.presentation import set_inspection_motion
from simplecadapi.scene.preview import compile_preview
from simplecadapi.versioning.geometry import inspect_product


def model(x=0, base=0, motion=False):
    assembly = scad.make_assembly_rassembly("stage")
    for name, length, pos, y in [
        ("rail", 120, base, 0),
        ("slider", 30, x, 10),
        ("pin", 5, x, 20),
    ]:
        part = scad.make_part_rpart(name, scad.make_box_rsolid(length, 5, 4))
        assembly = scad.add_component_rassembly(
            assembly, part, name, scad.make_placement_rplacement((pos, y, 0))
        )
    if motion:
        assembly = set_inspection_motion(
            assembly,
            joints=[
                {
                    "id": "slide",
                    "kind": "prismatic",
                    "axis": (1, 0, 0),
                    "origin": (0, 0, 0),
                    "min": 0,
                    "max": 40,
                    "rest": 0,
                    "targets": ["node/stage/slider", "node/stage/pin"],
                }
            ],
        )
    scene = compile_preview(assembly)
    return scene, inspect_product(assembly, scene)


def request(text):
    state = check_placement(*model(), [], None, [])
    payload = {"status": "checked", "placement": state}
    rows = [
        {
            "role": "assistant",
            "parts": [
                {
                    "type": "tool",
                    "content": {
                        "name": "model_acceptance",
                        "text": json.dumps(payload),
                    },
                }
            ],
        }
    ]
    return placement_request(rows, text)


@pytest.mark.parametrize(
    "x,base,ok", [(40, 0, True), (39, 0, False), (40, 40, False), (0, 0, False)]
)
def test_static_export_cannot_be_satisfied_by_motion(x, base, ok):
    change = request("导轨保持不动，滑块和销沿 +X 平移40 mm，导出末态 STEP")
    checks = []
    record = check_placement(*model(x, base, True), [{"slide": 40}], change, checks)
    assert record["static_match"] == ok
    assert checks and all(item["ok"] for item in checks) == ok


@pytest.mark.parametrize("suffix", ["无需导出 STEP。", "暂不导出。", "STEP 保持原位。"])
def test_explicit_motion_verified_separately(suffix):
    change = request("仅预览运动，导轨不动，滑块和销沿 +X 进给8圈，导程5 mm。" + suffix)
    checks = []
    scene, geometry = model(motion=True)
    solids = [(p["bounds"], p["volume"]) for p in geometry["parts"]]
    state = check_placement(
        scene, geometry, [{"slide": 20}, {"slide": 40}], change, checks, readback=solids
    )
    assert state["sample_match"] == {"slide": 40}
    assert not state["static_match"]
    assert not state["step_match"] and state["step_matches_static"]
    assert checks and all(c["ok"] for c in checks)
    checks = []
    check_placement(*model(motion=True), [{"slide": 20}], change, checks)
    assert any(not c["ok"] for c in checks)
    checks = []
    check_placement(*model(x=40), [], change, checks)
    assert any(not c["ok"] and c["feature"] == "sampled_position_error" for c in checks)


@pytest.mark.parametrize(
    "text",
    [
        "导轨不动，滑块和销沿 +X 进给8圈，导程5 mm。",
        "导轨不动，滑块和销沿 +X 平移4 cm，保留关节和行程。",
        "导轨不动，滑块和销沿 +X 移动40 mm，演示动画并导出末态 STEP。",
    ],
)
def test_feed_is_a_static_edit_even_when_a_sample_reaches_the_target(text):
    change = request(text)
    checks = []
    state = check_placement(*model(motion=True), [{"slide": 40}], change, checks)
    assert state["static_required"] and not state["static_match"]
    assert state["sample_match"] == {"slide": 40}
    assert [c["actual"] for c in checks if not c["ok"]] == [40, 40]


def test_requested_motion_and_export_need_both_results():
    change = request("导轨不动，滑块和销沿 +X 移动40 mm，演示动画并导出末态 STEP。")
    checks = []
    state = check_placement(*model(x=40), [], change, checks)
    assert state["static_match"] and state["sample_required"]
    assert [c["feature"] for c in checks if not c["ok"]] == ["sampled_position_error"]


def test_missing_or_unverified_baseline_does_not_assert_displacement():
    prompt = PROMPTS["hsr"][1]
    assert placement_request([], prompt) is None
    prior = check_placement(*model(), [], None, [])["static"]
    change = placement_request([], prompt, baseline=prior)
    assert change["offsets"] == {
        "node/stage/rail": 0,
        "node/stage/slider": 40,
        "node/stage/pin": 40,
    }


def test_export_must_match_each_occurrence_even_when_the_envelope_is_unchanged():
    change = request("导轨不动，滑块和销沿 +X 平移40 mm。")
    scene, geometry = model(40)
    readback = [(list(p["bounds"]), p["volume"]) for p in reversed(geometry["parts"])]
    checks = []
    state = check_placement(scene, geometry, [], change, checks, readback=readback)
    assert state["step_match"] and all(c["ok"] for c in checks)
    # Move one pin back to the starting position inside the same overall bounds.
    for i in [0, 3]:
        readback[0][0][i] -= 40
    checks = []
    state = check_placement(scene, geometry, [], change, checks, readback=readback)
    assert state["static_match"] and not state["step_match"]
    assert [c["feature"] for c in checks if not c["ok"]] == ["step_position"]


def test_screw_feed_static_step_and_joint_sample_are_independent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    files = notebooks("bnf")
    main = tmp_path / "main.py"
    for path, source in files.items():
        (tmp_path / path).write_text(source, encoding="utf8")
    original = rebuild(main, {})
    change = placement_request(
        [], PROMPTS["bnf"][1], baseline=original["placement"]["static"]
    )
    assert list(change["offsets"].values()).count(40) == 7
    motion = """
    from simplecadapi.scene.presentation import set_inspection_motion
    product = set_inspection_motion(product, joints=[{
        "id": "feed", "kind": "prismatic", "axis": (0, 0, 1), "origin": (0, 0, 0),
        "min": 0, "max": 40, "rest": 0,
        "targets": ["node/bnf/" + _name for _name, _, _ in _items[1:]],
    }])
    return (product,)
"""
    main.write_text(
        files["main.py"].replace("    return (product,)", motion), encoding="utf8"
    )
    report = rebuild(
        main,
        {"placement_change": change, "poses": [{"feed": 40}]},
        step=tmp_path / "rest.step",
    )
    evidence = report["placement"]
    assert evidence["sample_match"] == {"feed": 40}
    assert not evidence["static_match"] and not evidence["step_match"]
    assert evidence["step_matches_static"]
    assert (
        sum(
            not c["ok"]
            for c in report["checks"]
            if c["feature"] == "static_position_error"
        )
        == 7
    )
    main.write_text(files["main.py"].replace(*EDITS["bnf"]), encoding="utf8")
    report = rebuild(main, {"placement_change": change}, step=tmp_path / "end.step")
    assert report["placement"]["step_match"]
    assert all(c["ok"] for c in report["checks"])


def test_wrong_seat_position_and_unchanged_axle():
    state = {
        "static": {
            "seat_l": [-84, 0, 0, -76, 1, 1, 8, 34],
            "seat_r": [76, 0, 0, 84, 1, 1, 8, 34],
            "axle": [-130, 0, 0, 130, 1, 1, 260, 1042],
        }
    }
    rows = [
        {
            "role": "assistant",
            "parts": [
                {
                    "type": "tool",
                    "content": {
                        "name": "model_acceptance",
                        "text": json.dumps({"status": "checked", "placement": state}),
                    },
                }
            ],
        }
    ]
    change = placement_request(
        rows,
        "轴不变，两座间距从160改为200，关于 X=0 对称。两轴套跟随各自座体，安装槽和其余尺寸不变。",
    )
    assert change["offsets"] == {"seat_l": -20, "seat_r": 20, "axle": 0}
    assert placement_request(rows, "两座配色改为灰色") is None
