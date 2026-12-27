"""The static export and an animated target are separate evidence."""

import json

import pytest

import simplecadapi as scad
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


def test_explicit_motion_verified_separately():
    change = request("导轨不动，滑块和销沿 +X 进给8圈，导程5 mm。")
    checks = []
    state = check_placement(
        *model(motion=True), [{"slide": 20}, {"slide": 40}], change, checks
    )
    assert state["sample_match"] == {"slide": 40}
    assert not state["static_match"]
    assert checks and all(c["ok"] for c in checks)
    checks = []
    check_placement(*model(motion=True), [{"slide": 20}], change, checks)
    assert any(not c["ok"] for c in checks)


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
