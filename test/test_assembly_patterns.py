"""Verify the placement helpers on SCA solids, nested occurrences and graph replay."""

import math

import pytest

import simplecadapi as scad
from simplecadapi.product.connector import resolve_connector_ref_placement


def _block():
    return scad.make_part_rpart("block", scad.make_box_rsolid(6, 4, 10))


def _bounds(assembly):
    return scad.make_compound_from_assembly_rcompound(assembly)._bounds()


def test_notebook_to_step_reuses_one_definition_at_two_positions(tmp_path):
    from test_notebook_runtime import cell, notebook_text

    from simplecadapi.versioning.geometry import check

    (tmp_path / "support.py").write_text(
        notebook_text(
            cell(
                "product = scad.make_part_rpart(scad.notebook_id(), scad.make_box_rsolid(38, 140, 13))",
                returns="product",
            ),
            table='id = "support"',
        ),
        encoding="utf8",
    )
    notebook = tmp_path / "pair.py"
    notebook.write_text(
        notebook_text(
            cell(
                """
                _seat = scad.use("support.py")
                _pair = scad.make_assembly_rassembly(scad.notebook_id())
                product = scad.add_linear_pattern(_pair, _seat, "seat", 2, 200, centered=True)
                """,
                returns="product",
            ),
            table='id = "pair"',
        ),
        encoding="utf8",
    )
    result = check(notebook, tmp_path / "output")
    assert result["step_valid"]
    assert len(result["parts"]) == 2
    assert result["bounds"] == pytest.approx((-119, -70, 0, 119, 70, 13), abs=1e-6)
    assert result["step_volume"] == pytest.approx(2 * 38 * 140 * 13)


def test_linear_pattern_reuses_a_subassembly_at_the_requested_span():
    unit = scad.make_assembly_rassembly("support")
    unit = scad.add_component_rassembly(
        unit, _block(), "seat", scad.Placement((0, 0, 0))
    )
    axle = scad.make_part_rpart("shaft", scad.make_cylinder_rsolid(1, 10))
    unit = scad.add_component_rassembly(unit, axle, "shaft", scad.Placement((0, 0, 10)))
    base = scad.make_assembly_rassembly("pair")
    pair = scad.add_linear_pattern(
        base, unit, "support", count=2, spacing=200, centered=True
    )
    assert base.component_ids() == ()
    assert pair.component_ids() == ("support_1", "support_2")
    assert [c.item.assembly_id for c in pair.components] == ["support", "support"]
    assert [c.placement.origin for c in pair.components] == [(-100, 0, 0), (100, 0, 0)]
    assert _bounds(pair) == pytest.approx((-103, -2, 0, 103, 2, 20), abs=1e-6)


def test_linear_pattern_uses_normalized_local_axis_and_preserves_orientation():
    frame = scad.Placement((4, 1, 0), (0, 1, 0), (-1, 0, 0))
    row = scad.add_linear_pattern(
        scad.make_assembly_rassembly("row"),
        _block(),
        "piece",
        3,
        8,
        axis=(0, -3, 0),
        frame=frame,
        centered=False,
    )
    assert [c.placement.origin for c in row.components] == [
        (4, 1, 0),
        (12, 1, 0),
        (20, 1, 0),
    ]
    assert _bounds(row) == pytest.approx((2, -2, 0, 22, 4, 10), abs=1e-6)


@pytest.mark.parametrize("rotate", [True, False])
def test_circular_pattern_on_a_vertical_face(rotate):
    frame = scad.Placement((5, 6, 7), (0, 1, 0), (0, 0, 1))
    ring = scad.add_circular_pattern(
        scad.make_assembly_rassembly("ring"),
        _block(),
        "bolt",
        6,
        27.5,
        frame=frame,
        start_degrees=30,
        rotate=rotate,
    )
    for i, c in enumerate(ring.components):
        angle = math.radians(30 + 60 * i)
        r = math.cos(angle)
        s = math.sin(angle)
        assert c.placement.origin == pytest.approx((5, 6 + 27.5 * r, 7 + 27.5 * s))
        assert c.placement.z_axis == pytest.approx((1, 0, 0))
        assert c.placement.x_axis == pytest.approx((0, r, s) if rotate else (0, 1, 0))
    assert _bounds(ring)[::3] == pytest.approx((5, 15), abs=1e-6)


def test_coaxial_end_faces_can_mate_by_connector_with_a_gap():
    # The bearing top connector (local +Z) points along assembly +X.
    top = scad.make_placement_connector_rconnector("top", scad.Placement((0, 0, 10)))
    bottom = scad.make_placement_connector_rconnector(
        "bottom", scad.Placement((0, 0, 2), (1, 0, 0), (0, -1, 0))
    )
    base = scad.add_connector_rpart(_block(), top)
    pin = scad.make_part_rpart(
        "pin", scad.make_cylinder_rsolid(1, 5, bottom_face_center=(0, 0, 2))
    )
    pin = scad.add_connector_rpart(pin, bottom)
    a = scad.add_component_rassembly(
        scad.make_assembly_rassembly("axle"),
        base,
        "base",
        scad.Placement((7, 0, 0), (0, 1, 0), (0, 0, 1)),
    )
    target = scad.make_connector_ref_rconnectorref("base", "top")
    for gap in (0, 2.5):
        mated = scad.mate_component(
            a, pin, "pin", target, source="bottom", gap=gap, opposed=True
        )
        ref = scad.make_connector_ref_rconnectorref("pin", "bottom")
        actual = resolve_connector_ref_placement(mated, ref)
        assert actual.origin == pytest.approx((17 + gap, 0, 0))
        assert actual.z_axis == pytest.approx((-1, 0, 0))
        assert _bounds(mated) == pytest.approx((7, -3, -2, 22 + gap, 3, 2), abs=1e-6)


def test_move_selected_instances_in_parent_frame_and_replay():
    with scad.GraphSession() as session:
        a = scad.make_assembly_rassembly("carriage")
        part = _block()
        a = scad.mate_component(a, part, "fixed", scad.Placement((0, 0, 40)))
        a = scad.add_circular_pattern(a, part, "pin", 4, 15)
        ids = ["pin_2", "pin_4"]
        moved = scad.move_components(a, ids, (40, 0, 0))
        session.capture_result(value=moved)
    rebuilt = scad.replay_graph(
        scad.import_graph_json(scad.export_graph_json(session.graph))
    )[0]
    assert _bounds(a) == pytest.approx((-18, -18, 0, 18, 18, 50), abs=1e-6)
    for result in (moved, rebuilt):
        assert _bounds(result) == pytest.approx((-18, -18, 0, 42, 18, 50), abs=1e-6)
        for c in result.components:
            old = a.get_component(c.component_id).placement
            x, y, z = old.origin
            assert c.placement.origin == pytest.approx(
                (x + (40 if c.component_id in ids else 0), y, z)
            )
            assert c.placement.x_axis == pytest.approx(old.x_axis)


@pytest.mark.parametrize(
    "invalid",
    [
        lambda a, p: scad.add_linear_pattern(a, p, "bar", 0, 1),
        lambda a, p: scad.add_linear_pattern(a, p, "bar", True, 1),
        lambda a, p: scad.add_linear_pattern(a, p, "bar", 2, -1),
        lambda a, p: scad.add_linear_pattern(a, p, "bar", 2, 1, axis=(0, 0, 0)),
        lambda a, p: scad.add_linear_pattern(a, p, "bar", 2, 1, axis="Q"),
        lambda a, p: scad.add_linear_pattern(a, p, "bar", 2, 1, centered="false"),
        lambda a, p: scad.add_circular_pattern(a, p, "bolt", 3, 0),
        lambda a, p: scad.add_circular_pattern(
            a, p, "bolt", 3, 1, start_degrees=math.nan
        ),
        lambda a, p: scad.add_circular_pattern(a, p, "pin", 3, 1),
        lambda a, p: scad.move_components(a, ["pin_1", "missing"], (1, 2, 3)),
        lambda a, p: scad.move_components(a, ["pin_1", "pin_1"], (1, 2, 3)),
        lambda a, p: scad.move_components(a, ["pin_1"], (0, math.inf, 0)),
        lambda a, p: scad.move_components(a, "pin_1", (0, 0, 1)),
        lambda a, p: scad.mate_component(
            a, p, "new", scad.Placement((0, 0, 0)), gap=-1
        ),
    ],
)
def test_invalid_parameters_rejected_before_editing(invalid):
    part = _block()
    a = scad.add_component_rassembly(
        scad.make_assembly_rassembly("unit"),
        part,
        "pin_1",
        scad.Placement((0, 0, 0)),
    )
    with pytest.raises((TypeError, ValueError)):
        invalid(a, part)
    assert a.component_ids() == ("pin_1",)
