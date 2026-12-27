"""A failed first build contributes drawing constraints, never accepted geometry."""

import json
from types import SimpleNamespace

import pytest
from industrial_cases import ALTERNATES, EDITS, PROMPTS, notebooks

from simplecadapi.editor.model_acceptance import rebuild
from simplecadapi.editor.placement_change import check_placement, placement_request


def drawing_change(case, original=None):
    initial, followup = PROMPTS[case]
    change = placement_request([], followup, baseline={}, original=original or initial)
    assert change["previous"] == {}
    return json.loads(json.dumps(change, allow_nan=False))


@pytest.mark.parametrize("case", ["bnf", "ucp", "hsr"])
def test_drawing_requires_position_of_every_occurrence(case, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    files = notebooks(case)
    main = tmp_path / "main.py"
    for name, code in files.items():
        (tmp_path / name).write_text(code, encoding="utf8")
    change = drawing_change(case)
    targets = {"placement_change": change}
    before = rebuild(main, targets, step=tmp_path / "before.step")
    assert not before["placement"]["static_match"]
    assert not before["placement"]["step_match"]
    assert any(
        c["feature"] == "static_position_error" and not c["ok"]
        for c in before["checks"]
    )

    main.write_text(files["main.py"].replace(*EDITS[case]), encoding="utf8")
    moved = rebuild(main, targets, step=tmp_path / "after.step")
    state = moved["placement"]
    assert state["reference"] == "drawing"
    assert state["static_match"] and state["step_match"]
    assert all(c["ok"] for c in moved["checks"])
    assert len(state["offsets_mm"]) == moved["instances"]

    # Node ids and the STEP traversal order are independent of the drawing.
    parts = list(state["static"].values())
    geometry = {
        "parts": [
            {"id": f"other-{i}", "bounds": p[:6], "volume": p[6], "area": p[7]}
            for i, p in enumerate(parts)
        ]
    }
    readback = [(p[:6], p[6]) for p in reversed(parts)]
    checks = []
    alternate = drawing_change(case, ALTERNATES[case])
    scene = SimpleNamespace(motion=None)
    check_placement(scene, geometry, [], alternate, checks, readback=readback)
    assert all(c["ok"] for c in checks)
    # Even if the static model and STEP agree, they must also match the
    # drawing on the axes perpendicular to the requested displacement.
    for index, part in enumerate(geometry["parts"]):
        for axis in range(3):
            for box in (part["bounds"], readback[-index - 1][0]):
                box[axis] += 100
                box[axis + 3] += 100
            for target in (change, alternate):
                checks = []
                record = check_placement(
                    scene, geometry, [], target, checks, readback=readback
                )
                assert record["step_matches_static"]
                assert not record["static_match"] and not record["step_match"], (
                    case,
                    index,
                    axis,
                )
                assert any(
                    not c["ok"] and c["feature"] == "static_position_error"
                    for c in checks
                )
            for box in (part["bounds"], readback[-index - 1][0]):
                box[axis] -= 100
                box[axis + 3] -= 100
    # Pull a follower or a fixed component away independently.
    for index in (0, -1):
        checks = []
        readback[index][0][change["axis"]] += 2
        record = check_placement(scene, geometry, [], change, checks, readback=readback)
        assert record["static_match"] and not record["step_match"]
        readback[index][0][change["axis"]] -= 2


def test_drawing_does_not_certify_static_position_from_motion(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    files = notebooks("bnf")
    motion = """
    from simplecadapi.scene.presentation import set_inspection_motion
    product = set_inspection_motion(product, joints=[{
        "id": "feed", "kind": "prismatic", "axis": (0, 0, 1), "origin": (0, 0, 0),
        "min": 0, "max": 40, "rest": 0,
        "targets": ["node/bnf/" + _name for _name, _, _ in _items[1:]],
    }])
    return (product,)
"""
    files["main.py"] = files["main.py"].replace("    return (product,)", motion)
    for name, code in files.items():
        (tmp_path / name).write_text(code, encoding="utf8")
    change = drawing_change("bnf")
    failed = rebuild(
        tmp_path / "main.py",
        {"placement_change": change, "poses": [{"feed": 20}, {"feed": 40}]},
        step=tmp_path / "rest.step",
    )
    state = failed["placement"]
    assert state["sample_match"] == {"feed": 40}
    assert state["step_matches_static"]
    assert not state["static_match"] and not state["step_match"]
    errors = [
        c["actual"] for c in failed["checks"] if c["feature"] == "static_position_error"
    ]
    assert sorted(errors) == pytest.approx([0] + [40] * 7)


def test_unresolved_draft_cannot_supply_its_own_baseline():
    change = drawing_change("bnf", "做一个丝杠螺母装配。")
    checks = []
    state = check_placement(
        SimpleNamespace(motion=None), {"parts": []}, [], change, checks
    )
    assert not state["static_match"]
    assert checks[0]["feature"] == "position_reference" and not checks[0]["ok"]
    assert (
        placement_request([], "重建模型并检查干涉", baseline={}, original="此前的模型")
        is None
    )


def test_missing_roles_and_unbounded_patterns_are_not_guessed():
    original, move = PROMPTS["bnf"]
    unrelated = PROMPTS["hsr"][1]
    assert not placement_request([], unrelated, baseline={}, original=original)[
        "drawing"
    ]
    assert not drawing_change("bnf", original.replace("每60度", "每0.001度"))["drawing"]
    assert not placement_request([], move, baseline={})["drawing"]


def test_drawing_units_and_positions_come_from_the_user():
    original, move = PROMPTS["bnf"]
    original = original.replace("底端 Z=72", "底端 Z=8.3 cm")
    move = move.replace("+Z", "-Z").replace("8圈", "3圈").replace("5 mm", "0.4 厘米")
    change = placement_request([], move, baseline={}, original=original)
    nut = next(t for t in change["drawing"] if t["role"] == "nut")
    assert nut["offset"] == pytest.approx(-12)
    assert nut["centers"]["z"] == pytest.approx(83 + 28 - 12)
    original, move = PROMPTS["ucp"]
    move = move.replace("160改为200", "16厘米改为216 mm")
    change = placement_request([], move, baseline={}, original=original)
    assert sorted(t["offset"] for t in change["drawing"]) == [-28, -28, 0, 28, 28]


def test_transverse_targets_follow_the_drawing():
    initial = (
        ALTERNATES["bnf"]
        .replace("从 +X", "从 -Y")
        .replace("分布圆直径55", "分布圆直径6 cm")
    )
    drawing = drawing_change("bnf", initial)["drawing"]
    first_pin = next(t for t in drawing if t["role"] == "pin")
    assert first_pin["centers"] == pytest.approx({"x": 0, "y": -30, "z": 117.75})

    initial = (
        PROMPTS["hsr"][0]
        .replace("Z=6.5至46", "Z=7至46")
        .replace("Z=46至51", "Z=46至52")
    )
    drawing = drawing_change("hsr", initial)["drawing"]
    pin = next(t for t in drawing if t["role"] == "pin")
    assert pin["centers"]["z"] == 29.5
    assert pin["dimensions"]["z"] == 45

    initial = PROMPTS["ucp"][0].replace("Y=0、Z=36.5", "Y=-5、Z=39")
    drawing = drawing_change("ucp", initial)["drawing"]
    assert len(drawing) == 5
    for t in drawing:
        assert t["centers"]["y"] == -5
        assert t["centers"]["z"] == (36.5 if t["role"] == "seat" else 39)
