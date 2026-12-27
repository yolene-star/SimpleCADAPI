"""Regression for coordinate tolerances and multi-part requests in #29."""

import pytest

import simplecadapi as scad
from simplecadapi.editor.flange_edits import flange_request
from simplecadapi.editor.model_acceptance import measure, requirements
from simplecadapi.editor.plate_requirements import plate_request


@pytest.mark.parametrize(
    "position", ["X=±30 mm", "y = ± 3 cm", "位于 ±30 mm", "X=−30 和 X=30 mm"]
)
def test_positions_never_relax_dimensions(position):
    targets = requirements(f"外径100 mm 的圆盘，两点位于 {position}")
    assert targets == {"diameter": 100}
    body = scad.make_cylinder_rsolid(40, 10)
    part = scad.make_part_rpart("disk", body)
    (result,) = measure(part, body._bounds(), targets)
    assert result["actual"] == pytest.approx(80)
    assert not result["ok"]


@pytest.mark.parametrize(
    "suffix",
    [" ±0.1 mm", "，公差±0.01 cm", "，公差为 0.1 毫米", ", tolerance = 0.1 mm"],
)
def test_tolerance_after_coordinate(suffix):
    assert requirements("Y=±40，外径10cm" + suffix) == {
        "diameter": 100,
        "tolerance": 0.1,
    }


@pytest.mark.parametrize(
    "text,labels",
    [
        (
            "装配体，螺母带法兰，6×Ø5.5，分布圆直径55，共8件。检查干涉",
            {"pcd": 55, "count": 6, "hole_diameter": 5.5},
        ),
        (
            "输送轴和两座组成整机。轴套沿 X，内径25、外径45.6。X=±80。检查干涉",
            {"bore": 25, "diameter": 45.6},
        ),
        ("做双导轨工作台装配体，承载顶板长240宽210，中心开孔。检查干涉", {}),
    ],
)
def test_assembly_excludes_single_part_validators(text, labels):
    targets = requirements(text)
    assert targets["interference"] is True
    assert "tolerance" not in targets
    assert set(targets).isdisjoint(labels)
    assert targets["assembly"]["labelled"] == labels
    assert plate_request([], text) is None
    assert flange_request([], text) is None


def test_only_explicit_assembly_context_changes_routing():
    assert plate_request([], "做顶板，中心开孔")["ready"] is False
    assert flange_request([], "做法兰，6×Ø5，分布圆直径55")["pcd"] == 55
    assert requirements("外径100，板上有两个零件定位孔") == {"diameter": 100}
    assert requirements("轴不变，两座间距由160改为200，重新运行整机并检查干涉") == {
        "interference": True
    }
