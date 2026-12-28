import pytest
import simplecadapi as scad

from industrial_oracle import box, z
from test_assembly_acceptance import check


@pytest.mark.parametrize("depth", [2, 3])
def test_counterbore_depth(depth):
    plate = scad.cut_rsolid(box(40, 25, 0, 10), [
        scad.union(z(3, -1, 11), z(5, 10-depth, 11))
    ])
    rows = check("导轨长40宽25高10。顶面沉孔直径10深3。", [(plate, (0, 0, 0))])
    depth_row, = [r for r in rows if r["feature"] == "rail.counterbore_depth"]
    assert depth_row["actual"] == pytest.approx(depth)
    assert depth_row["ok"] == (depth == 3)


@pytest.mark.parametrize("direction,floor", [("y",0), ("x",0), ("y",0.5)])
def test_seat_slot(direction, floor):
    cuts = []
    for y in [-12,12]:
        a,b = (4,6) if direction=="y" else (6,4)
        shape = box(a,b,floor,6,0,y)
        for side in [-3,3]:
            shape = scad.union(shape, z(2, floor, 6,
                side if direction=="x" else 0, y+(side if direction=="y" else 0)))
        cuts.append(shape)
    plate = scad.cut_rsolid(box(20,40,0,5), cuts)
    rows = check("两座中心 X=±20。底脚在局部 X=0、Y=±12 各开一条竖直通槽，槽沿 Y 总长10，宽4，两端半圆。",
                 [(plate, (-20,0,0)), (plate, (20,0,0))])
    slots = [r for r in rows if r["feature"].startswith("seat.slot")]
    assert slots
    assert all(r["ok"] for r in slots) == (direction == "y" and floor == 0)


@pytest.mark.parametrize("offset", [0,0.25])
def test_fit_actual_parts(offset):
    from simplecadapi.editor.assembly_geometry import check_fit
    parts = {"shaft": z(10,0,80,offset,0),
             "sleeve": scad.cut_rsolid(z(15,0,20), [z(10.1,-1,21)])}
    seen = {}
    check_fit(parts, dict(shaft=20, bore=20.2, gap=0.1, kind="radial"),
              lambda feature, actual, target, **kw: seen.update({feature: actual}))
    assert seen["fit.axis_offset"] == pytest.approx(offset)
    assert seen["fit.radial_gap"] == pytest.approx(0.1)


def test_report_and_recheck_same_slot_goal():
    from industrial_cases import PROMPTS
    from industrial_oracle import _reference
    from simplecadapi.editor.model_acceptance import requirements
    from simplecadapi.editor.assembly_geometry import measure_assembly
    from types import SimpleNamespace
    from unittest.mock import patch
    spec = requirements(PROMPTS["hsr"][0])["assembly"]
    parts = _reference("hsr", 1)
    scene = SimpleNamespace(solids=parts, nodes=[
        SimpleNamespace(part_key=k, node_id=k, placement=None) for k in parts
    ])
    key = next(k for k in parts if "block" in k)
    saved = parts[key]
    x,y,z,X,Y,Z = saved._bounds()
    parts[key] = box(X-x,Y-y,z,Z,(x+X)/2,(y+Y)/2)
    for broken in (True, False):
        rows = []
        if not broken:
            parts[key] = saved
        with patch("simplecadapi.versioning.geometry._world_body", side_effect=lambda body, m: body):
            measure_assembly(scene, spec, lambda feature, actual, target, *a, **kw:
                             rows.append((feature, actual, target)))
        floors = [v for f,v,t in rows if f=="slider.groove_floor_count"]
        assert len(floors) == 4 and sum(floors) == 4-int(broken)
