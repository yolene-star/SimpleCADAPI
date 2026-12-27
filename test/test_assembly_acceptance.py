"""Exercise #30 with measured occurrences and arbitrary names/dimensions."""

import math

import pytest
from test_notebook_runtime import cell, notebook_text

import simplecadapi as scad
from simplecadapi.editor.model_acceptance import measure, rebuild, requirements
from simplecadapi.scene.preview import compile_preview
from simplecadapi.versioning.geometry import inspect_product


def check(description, parts):
    product = scad.make_assembly_rassembly("demo")
    for i, (body, position) in enumerate(parts):
        part = scad.make_part_rpart(f"p{i}", body)
        product = scad.add_component_rassembly(
            product, part, f"n{i}", scad.make_placement_rplacement(position)
        )
    product = scad.ground_component_rassembly(product, "n0")
    scene = compile_preview(product)
    targets = requirements("建装配体，单位 mm。" + description)
    return measure(product, inspect_product(product, scene)["bounds"], targets)


def test_count_is_occurrences_not_definitions_or_holes():
    body = scad.make_box_rsolid(4, 5, 6)
    result = check("共3件。", [(body, (20, 0, 0)), (body, (-20, 0, 0))])
    assert any(
        row["feature"] == "instances" and row["actual"] == 2 and not row["ok"]
        for row in result
    )


@pytest.mark.parametrize("half_span", [72, 50])
def test_symmetric_seat_spacing(half_span):
    body = scad.make_box_rsolid(24, 90, 12)
    parts = [(body, (side * half_span, 0, 0)) for side in (-1, 1)]
    result = check("两座中心 X=±72，共2件。", parts)
    (span,) = [row for row in result if row["feature"] == "seat.spacing_x"]
    assert span["actual"] == pytest.approx(half_span * 2)
    assert span["expected"] == 144
    assert span["ok"] == (half_span == 72)


@pytest.mark.parametrize("offset", [0, 10])
def test_table_origin_is_not_whole_assembly_center(offset):
    root = scad.make_box_rsolid(300, 100, 10)
    deck = scad.make_box_rsolid(150, 100, 8)
    parts = [(root, (0, 0, 0)), (deck, (offset, 0, 10))]
    result = check("承载顶板长150宽100，XY 中点为原点，Z=10至18。共2件。", parts)
    (row,) = [c for c in result if c["feature"] == "table.center_x"]
    assert row["actual"] == pytest.approx(offset)
    assert all(c["ok"] for c in result) == (offset == 0)


@pytest.mark.parametrize("bore", [8, 6])
def test_radial_wall_in_transverse_part(bore):
    def tube(radius):
        return scad.make_cylinder_rsolid(radius, 24, axis=(1, 0, 0))

    body = scad.cut_rsolid(tube(12), tube(bore))
    parts = [(body, (0, -5, 20)), (scad.make_box_rsolid(20, 50, 3), (0, 0, 0))]
    result = check("轴套沿 X 宽24，内径16、外径24。共2件。", parts)
    (row,) = [c for c in result if c["feature"] == "sleeve.bore"]
    assert row["actual"] == pytest.approx(bore * 2)
    assert all(c["ok"] for c in result) == (bore == 8)


@pytest.mark.parametrize("radius", [17, 18])
def test_counterbores_count_once_and_use_part_center(radius):
    body = scad.make_cylinder_rsolid(24, 10)
    for i in range(4):
        angle = i * math.pi / 2
        x, y = radius * math.cos(angle), radius * math.sin(angle)
        body = scad.cut_rsolid(
            body,
            [
                scad.make_cylinder_rsolid(1.5, 12, bottom_face_center=(x, y, -1)),
                scad.make_cylinder_rsolid(3, 5, bottom_face_center=(x, y, -1)),
            ],
        )
    parts = [(scad.make_box_rsolid(20, 50, 3), (0, 0, 0)), (body, (15, 30, 10))]
    result = check("螺母带法兰，分布圆直径34，每90度一个台阶孔。共2件。", parts)
    rows = [c for c in result if c["feature"] == "nut.pcd"]
    assert len(rows) == 4
    assert all(c["actual"] == pytest.approx(radius * 2) for c in rows)
    assert all(c["ok"] for c in result) == (radius == 17)


def test_only_requested_and_verified_features_can_be_called_full(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "base.py").write_text(
        notebook_text(
            cell(
                "part=scad.make_part_rpart(scad.notebook_id(), scad.make_box_rsolid(30,10,10))",
                returns="part",
            ),
            table='id = "base"',
        ),
        encoding="utf8",
    )
    entry = tmp_path / "assembly.py"
    entry.write_text(
        notebook_text(
            cell(
                """
                _part=scad.use("base.py")
                product=scad.make_assembly_rassembly(scad.notebook_id())
                for _name, _x in [("one", -50), ("two", 50)]:
                    product=scad.add_component_rassembly(product,_part,_name,scad.make_placement_rplacement((_x,0,0)))
                product=scad.ground_component_rassembly(product,"one")
                """,
                returns="product",
            ),
            table='id = "assembly"',
        ),
        encoding="utf8",
    )
    result = rebuild(entry, requirements("装配体共2件，检查干涉"))
    assert result["coverage"] == {"status": "full", "unverified": []}
    result = rebuild(entry, requirements("装配体共2件，异形槽宽3，检查干涉"))
    assert result["coverage"]["status"] == "partial"
    assert result["coverage"]["unverified"]
    result = rebuild(entry, requirements("装配体共2件，两座中心 X=±80，检查干涉"))
    assert result["coverage"]["status"] == "failed"
    assert any(c["feature"] == "interference" and c["ok"] for c in result["checks"])
    assert any(
        c["feature"] == "seat.spacing_x" and not c["ok"] for c in result["checks"]
    )
